"""情境腳本與自動重複執行。

腳本是 generator：主執行緒每幀推進一次，yield 表示「這幀先到這裡」。
腳本透過 ctx 操作世界與故障（ctx 由 main.App 提供，測試可用替身）：
    ctx.world, ctx.irs, ctx.faults, ctx.pico, ctx.send_ir(changes), ctx.logger, ctx.now()
每回合在紀錄寫入 SCN,<name>,start 與 SCN,<name>,end（被中止則為 SCN,<name>,abort）。
"""
from dataclasses import dataclass
from typing import Callable, Generator

import config
from world import CROSSING_CENTER

Script = Generator[None, None, None]


# ---------------------------------------------------------------- 等待工具

def wait_until(ctx, pred: Callable[[], bool], timeout: float | None = None):
    t0 = ctx.now()
    while not pred():
        if timeout is not None and ctx.now() - t0 >= timeout:
            return False
        yield
    return True


def wait_s(ctx, seconds: float):
    t0 = ctx.now()
    while ctx.now() - t0 < seconds:
        yield


def _train_gone(ctx) -> bool:
    return ctx.world.train is None


# ---------------------------------------------------------------- 腳本

def s_normal(ctx) -> Script:
    """1. 正常通過：列車出發、自動通過，消失後結束。"""
    ctx.world.spawn_train()
    yield from wait_until(ctx, lambda: _train_gone(ctx))


def s_trapped(ctx) -> Script:
    """2. 車輛受困（自動）：GATE,90 後 0.5 s 放入玩具車；列車停下 3 s 後移除；列車消失後結束。"""
    ctx.world.spawn_train()
    yield from wait_until(ctx, lambda: ctx.pico.gate == config.GATE_DOWN_DEG or _train_gone(ctx))
    if _train_gone(ctx):
        return
    yield from wait_s(ctx, config.SCN_CAR_DELAY_S)
    ctx.world.set_car(CROSSING_CENTER)
    stopped_at = None
    while not _train_gone(ctx):
        if ctx.world.train.v == 0:
            if stopped_at is None:
                stopped_at = ctx.now()
            if ctx.now() - stopped_at >= config.SCN_STOP_HOLD_S:
                break
        else:
            stopped_at = None
        yield
    ctx.world.set_car(None)
    yield from wait_until(ctx, lambda: _train_gone(ctx))


def s_trapped_manual(ctx) -> Script:
    """2. 車輛受困（手動）：放出玩具車到路邊、列車出發，由使用者拖曳；列車消失後結束。"""
    ctx.world.set_car(config.CAR_PARK)
    ctx.world.spawn_train()
    yield from wait_until(ctx, lambda: _train_gone(ctx))


def s_emergency_button(ctx) -> Script:
    """3. 緊急按鈕：列車出發，模擬器不做額外動作（由現場按實體按鈕）。"""
    ctx.world.spawn_train()
    yield from wait_until(ctx, lambda: _train_gone(ctx))


def s_tof_fault(ctx) -> Script:
    """4. ToF 故障：車頭過 A 光束後啟用 tof_silent；30 s 後或手動解除。
    Pico 進入 FAILSAFE 後無法解除（號誌一直紅燈，列車不會再走）：列車停住 SCN_STOP_HOLD_S 後
    移除列車並結束回合，不必等 SCN_TIMEOUT_S 逾時。"""
    ctx.world.spawn_train()
    yield from wait_until(ctx, lambda: ctx.irs.state["A"] == 1 or _train_gone(ctx))
    ctx.faults.set_tof_silent(True)
    t0, stopped_at = ctx.now(), None
    while ctx.faults.tof_silent and ctx.now() - t0 < config.SCN_TOF_FAULT_S:
        tr = ctx.world.train
        if ctx.pico.state == "FAILSAFE" and tr is not None and tr.v == 0:
            if stopped_at is None:      # FAILSAFE 時號誌一直紅燈，停住後不會再開動
                stopped_at = ctx.now()
            if ctx.now() - stopped_at >= config.SCN_STOP_HOLD_S:
                return                  # 回合結束時 cleanup() 會解除故障並移除列車
        yield
    ctx.faults.set_tof_silent(False)
    yield from wait_until(ctx, lambda: _train_gone(ctx))


def s_ir_fault(ctx) -> Script:
    """5. 紅外線故障：啟用 ir_stuck(A, 0)，列車出發。"""
    ctx.send_ir(ctx.faults.set_ir_stuck("A", 0))
    ctx.world.spawn_train()
    yield from wait_until(ctx, lambda: _train_gone(ctx))


@dataclass(frozen=True)
class Scenario:
    key: str          # UI / 命令列代號
    name: str         # 紀錄用（ASCII）
    label: str        # 按鈕文字
    script: Callable[[object], Script]


SCENARIOS: dict[str, Scenario] = {s.key: s for s in [
    Scenario("1", "normal", "1 Normal crossing", s_normal),
    Scenario("2", "trapped", "2 Trapped car (auto)", s_trapped),
    Scenario("2m", "trapped_manual", "2 Trapped car (drag)", s_trapped_manual),
    Scenario("3", "emergency_button", "3 Emergency button", s_emergency_button),
    Scenario("4", "tof_fault", "4 ToF sensor fault", s_tof_fault),
    Scenario("5", "ir_fault", "5 IR sensor fault", s_ir_fault),
]}
AUTO_ALL = ["1", "2", "3", "4", "5"]     # 「全部」按鈕：不需人工的情境


# ---------------------------------------------------------------- Runner

class ScenarioRunner:
    """依序執行計畫中的回合。每回合之前先等 Pico 回 IDLE、柵欄升起（或逾時）。"""

    def __init__(self, ctx):
        self.ctx = ctx
        self.plan: list[tuple[Scenario, int, int]] = []    # (情境, 第幾回, 共幾回)
        self.current: tuple[Scenario, int, int] | None = None
        self._gen: Script | None = None
        self._phase = "idle"           # idle / settle / run
        self._t_phase = 0.0
        self._t_ready: float | None = None
        self.completed = 0
        self.aborted = 0

    # ---- 控制 ----

    def start(self, keys: list[str], repeat: int = 1) -> None:
        self.abort()
        repeat = max(1, min(repeat, config.SCN_REPEAT_MAX))
        self.plan = [(SCENARIOS[k], i + 1, repeat) for k in keys for i in range(repeat)]
        self._next()

    def abort(self) -> None:
        if self._phase == "run" and self.current:
            self._finish("abort")
        self.plan.clear()
        self.current, self._gen, self._phase = None, None, "idle"

    @property
    def busy(self) -> bool:
        return self._phase != "idle"

    def status(self) -> str:
        if not self.busy or not self.current:
            return f"idle (completed {self.completed}, aborted {self.aborted})"
        s, i, n = self.current
        t = self.ctx.now() - self._t_phase
        what = "waiting for IDLE" if self._phase == "settle" else "running"
        return f"{s.label}  round {i}/{n}  {what} {t:.1f} s  {len(self.plan)} left"

    # ---- 每幀 ----

    def step(self) -> None:
        now = self.ctx.now()
        if self._phase == "settle":
            p = self.ctx.pico
            ready = (p.state == "IDLE" and p.gate == config.GATE_UP_DEG
                     and self.ctx.world.train is None)
            if ready and self._t_ready is None:
                self._t_ready = now
            elif not ready:
                self._t_ready = None
            settled = self._t_ready is not None and now - self._t_ready >= config.SCN_GAP_S
            if settled or now - self._t_phase >= config.SCN_SETTLE_TIMEOUT_S:
                self._begin_round()
        elif self._phase == "run":
            try:
                next(self._gen)
            except StopIteration:
                self._finish("end")
                self._next()
                return
            if now - self._t_phase >= config.SCN_TIMEOUT_S:
                self._finish("abort")
                self._next()

    # ---- 內部 ----

    def _next(self) -> None:
        if not self.plan:
            self.current, self._gen, self._phase = None, None, "idle"
            return
        self.current = self.plan.pop(0)
        self._phase, self._t_phase, self._t_ready = "settle", self.ctx.now(), None

    def _begin_round(self) -> None:
        s = self.current[0]
        self.ctx.logger.log("SCN", f"SCN,{s.name},start")
        self._gen = s.script(self.ctx)
        self._phase, self._t_phase = "run", self.ctx.now()

    def _finish(self, how: str) -> None:
        s = self.current[0]
        self.ctx.logger.log("SCN", f"SCN,{s.name},{how}")
        if how == "end":
            self.completed += 1
        else:
            self.aborted += 1
        self._gen = None
        cleanup(self.ctx)


def cleanup(ctx) -> None:
    """清除故障、移除列車與玩具車（「重設」與每回合結束共用）。"""
    ctx.send_ir(ctx.faults.clear_all(ctx.irs.state))
    ctx.world.set_car(None)
    ctx.world.remove_train()

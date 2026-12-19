"""情境腳本與 Runner：用模擬時鐘與極簡 Pico 替身，不需即時等待。"""
import config
from main import PicoView
from scenarios import ScenarioRunner
from sensors import FaultInjector, IrSensors
from world import World

DT = 1 / 60


class ListLogger:
    def __init__(self):
        self.rows = []

    def log(self, kind, line="", t_us=None):
        self.rows.append((kind, line))

    def scn(self):
        return [line for kind, line in self.rows if kind == "SCN"]


class Ctx:
    """替身 ctx + 極簡 Pico：A 遮斷 → 柵欄放下；玩具車在平交道 → SIG R；ToF 靜默 → SIG R。"""

    def __init__(self):
        self.world, self.irs, self.faults = World(), IrSensors(), FaultInjector()
        self.pico = PicoView(state="IDLE", gate=0, lamp=(0, 0), sig="G")
        self.logger = ListLogger()
        self.sent = []
        self.t = 0.0
        self.max_stop_x = None
        self.min_v = None

    def now(self):
        return self.t

    def send_ir(self, changes):
        self.sent += changes

    def fake_pico(self):
        tr = self.world.train
        car = self.world.car
        car_in = car is not None and config.CROSSING_X[0] <= car[0] <= config.CROSSING_X[1]
        if tr is None:
            self.pico.state, self.pico.gate = "IDLE", 0
        elif self.faults.reported["A"] == 1 or self.faults.reported["E"] == 1:
            self.pico.state, self.pico.gate = "WARNING", 90
        self.pico.sig = "R" if car_in or self.faults.tof_silent else "G"

    def tick(self, runner):
        self.t += DT
        self.fake_pico()
        runner.step()
        self.world.update(DT, self.pico.sig)
        self.send_ir(self.faults.filter_ir(self.irs.check(self.world.train)))
        tr = self.world.train
        if tr is not None:
            self.min_v = tr.v if self.min_v is None else min(self.min_v, tr.v)
            if tr.v == 0:
                self.max_stop_x = tr.x_head


def run(ctx, runner, limit_s=600):
    for _ in range(int(limit_s / DT)):
        ctx.tick(runner)
        if not runner.busy:
            return True
    return False


def test_normal_repeat_3():
    ctx = Ctx()
    r = ScenarioRunner(ctx)
    r.start(["1"], repeat=3)
    assert run(ctx, r)
    assert ctx.logger.scn() == ["SCN,normal,start", "SCN,normal,end"] * 3
    assert r.completed == 3 and r.aborted == 0


def test_trapped_auto_stops_then_clears():
    ctx = Ctx()
    r = ScenarioRunner(ctx)
    r.start(["2"], repeat=2)
    assert run(ctx, r)
    assert ctx.logger.scn() == ["SCN,trapped,start", "SCN,trapped,end"] * 2
    assert ctx.min_v == 0
    assert ctx.max_stop_x <= config.STOP_LINE_X
    assert ctx.world.car is None and ctx.world.train is None


def test_tof_fault_enabled_after_a_and_cleared():
    ctx = Ctx()
    r = ScenarioRunner(ctx)
    r.start(["4"])
    seen_silent_with_a = False
    for _ in range(int(200 / DT)):
        ctx.tick(r)
        if ctx.faults.tof_silent:
            seen_silent_with_a = True
            assert ctx.world.train.x_head >= config.BEAMS["A"]
        if not r.busy:
            break
    assert seen_silent_with_a
    assert not r.busy and not ctx.faults.tof_silent
    assert ctx.logger.scn() == ["SCN,tof_fault,start", "SCN,tof_fault,end"]


class FailsafeCtx(Ctx):
    """與韌體相同：ToF 靜默後進入 FAILSAFE，柵欄放下、號誌紅燈，之後無法解除（R5.4）。"""

    def __init__(self):
        super().__init__()
        self.failsafe = False

    def fake_pico(self):
        super().fake_pico()
        if self.faults.tof_silent:
            self.failsafe = True
        if self.failsafe:
            self.pico.state, self.pico.gate, self.pico.sig = "FAILSAFE", 90, "R"


def test_tof_fault_ends_after_failsafe_and_train_stopped():
    """韌體鎖在 FAILSAFE 時列車停在停車線前不會再走：停住 SCN_STOP_HOLD_S 後結束回合（end，不等 180 s 逾時）。"""
    ctx = FailsafeCtx()
    r = ScenarioRunner(ctx)
    r.start(["4"])
    t_stopped = None
    for _ in range(int(60 / DT)):
        ctx.tick(r)
        if t_stopped is None and ctx.world.train is not None and ctx.world.train.v == 0:
            t_stopped = ctx.t
        if not r.busy:
            break
    assert not r.busy, "回合沒有結束"
    assert ctx.logger.scn() == ["SCN,tof_fault,start", "SCN,tof_fault,end"]
    assert r.completed == 1 and r.aborted == 0
    assert ctx.max_stop_x <= config.STOP_LINE_X          # 列車停在停車線前
    assert t_stopped is not None and ctx.t - t_stopped >= config.SCN_STOP_HOLD_S
    assert ctx.world.train is None and not ctx.faults.tof_silent


def test_tof_fault_without_failsafe_keeps_full_duration():
    """Pico 沒有進入 FAILSAFE（號誌紅燈但狀態不是 FAILSAFE）：列車停住也不提早結束，
    tof_silent 維持 SCN_TOF_FAULT_S，解除後列車自己通過。"""
    ctx = Ctx()
    r = ScenarioRunner(ctx)
    r.start(["4"])
    t_on = t_off = None
    for _ in range(int(200 / DT)):
        ctx.tick(r)
        if ctx.faults.tof_silent and t_on is None:
            t_on = ctx.t
        if t_on is not None and t_off is None and not ctx.faults.tof_silent:
            t_off = ctx.t
            assert ctx.world.train is not None, "列車不應被移除"
        if not r.busy:
            break
    assert ctx.min_v == 0                          # 期間確實停住過
    assert t_off - t_on >= config.SCN_TOF_FAULT_S - 2 * DT
    assert ctx.logger.scn() == ["SCN,tof_fault,start", "SCN,tof_fault,end"]


def test_tof_fault_manual_clear():
    ctx = Ctx()
    r = ScenarioRunner(ctx)
    r.start(["4"])
    while not ctx.faults.tof_silent:
        ctx.tick(r)
    t_on = ctx.t
    ctx.faults.set_tof_silent(False)          # 使用者按鈕解除
    for _ in range(3):
        ctx.tick(r)
    assert not ctx.faults.tof_silent and ctx.t - t_on < 1
    assert run(ctx, r)


def test_ir_fault_a_never_reported():
    ctx = Ctx()
    r = ScenarioRunner(ctx)
    r.start(["5"])
    assert run(ctx, r)
    assert ("A", 1) not in ctx.sent
    assert ("E", 1) in ctx.sent and ("X", 0) in ctx.sent
    assert ctx.faults.active() == []


def test_all_five_in_sequence():
    ctx = Ctx()
    r = ScenarioRunner(ctx)
    r.start(["1", "2", "3", "4", "5"])
    assert run(ctx, r, limit_s=900)
    names = [l.split(",")[1] for l in ctx.logger.scn() if l.endswith(",end")]
    assert names == ["normal", "trapped", "emergency_button", "tof_fault", "ir_fault"]


def test_abort_logs_and_cleans_up():
    ctx = Ctx()
    r = ScenarioRunner(ctx)
    r.start(["5"], repeat=3)
    for _ in range(int(5 / DT)):
        ctx.tick(r)
    assert r.busy and ctx.world.train is not None and ctx.faults.active()
    r.abort()
    assert not r.busy
    assert ctx.logger.scn() == ["SCN,ir_fault,start", "SCN,ir_fault,abort"]
    assert ctx.world.train is None and ctx.faults.active() == []


def test_round_timeout_aborts(monkeypatch):
    monkeypatch.setattr(config, "SCN_TIMEOUT_S", 2.0)
    ctx = Ctx()
    r = ScenarioRunner(ctx)
    r.start(["1"], repeat=2)
    assert run(ctx, r)
    assert ctx.logger.scn() == ["SCN,normal,start", "SCN,normal,abort"] * 2
    assert r.aborted == 2


def test_settle_waits_for_idle():
    ctx = Ctx()
    ctx.fake_pico = lambda: None              # Pico 卡在 WARNING / 90°
    ctx.pico.state, ctx.pico.gate = "WARNING", 90
    r = ScenarioRunner(ctx)
    r.start(["1"])
    for _ in range(int((config.SCN_SETTLE_TIMEOUT_S - 1) / DT)):
        ctx.tick(r)
    assert ctx.logger.scn() == []             # 還在等
    for _ in range(int(2 / DT)):
        ctx.tick(r)
    assert ctx.logger.scn() == ["SCN,normal,start"]   # 逾時後照樣開始

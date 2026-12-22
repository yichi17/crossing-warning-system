"""模擬器進入點。

    .venv\\Scripts\\python main.py                # 依 USB VID 自動尋找 Pico
    .venv\\Scripts\\python main.py --port COM5    # 指定 port
    .venv\\Scripts\\python main.py --fake         # 接假 Pico（無硬體）
    .venv\\Scripts\\python main.py --fake --run 2 --repeat 10 --exit-when-done   # 自動量測

UI：左側按鈕執行 Demo 情境 1–4 與重設；滑鼠左鍵拖曳玩具車。畫面繪製見 ui.py。
按鍵：T 派出列車　C 放出/移除玩具車　R 重設　F 全螢幕　D 除錯資訊
情境 5、故障注入與重複次數不放在畫面上（Demo 不用），仍可用 --run / --repeat 執行。

核心原則：柵欄、燈號、號誌只依 Pico 回傳的 GATE、LAMP、SIG 顯示，模擬器不做判斷。
"""
import argparse
import os
import sys
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")   # 連線子行程（spawn）也會 import 本檔
os.environ.setdefault("SDL_RENDER_SCALE_QUALITY", "linear")  # 視窗縮放時平滑處理，文字不鋸齒
import pygame

import config
from fake_pico import FakePico
from link import Link, LoopbackTransport, Msg, SerialTransport, Transport
from link_proc import ProcessLink, ThreadedLink, TransportSpec
from logger import Logger
from scenarios import AUTO_ALL, SCENARIOS, ScenarioRunner, cleanup
from sensors import FaultInjector, IrSensors, TofSource
from ui import STATE_INFO, Renderer, fit_window, gate_arms, load_fonts, mm   # noqa: F401（gate_arms 供測試使用）
from world import World, car_rect

UNKNOWN = "UNKNOWN"

# 情境按鈕：(圓圈內文字, 標題, 說明)
SCENARIO_UI = {
    "1": ("1", "Normal crossing", "Train passes on its own"),
    "2": ("2", "Trapped car (auto)", "Car enters the crossing"),
    "2m": ("2", "Trapped car (drag)", "Drag the car yourself"),
    "3": ("3", "Emergency button", "Press the real button"),
    "4": ("4", "ToF sensor fault", "Readings stop → fail-safe"),
    "5": ("5", "IR sensor fault", "Beam A stuck at clear"),
}
DEMO_KEYS = ("1", "2", "2m", "3", "4")     # 畫面上的情境按鈕（情境 5 為已知限制，Demo 不執行）
# 事件時間軸：EVT 名稱 → (說明, 類別)
EVT_TEXT = {
    "IR_APPROACH": ("Beam A blocked: train near", "info"),
    "IR_ENTRY": ("Beam E blocked: train entering", "info"),
    "IR_EXIT": ("Beam X clear: train has left", "info"),
    "OBSTACLE": ("ToF detected a trapped car", "danger"),
    "CLEAR": ("Trapped car has left", "ok"),
    "BUTTON": ("Emergency button pressed", "danger"),
    "BUTTON_LONG": ("Held for 2 s: emergency released", "ok"),
    "FAULT": ("ToF timeout: sensor fault", "danger"),
}
STATE_KIND = {"IDLE": "ok", "WARNING": "warn", "MONITOR": "info", "CROSSING": "info",
              "EMERGENCY": "danger", "FAILSAFE": "danger"}


# ---------------------------------------------------------------- pico_view

@dataclass
class PicoView:
    """畫面要顯示的 Pico 狀態。只有主執行緒修改。None / UNKNOWN 表示尚未收到回報。"""
    state: str = UNKNOWN
    gate: int | None = None
    lamp: tuple[int, int] | None = None
    sig: str = UNKNOWN

    def reset(self) -> None:
        self.state, self.gate, self.lamp, self.sig = UNKNOWN, None, None, UNKNOWN

    def apply(self, m: Msg) -> None:
        if m.kind in ("CONNECT", "DISCONNECT"):
            self.reset()
        elif m.kind == "STATE":
            self.state = m.args[0]
        elif m.kind == "GATE":
            self.gate = m.args[0]
        elif m.kind == "LAMP":
            self.lamp = m.args
        elif m.kind == "SIG":
            self.sig = m.args[0]


# ---------------------------------------------------------------- UI 按鈕

@dataclass
class Button:
    label: Callable[[], str] | str
    on_click: Callable[[], None]
    active: Callable[[], bool] = lambda: False
    rect: pygame.Rect | None = None
    group: str = "action"       # scenario / action：決定排版與樣式（ui.layout）
    sub: str = ""               # 第二行說明
    badge: str = ""             # 情境編號、快捷鍵或樣式提示
    clickable: bool = True

    def text(self) -> str:
        return self.label() if callable(self.label) else self.label


# ---------------------------------------------------------------- App

class App:
    """主執行緒狀態。也是情境腳本的 ctx（world / irs / faults / pico / send_ir / logger / now）。"""

    def __init__(self, link: Link, logger: Logger, repeat: int = 1):
        self.world = World()
        self.irs = IrSensors()
        self.faults = FaultInjector()
        self.tof = TofSource(lambda: self.world.snapshot, self.faults)
        self.link = link
        self.logger = logger
        link.tof_source = self.tof
        self.pico = PicoView()
        self.runner = ScenarioRunner(self)
        self.repeat = repeat
        self.drag_offset: tuple[float, float] | None = None   # 拖曳中：滑鼠相對車中心的偏移
        self.buttons = self._make_buttons()
        self.debug = False                                     # D 鍵：除錯資訊
        # 事件時間軸（只供畫面顯示）：(回合經過秒數, 說明, 類別)，最新在前
        self.timeline: deque[tuple[float, str, str]] = deque(maxlen=config.TIMELINE_KEEP)
        self._t_base = self.now()
        self._last_round = None
        self._last_faults: tuple[str, ...] = ()

    @staticmethod
    def scenario_badge(key: str) -> str:
        return SCENARIO_UI[key][0] if key in SCENARIO_UI else key

    @staticmethod
    def scenario_title(key: str) -> str:
        return SCENARIO_UI[key][1] if key in SCENARIO_UI else SCENARIOS[key].label

    @staticmethod
    def now() -> float:
        return time.perf_counter()

    # ---- 動作 ----

    def run_scenarios(self, keys: list[str]) -> None:
        self.drag_offset = None
        self.runner.start(keys, self.repeat)

    def reset(self) -> None:
        self.runner.abort()
        cleanup(self)
        self.drag_offset = None

    def set_repeat(self, n: int) -> None:
        self.repeat = max(1, min(n, config.SCN_REPEAT_MAX))

    def toggle_tof_silent(self) -> None:
        self.faults.set_tof_silent(not self.faults.tof_silent)

    def toggle_tof_stuck(self) -> None:
        self.faults.set_tof_stuck(self.faults.tof_stuck is None)

    def toggle_ir_stuck_a(self) -> None:
        if "A" in self.faults.ir_stuck:
            self.send_ir(self.faults.clear_ir_stuck("A", self.irs.state["A"]))
        else:
            self.send_ir(self.faults.set_ir_stuck("A", 0))

    def resend_blocked_ir(self) -> None:
        """（重）連線後重送所有目前被遮斷光束的 IR,<id>,1（以 Pico 應看到的值為準，含故障）。"""
        self.send_ir([(b, 1) for b, v in self.faults.reported.items() if v == 1])

    def send_ir(self, changes) -> None:
        for bid, v in changes:
            self.link.send(f"IR,{bid},{v}")

    def _make_buttons(self) -> list[Button]:
        def scn(key):
            badge, title, sub = SCENARIO_UI[key]
            return Button(title, lambda: self.run_scenarios([key]),
                          lambda: bool(self.runner.current and self.runner.current[0].key == key),
                          group="scenario", sub=sub, badge=badge)
        return [scn(k) for k in DEMO_KEYS] + [Button("Reset", self.reset, sub="Stop and clear the scene")]

    # ---- 輸入 ----

    # 依實體按鍵位置（scancode）對應：中文輸入法或非英文鍵盤配置下，e.key 不一定是 K_t 等字母
    _SCAN_TO_KEY = {
        pygame.KSCAN_T: pygame.K_t, pygame.KSCAN_C: pygame.K_c,
        pygame.KSCAN_R: pygame.K_r, pygame.KSCAN_D: pygame.K_d, pygame.KSCAN_F: pygame.K_f,
    }

    def on_key(self, key: int, scancode: int | None = None) -> None:
        key = self._SCAN_TO_KEY.get(scancode, key)
        if key == pygame.K_t and self.world.train is None:
            self.world.spawn_train()
        elif key == pygame.K_c:
            self.world.set_car(None if self.world.car else config.CAR_PARK)
            self.drag_offset = None
        elif key == pygame.K_r:
            self.reset()
        elif key == pygame.K_d:
            self.debug = not self.debug
        elif key == pygame.K_f:
            try:
                pygame.display.toggle_fullscreen()
            except pygame.error:          # 無視窗環境
                pass

    def on_mouse(self, e: pygame.event.Event) -> None:
        if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            for b in self.buttons:
                if b.clickable and b.rect and b.rect.collidepoint(e.pos):
                    b.on_click()
                    return
            if self.world.car:
                x, y = mm(e.pos)
                x1, y1, x2, y2 = car_rect(self.world.car)
                if x1 <= x <= x2 and y1 <= y <= y2:
                    cx, cy = self.world.car
                    self.drag_offset = (x - cx, y - cy)
        elif e.type == pygame.MOUSEBUTTONUP and e.button == 1:
            self.drag_offset = None
        elif e.type == pygame.MOUSEMOTION and self.drag_offset and self.world.car:
            x, y = mm(e.pos)
            self.world.set_car((x - self.drag_offset[0], y - self.drag_offset[1]))

    # ---- 每幀 ----

    def step(self, dt: float) -> None:
        while not self.link.rx_queue.empty():
            m = self.link.rx_queue.get_nowait()
            before = (self.pico.state, self.pico.gate, self.pico.sig)
            self.pico.apply(m)              # CONNECT / DISCONNECT 會把 pico_view 重設為 UNKNOWN
            self._narrate(m, before)
            if m.kind == "CONNECT":
                self.resend_blocked_ir()
        self.runner.step()
        self.world.update(dt, self.pico.sig)
        self.link.publish_tof()             # ProcessLink：把本幀的 ToF 交給連線子行程
        self.send_ir(self.faults.filter_ir(self.irs.check(self.world.train)))
        self._narrate_local()

    # ---- 事件時間軸（只供畫面顯示，不影響模擬）----

    def note(self, text: str, kind: str = "info") -> None:
        self.timeline.appendleft((self.now() - self._t_base, text, kind))

    def _narrate(self, m: Msg, before: tuple) -> None:
        state, gate, sig = before
        p = self.pico
        if m.kind == "CONNECT":
            self.note("Pico connected", "ok")
        elif m.kind == "DISCONNECT":
            self.note("Pico disconnected", "warn")
        elif m.kind == "STATE" and p.state != state:
            self.note(f"State → {STATE_INFO.get(p.state, (p.state,))[0]}", STATE_KIND.get(p.state, "info"))
        elif m.kind == "SIG" and p.sig != sig and sig != UNKNOWN:
            if p.sig == "R":
                self.note("Signal red: train must stop", "danger")
            elif p.sig == "G":
                self.note("Signal green", "ok")
        elif m.kind == "GATE" and p.gate != gate and gate is not None:
            if p.gate == config.GATE_DOWN_DEG:
                self.note("Gates closed", "info")
            elif p.gate == config.GATE_UP_DEG:
                self.note("Gates open", "ok")
        elif m.kind == "EVT" and m.args[0] in EVT_TEXT:
            self.note(*EVT_TEXT[m.args[0]])

    def _narrate_local(self) -> None:
        cur = self.runner.current
        if cur is not self._last_round:
            self._last_round = cur
            if cur is not None:
                self._t_base = self.now()
                s, i, n = cur
                self.note(f"Start: {SCENARIO_UI.get(s.key, (s.key,))[0]} "
                          f"{self.scenario_title(s.key)}" + (f" {i}/{n}" if n > 1 else ""), "muted")
        faults = tuple(self.faults.active())
        if faults != self._last_faults:
            added = [f for f in faults if f not in self._last_faults]
            if added:
                names = {"tof_silent": "ToF readings stopped", "tof_stuck": "ToF reading stuck", "ir_stuck": "beam stuck"}
                self.note("Fault: " + ", ".join(names.get(f.split("(")[0], f) for f in added), "warn")
            elif not faults:
                self.note("Fault cleared", "muted")
            self._last_faults = faults


def make_transport(fake: bool, port: str | None) -> tuple[Transport, FakePico | None]:
    """唯一知道接的是哪種 Transport 的地方。"""
    if fake:
        host, pico_side = LoopbackTransport.pair()
        return host, FakePico(pico_side)
    return SerialTransport(port), None


def make_link(fake: bool, port: str | None, log_path=None, threaded: bool = False):
    """預設在子行程執行連線（ProcessLink）；threaded=True 用原本的執行緒版（與 pygame 共用 GIL）。"""
    spec = TransportSpec("fake", None) if fake else TransportSpec("serial", port)
    return (ThreadedLink if threaded else ProcessLink)(spec, log_path)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fake", action="store_true", help="use the built-in fake Pico (no hardware)")
    ap.add_argument("--threaded-link", action="store_true",
                    help="run the link in a thread of the main process (for comparison only: TOF may stall while pygame holds the GIL)")
    ap.add_argument("--port", help="serial port to use instead of searching by USB VID")
    ap.add_argument("--repeat", type=int, default=1, help="number of rounds per scenario")
    ap.add_argument("--run", help=f"scenarios to run at startup, comma-separated: {','.join(SCENARIOS)} or all")
    ap.add_argument("--exit-when-done", action="store_true", help="quit when --run has finished")
    a = ap.parse_args()
    if a.fake and a.port:
        ap.error("--fake and --port cannot be used together")
    run_keys = None
    if a.run:
        run_keys = AUTO_ALL if a.run == "all" else a.run.split(",")
        bad = [k for k in run_keys if k not in SCENARIOS]
        if bad:
            ap.error(f"unknown scenario {bad}; choose from {list(SCENARIOS)}")
    for w in config.check():
        print("[config warning]", w)

    link = make_link(a.fake, a.port, threaded=a.threaded_link)
    logger = link.logger
    app = App(link, logger, repeat=a.repeat)

    # 先完成 pygame 初始化、建立視窗、載入字型，再開始連線送 TOF：
    # 這些步驟會長時間佔住 GIL，期間 TX 執行緒送不出 TOF，間隔超過 500 ms 時 Pico 會進入 FAILSAFE。
    pygame.init()
    # 以 1920×1080 繪製；SCALED 讓視窗可縮放、全螢幕（F 鍵）時等比例放大，滑鼠座標自動換算
    scr = pygame.display.set_mode((config.SCREEN_W, config.SCREEN_H), pygame.SCALED | pygame.RESIZABLE)
    fit_window()
    pygame.display.set_caption("Level Crossing Warning System — Simulator")
    # pygame 預設開啟文字輸入；開著中文輸入法時字母鍵會被輸入法吃掉、收不到 KEYDOWN。
    # 模擬器沒有文字輸入框，關掉文字輸入讓 T/C/R/F/D 直接當快捷鍵。
    pygame.key.stop_text_input()
    renderer = Renderer(load_fonts())      # 字型與靜態背景也在連線前準備好

    link.start()
    if run_keys:
        app.run_scenarios(run_keys)
    clock = pygame.time.Clock()
    clock.tick()
    try:
        running = True
        while running:
            dt = clock.tick(config.FPS) / 1000
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    running = False
                elif e.type == pygame.KEYDOWN:
                    app.on_key(e.key, e.scancode)
                elif e.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEMOTION):
                    app.on_mouse(e)
            app.step(dt)
            renderer.draw(scr, app)
            pygame.display.flip()
            if a.exit_when_done and run_keys and not app.runner.busy:
                running = False
    finally:
        link.stop()
        logger.close()
        pygame.quit()
    print(f"Rounds completed: {app.runner.completed}, aborted: {app.runner.aborted}")
    print(f"Log file: {logger.path}")


if __name__ == "__main__":
    sys.exit(main())

"""模擬器進入點。

    .venv\\Scripts\\python main.py                # 依 USB VID 自動尋找 Pico
    .venv\\Scripts\\python main.py --port COM5    # 指定 port
    .venv\\Scripts\\python main.py --fake         # 接假 Pico（無硬體）
    .venv\\Scripts\\python main.py --fake --run 2 --repeat 10 --exit-when-done   # 自動量測

UI：上方按鈕執行情境 / 切換故障 / 設定重複次數 N；滑鼠左鍵拖曳玩具車。
按鍵：T 派出列車　C 放出/移除玩具車　R 重設　F1 tof_silent　F2 tof_stuck　F3 ir_stuck(A,0)

核心原則：柵欄、燈號、號誌只依 Pico 回傳的 GATE、LAMP、SIG 顯示，模擬器不做判斷。
"""
import argparse
import math
import os
import sys
import time
from dataclasses import dataclass
from typing import Callable

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")   # 連線子行程（spawn）也會 import 本檔
import pygame

import config
from fake_pico import FakePico
from link import Link, LoopbackTransport, Msg, SerialTransport, Transport
from link_proc import ProcessLink, ThreadedLink, TransportSpec
from logger import Logger
from scenarios import AUTO_ALL, SCENARIOS, ScenarioRunner, cleanup
from sensors import FaultInjector, IrSensors, TofSource, tof_ray_hits
from world import World, car_rect

# 顏色（非可調參數）
BG = (24, 26, 30)
PANEL_BG = (32, 34, 40)
TRACK = (70, 70, 78)
ROAD = (52, 56, 64)
CROSSING = (95, 90, 70)
STOP_LINE = (230, 230, 230)
BEAM_CLEAR = (60, 200, 90)
BEAM_BLOCKED = (240, 60, 60)
TOF_RAY = (240, 200, 40)
TOF_RAY_DIM = (95, 85, 40)
TRAIN = (70, 130, 220)
CAR = (230, 140, 40)
CAR_DRAG = (255, 190, 90)
TEXT = (220, 220, 220)
TEXT_DIM = (150, 150, 150)
WARN = (255, 170, 60)
UNKNOWN_GRAY = (110, 110, 110)
GATE_ARM = (240, 240, 240)
LAMP_ON = (255, 40, 40)
LAMP_OFF = (70, 20, 20)
SIG_COLORS = {"R": (240, 40, 40), "G": (40, 220, 80), "OFF": (35, 35, 35)}
BTN = (60, 64, 76)
BTN_HOVER = (78, 84, 100)
BTN_ON = (40, 110, 170)

OX, OY = config.VIEW_ORIGIN_PX
S = config.PX_PER_MM
UNKNOWN = "UNKNOWN"


def px(x: float, y: float) -> tuple[int, int]:
    return round(OX + x * S), round(OY + y * S)


def mm(p: tuple[int, int]) -> tuple[float, float]:
    return (p[0] - OX) / S, (p[1] - OY) / S


def px_rect(r) -> pygame.Rect:
    (x1, y1), (x2, y2) = px(r[0], r[1]), px(r[2], r[3])
    return pygame.Rect(x1, y1, x2 - x1, y2 - y1)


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


def gate_arms(deg: float) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """回傳兩支柵欄 (支點, 端點)，mm。0° = 升起（沿道路指離軌道），90° = 放下（橫跨道路）。"""
    x1, x2 = config.CROSSING_X
    length = x2 - x1
    s, c = math.sin(math.radians(deg)), math.cos(math.radians(deg))
    north = (x1, -config.GATE_Y_OFFSET)
    south = (x2, config.GATE_Y_OFFSET)
    return [(north, (north[0] + length * s, north[1] - length * c)),
            (south, (south[0] - length * s, south[1] + length * c))]


# ---------------------------------------------------------------- UI 按鈕

@dataclass
class Button:
    label: Callable[[], str] | str
    on_click: Callable[[], None]
    active: Callable[[], bool] = lambda: False
    rect: pygame.Rect | None = None

    def text(self) -> str:
        return self.label() if callable(self.label) else self.label


def layout_buttons(rows: list[list[Button]], font: pygame.font.Font) -> None:
    for row, y in zip(rows, config.BUTTON_ROWS_PX):
        x = config.BUTTON_GAP_PX
        for b in row:
            w = font.size(b.text())[0] + 2 * config.BUTTON_PAD_PX
            b.rect = pygame.Rect(x, y, w, config.BUTTON_H_PX)
            x += w + config.BUTTON_GAP_PX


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
        self._laid_out = False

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

    def _make_buttons(self) -> list[list[Button]]:
        def scn(key):
            return Button(SCENARIOS[key].label, lambda: self.run_scenarios([key]),
                          lambda: bool(self.runner.current and self.runner.current[0].key == key))
        row1 = [scn(k) for k in SCENARIOS] + [
            Button("全部 1-5", lambda: self.run_scenarios(AUTO_ALL)),
            Button("重設", self.reset),
        ]
        row2 = [
            Button("N -10", lambda: self.set_repeat(self.repeat - 10)),
            Button("N -", lambda: self.set_repeat(self.repeat - 1)),
            Button(lambda: f"N = {self.repeat}", lambda: None),
            Button("N +", lambda: self.set_repeat(self.repeat + 1)),
            Button("N +10", lambda: self.set_repeat(self.repeat + 10)),
            Button("tof_silent", self.toggle_tof_silent, lambda: self.faults.tof_silent),
            Button("tof_stuck", self.toggle_tof_stuck, lambda: self.faults.tof_stuck is not None),
            Button("ir_stuck(A,0)", self.toggle_ir_stuck_a, lambda: "A" in self.faults.ir_stuck),
        ]
        return [row1, row2]

    # ---- 輸入 ----

    def on_key(self, key: int) -> None:
        if key == pygame.K_t and self.world.train is None:
            self.world.spawn_train()
        elif key == pygame.K_c:
            self.world.set_car(None if self.world.car else config.CAR_PARK)
            self.drag_offset = None
        elif key == pygame.K_r:
            self.reset()
        elif key == pygame.K_F1:
            self.toggle_tof_silent()
        elif key == pygame.K_F2:
            self.toggle_tof_stuck()
        elif key == pygame.K_F3:
            self.toggle_ir_stuck_a()

    def on_mouse(self, e: pygame.event.Event) -> None:
        if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            for b in (b for row in self.buttons for b in row):
                if b.rect and b.rect.collidepoint(e.pos):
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
            self.pico.apply(m)              # CONNECT / DISCONNECT 會把 pico_view 重設為 UNKNOWN
            if m.kind == "CONNECT":
                self.resend_blocked_ir()
        self.runner.step()
        self.world.update(dt, self.pico.sig)
        self.link.publish_tof()             # ProcessLink：把本幀的 ToF 交給連線子行程
        self.send_ir(self.faults.filter_ir(self.irs.check(self.world.train)))

    def draw(self, scr: pygame.Surface, font: pygame.font.Font) -> None:
        if not self._laid_out:
            layout_buttons(self.buttons, font)
            self._laid_out = True
        scr.fill(BG)
        ty1, ty2 = config.CROSSING_Y
        cx1, cx2 = config.CROSSING_X
        pygame.draw.rect(scr, ROAD, (px(cx1, 0)[0], 0, round((cx2 - cx1) * S), config.SCREEN_H))
        pygame.draw.rect(scr, TRACK, (0, px(0, ty1)[1], config.SCREEN_W, round((ty2 - ty1) * S)))
        pygame.draw.rect(scr, CROSSING, px_rect((cx1, ty1, cx2, ty2)))
        pygame.draw.line(scr, STOP_LINE, px(config.STOP_LINE_X, ty1), px(config.STOP_LINE_X, ty2), 2)

        train_r, car_r = self.world.snapshot
        if train_r:
            pygame.draw.rect(scr, TRAIN, px_rect(train_r))
        if car_r:
            pygame.draw.rect(scr, CAR_DRAG if self.drag_offset else CAR, px_rect(car_r))

        for bid, bx in self.irs.beams.items():
            col = BEAM_BLOCKED if self.irs.state[bid] else BEAM_CLEAR
            pygame.draw.line(scr, col, px(bx, ty1), px(bx, ty2), 3)
            scr.blit(font.render(bid, True, col), px(bx - 15, ty1 - 80))

        # ToF 錐形：每條射線畫到擋住它的物體（亮）或畫面下緣（暗）
        xs, ys = config.TOF_POS
        y_edge = mm((0, config.PANEL_TOP_PX))[1]
        for dx, dy, d in tof_ray_hits((train_r, car_r)):
            reach = d if d is not None else (y_edge - ys) / dy
            end = px(xs + dx * reach, ys + dy * reach)
            pygame.draw.line(scr, TOF_RAY if d is not None else TOF_RAY_DIM, px(xs, ys), end, 1)
            if d is not None:
                pygame.draw.circle(scr, TOF_RAY, end, 2)
        pygame.draw.circle(scr, TOF_RAY, px(xs, ys), 4)

        self.draw_pico(scr)
        self.draw_buttons(scr, font)
        self.draw_panel(scr, font)

    def draw_pico(self, scr: pygame.Surface) -> None:
        """柵欄、燈號、號誌：只依 pico_view；未知時畫灰色。"""
        p = self.pico
        gate_col = UNKNOWN_GRAY if p.gate is None else GATE_ARM
        for pivot, tip in gate_arms(p.gate if p.gate is not None else config.GATE_UP_DEG):
            pygame.draw.line(scr, gate_col, px(*pivot), px(*tip), 4)
            pygame.draw.circle(scr, gate_col, px(*pivot), 6)

        r = max(2, round(config.LAMP_RADIUS * S))
        for i, pos in enumerate(config.LAMP_POS):
            col = UNKNOWN_GRAY if p.lamp is None else (LAMP_ON if p.lamp[i] else LAMP_OFF)
            pygame.draw.circle(scr, col, px(*pos), r)

        r = max(2, round(config.SIGNAL_RADIUS * S))
        pygame.draw.circle(scr, SIG_COLORS.get(p.sig, UNKNOWN_GRAY), px(*config.SIGNAL_POS), r)
        pygame.draw.circle(scr, TEXT, px(*config.SIGNAL_POS), r, 1)

    def draw_buttons(self, scr: pygame.Surface, font: pygame.font.Font) -> None:
        mouse = pygame.mouse.get_pos()
        for b in (b for row in self.buttons for b in row):
            col = BTN_ON if b.active() else (BTN_HOVER if b.rect.collidepoint(mouse) else BTN)
            pygame.draw.rect(scr, col, b.rect, border_radius=4)
            t = font.render(b.text(), True, TEXT)
            scr.blit(t, t.get_rect(center=b.rect.center))

    def draw_panel(self, scr: pygame.Surface, font: pygame.font.Font) -> None:
        top = config.PANEL_TOP_PX
        pygame.draw.rect(scr, PANEL_BG, (0, top, config.SCREEN_W, config.SCREEN_H - top))
        p, tr, lk = self.pico, self.world.train, self.link
        rtt = "—" if lk.last_rtt_ms is None else f"{lk.last_rtt_ms:.2f} ms"
        off = "—" if lk.last_offset_us is None else f"{lk.last_offset_us / 1000:+.1f} ms"
        tof_true = "—" if self.tof.true is None else round(self.tof.true)
        tof_sent = "不送" if self.tof.sent is None else self.tof.sent
        faults = ", ".join(self.faults.active())
        lines = [
            (f"連線: OK  port: {lk.port_name}   RTT: {rtt}   時鐘偏移: {off}" if lk.connected else
             f"連線: 未連線，重試中（{lk.connect_attempts} 次）  {lk.last_error or ''}",
             TEXT if lk.connected else WARN),
            (f"STATE: {p.state}   GATE: {'UNKNOWN' if p.gate is None else p.gate}   "
             f"LAMP: {'UNKNOWN' if p.lamp is None else '%d,%d' % p.lamp}   SIG: {p.sig}", TEXT),
            (f"TX: {lk.tx_count}   RX: {lk.rx_count}   DROP: {lk.drop_count}", TEXT),
            (f"ToF 真值: {tof_true}   送出: {tof_sent}", TEXT),
            (f"故障: {faults or '無'}", WARN if faults else TEXT),
            (f"情境: {self.runner.status()}", TEXT),
            ("列車: " + ("無" if tr is None else
                        f"x_head={tr.x_head:.0f} mm  v={tr.v:.0f} mm/s{'  煞車中' if tr.braking else ''}"), TEXT),
            ("滑鼠拖曳玩具車  T 派車  C 玩具車  R 重設  F1-F3 故障", TEXT_DIM),
        ]
        y = top + 8
        for s, col in lines:
            scr.blit(font.render(s, True, col), (10, y))
            y += config.LINE_H_PX
        x2, y = config.PANEL_COL2_PX, top + 8
        scr.blit(font.render(f"最近 DROP（{config.DROP_SHOW_N} 行）", True, TEXT_DIM), (x2, y))
        for s in list(lk.drops):
            y += config.LINE_H_PX
            scr.blit(font.render(s[:60], True, TEXT), (x2, y))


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
    ap.add_argument("--fake", action="store_true", help="接假 Pico（無硬體）")
    ap.add_argument("--threaded-link", action="store_true",
                    help="連線改在主行程的執行緒執行（舊作法；pygame 佔住 GIL 時 TOF 會停頓，只供比較）")
    ap.add_argument("--port", help="指定 COM port，不依 VID 自動尋找")
    ap.add_argument("--repeat", type=int, default=1, help="每個情境自動重複次數 N")
    ap.add_argument("--run", help=f"啟動後自動執行的情境，逗號分隔：{','.join(SCENARIOS)} 或 all")
    ap.add_argument("--exit-when-done", action="store_true", help="--run 跑完後自動結束")
    a = ap.parse_args()
    if a.fake and a.port:
        ap.error("--fake 與 --port 不能同時使用")
    run_keys = None
    if a.run:
        run_keys = AUTO_ALL if a.run == "all" else a.run.split(",")
        bad = [k for k in run_keys if k not in SCENARIOS]
        if bad:
            ap.error(f"未知情境 {bad}；可用 {list(SCENARIOS)}")
    for w in config.check():
        print("[config 警告]", w)

    link = make_link(a.fake, a.port, threaded=a.threaded_link)
    logger = link.logger
    app = App(link, logger, repeat=a.repeat)

    # 先完成 pygame 初始化、建立視窗、載入字型，再開始連線送 TOF：
    # 這些步驟會長時間佔住 GIL，期間 TX 執行緒送不出 TOF，間隔超過 500 ms 時 Pico 會進入 FAILSAFE。
    pygame.init()
    scr = pygame.display.set_mode((config.SCREEN_W, config.SCREEN_H))
    pygame.display.set_caption("平交道模擬器")
    # Windows：微軟正黑體；macOS：黑體（STHeiti）或 Arial Unicode（macOS 的 Arial 沒有中文字）
    font = pygame.font.SysFont("microsoftjhenghei,microsoftyahei,stheitimedium,arialunicode,arial", config.FONT_SIZE)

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
                    app.on_key(e.key)
                elif e.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEMOTION):
                    app.on_mouse(e)
            app.step(dt)
            app.draw(scr, font)
            pygame.display.flip()
            if a.exit_when_done and run_keys and not app.runner.busy:
                running = False
    finally:
        link.stop()
        logger.close()
        pygame.quit()
    print(f"情境完成 {app.runner.completed}、中止 {app.runner.aborted}")
    print(f"紀錄檔：{logger.path}")


if __name__ == "__main__":
    sys.exit(main())

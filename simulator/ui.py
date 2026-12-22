"""畫面繪製：只負責顯示，不做任何判斷、不改變模擬狀態。

版面（以 1920×1080 繪製，視窗依螢幕等比例縮放，F 鍵全螢幕）：
    上方標題列：系統名稱、Pico 連線狀態、目前執行的情境
    左側操作欄：Demo 情境 1–4、重設、圖例、快捷鍵
    中間場景：平交道俯視圖（列車、車輛、感測器由模擬器產生；柵欄、警示燈、號誌只依 Pico 回傳顯示）
    下方資訊卡：Pico 狀態機、感測器與輸出、事件時間軸

核心原則不變：柵欄、燈號、號誌只依 PicoView（Pico 回傳的 GATE、LAMP、SIG）繪製。
"""
import math
import random
import warnings

import pygame

import config
from sensors import tof_ray_hits

# ---------------------------------------------------------------- 座標

W, H = config.SCREEN_W, config.SCREEN_H
OX, OY = config.VIEW_ORIGIN_PX
S = config.PX_PER_MM
SCENE = pygame.Rect(config.SIDEBAR_W_PX, config.HEADER_H_PX,
                    W - config.SIDEBAR_W_PX, config.SCENE_BOTTOM_PX - config.HEADER_H_PX)


def px(x: float, y: float) -> tuple[int, int]:
    return round(OX + x * S), round(OY + y * S)


def mm(p: tuple[int, int]) -> tuple[float, float]:
    return (p[0] - OX) / S, (p[1] - OY) / S


def px_rect(r) -> pygame.Rect:
    (x1, y1), (x2, y2) = px(r[0], r[1]), px(r[2], r[3])
    return pygame.Rect(x1, y1, x2 - x1, y2 - y1)


def gate_arms(deg: float) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """回傳兩支柵欄 (支點, 端點)，mm。0° = 升起（沿道路指離軌道），90° = 放下（橫跨道路）。"""
    x1, x2 = config.CROSSING_X
    length = x2 - x1
    s, c = math.sin(math.radians(deg)), math.cos(math.radians(deg))
    north = (x1, -config.GATE_Y_OFFSET)
    south = (x2, config.GATE_Y_OFFSET)
    return [(north, (north[0] + length * s, north[1] - length * c)),
            (south, (south[0] - length * s, south[1] + length * c))]


# ---------------------------------------------------------------- 配色（非可調參數）

BG = (236, 239, 244)
HEADER = (17, 26, 43)
HEADER_SUB = (160, 175, 198)
WHITE = (255, 255, 255)
CARD = (255, 255, 255)
BORDER = (217, 222, 230)
TEXT = (28, 38, 56)
TEXT2 = (88, 102, 125)
TEXT3 = (145, 157, 175)
ACCENT = (37, 99, 235)
ACCENT_SOFT = (225, 236, 254)
HOVER = (243, 246, 250)
OK = (22, 163, 74)
WARN = (217, 119, 6)
DANGER = (220, 38, 38)
PURPLE = (124, 58, 237)

GRASS = (142, 178, 104)
GRASS_DOTS = ((132, 168, 95), (154, 190, 114), (124, 160, 88), (160, 194, 120))
TREE = ((74, 122, 62), (92, 142, 74), (112, 162, 88))
ASPHALT = (74, 78, 86)
ASPHALT_DOTS = ((66, 70, 78), (84, 88, 96), (92, 96, 104))
ROAD_WHITE = (236, 238, 240)
ROAD_YELLOW = (240, 190, 40)
PANEL = (118, 120, 122)
BALLAST = (158, 150, 140)
BALLAST_DOTS = ((140, 132, 124), (176, 168, 158), (128, 122, 116), (190, 184, 174))
SLEEPER = (196, 192, 184)
SLEEPER_EDGE = (150, 146, 140)
RAIL = (92, 96, 104)
RAIL_HI = (214, 218, 224)

TRAIN_BODY = (246, 247, 249)
TRAIN_ROOF = (212, 216, 223)
TRAIN_EDGE = (58, 66, 84)
TRAIN_STRIPE = (37, 99, 235)
TRAIN_ACCENT = (245, 158, 11)
TRAIN_GLASS = (36, 48, 68)
CAR_BODY = (214, 56, 48)
CAR_DRAG = (239, 98, 80)
CAR_ROOF = (190, 44, 38)
CAR_GLASS = (52, 68, 92)
SHADOW = (0, 0, 0, 55)

BEAM_CLEAR = (34, 197, 94)
BEAM_BLOCKED = (239, 68, 68)
TOF = (250, 204, 21)
HOUSING = (30, 32, 36)
LAMP_ON = (255, 50, 40)
LAMP_OFF = (88, 30, 28)
SIG_R = (239, 48, 48)
SIG_G = (34, 197, 94)
SIG_DIM = (52, 56, 62)
GATE_YELLOW = (250, 204, 21)
GATE_BLACK = (26, 26, 28)
UNKNOWN_GRAY = (150, 155, 162)

# 狀態：顯示名稱、顏色、說明
STATE_INFO = {
    "IDLE": ("Idle", OK, "No train nearby\nGates open, lights off, signal green"),
    "WARNING": ("Warning", WARN, "Train approaching\nLights flash and the bell rings\nGates close after 3 s"),
    "MONITOR": ("Monitoring", ACCENT, "Gates closed\nToF sensor checks for a trapped car"),
    "CROSSING": ("Crossing", PURPLE, "Train is passing\nTrapped-car detection is paused so the train is not taken for a car"),
    "EMERGENCY": ("Emergency", DANGER, "Car trapped or button pressed\nSignal red: train must stop"),
    "FAILSAFE": ("Fail-safe", (127, 29, 29), "Sensor or software failure\nGates closed, signal red\nOnly a reboot clears it"),
    "UNKNOWN": ("Offline", UNKNOWN_GRAY, "Waiting for the Pico to report"),
}
BEAM_INFO = {"A": "Near", "E": "Entry", "X": "Exit"}
KIND_COLOR = {"ok": OK, "warn": WARN, "danger": DANGER, "info": ACCENT, "muted": TEXT3}

# 背景的樹（mm）：避開軌道、道路、光束、警示燈與號誌
TREES = ((120, -430, 70), (560, -520, 55), (980, -440, 80), (1420, -500, 60),
         (220, 440, 75), (760, 520, 60), (1240, 450, 70), (1600, 560, 50),
         (2620, -440, 75), (3020, -520, 65), (2700, 470, 60), (3120, 420, 80))


# ---------------------------------------------------------------- 視窗與字型

FONT_NAMES = "segoeui,arial,helveticaneue"


def load_fonts() -> dict[str, pygame.font.Font]:
    """Windows：Segoe UI；macOS：Arial。畫面文字全為英文，不需要中文字型。"""
    return {k: pygame.font.SysFont(FONT_NAMES, size) for k, size in config.FONT_SIZES.items()}


def fit_window() -> None:
    """螢幕比 1920×1080 小時把視窗等比例縮小到放得下（畫面內容由 pygame.SCALED 縮放）。"""
    try:
        dw, dh = pygame.display.get_desktop_sizes()[0]
        k = min(dw * 0.96 / W, (dh - 90) / H)
        if k < 1:
            with warnings.catch_warnings():       # from_display_module 會提示改用 Window API；這裡只調整大小
                warnings.simplefilter("ignore", DeprecationWarning)
                win = pygame.Window.from_display_module()
            win.size = (round(W * k), round(H * k))
            win.position = pygame.WINDOWPOS_CENTERED
    except (pygame.error, AttributeError, IndexError):
        pass


# ---------------------------------------------------------------- 版面

SIDE_X, SIDE_W = 20, config.SIDEBAR_W_PX - 40
SCN_Y0, SCN_H, SCN_STEP = 146, 76, 84


def layout(buttons) -> None:
    """依 Button.group 排列左側操作欄：情境一列一個，其他動作接在下面。"""
    y = SCN_Y0
    for b in buttons:
        if b.group == "scenario":
            b.rect = pygame.Rect(SIDE_X, y, SIDE_W, SCN_H)
            y += SCN_STEP
    y += 8
    for b in buttons:
        if b.group != "scenario":
            b.rect = pygame.Rect(SIDE_X, y, SIDE_W, 62)
            y += 70


# ---------------------------------------------------------------- 繪圖

class Renderer:
    def __init__(self, fonts: dict[str, pygame.font.Font]):
        self.f = fonts
        self._cache: dict = {}
        self._cursor = None
        self.t = 0.0
        self.background = self._build_background()
        self.overlay = pygame.Surface(SCENE.size, pygame.SRCALPHA)
        self.glow = {c: _glow(c, 34) for c in (LAMP_ON, SIG_R, SIG_G)}
        self.beam_glow = _glow(BEAM_BLOCKED, 16)

    # ---- 文字 ----

    def text(self, scr, s: str, size: str, color, pos, anchor: str = "topleft") -> pygame.Rect:
        key = (s, size, color)
        surf = self._cache.get(key)
        if surf is None:
            if len(self._cache) > 800:
                self._cache.clear()
            surf = self._cache[key] = self.f[size].render(s, True, color)
        r = surf.get_rect(**{anchor: pos})
        scr.blit(surf, r)
        return r

    def fit(self, s: str, size: str, width: int) -> str:
        """超過寬度時截斷並加「…」。"""
        f = self.f[size]
        if f.size(s)[0] <= width:
            return s
        while s and f.size(s + "…")[0] > width:
            s = s[:-1]
        return s + "…"

    def wrap(self, s: str, size: str, width: int) -> list[str]:
        """以單字為單位換行。"""
        f, lines = self.f[size], []
        for para in s.split("\n"):
            cur = ""
            for word in para.split():
                joined = f"{cur} {word}" if cur else word
                if cur and f.size(joined)[0] > width:
                    lines.append(cur)
                    joined = word
                cur = joined
            lines.append(cur)
        return lines

    def tag(self, scr, s: str, center, color=TEXT, size: str = "xs", bg=WHITE, alpha: int = 235) -> pygame.Rect:
        """場景上的小標籤（白底圓角）。"""
        w, h = self.f[size].size(s)
        r = pygame.Rect(0, 0, w + 18, h + 8)
        r.center = center
        box = pygame.Surface(r.size, pygame.SRCALPHA)
        pygame.draw.rect(box, (*bg, alpha), box.get_rect(), border_radius=r.h // 2)
        scr.blit(box, r)
        self.text(scr, s, size, color, r.center, "center")
        return r

    # ---- 靜態背景（只畫一次）----

    def _build_background(self) -> pygame.Surface:
        bg = pygame.Surface(SCENE.size)
        rng = random.Random(7)

        def L(x, y):        # 世界座標 → 場景區內座標
            p = px(x, y)
            return p[0] - SCENE.x, p[1] - SCENE.y

        def noise(rect, base, dots, n, size=(2, 3)):
            bg.fill(base, rect)
            r = pygame.Rect(rect)
            for _ in range(n):
                s = rng.choice(size)
                bg.fill(rng.choice(dots), (r.x + rng.randrange(max(1, r.w)), r.y + rng.randrange(max(1, r.h)), s, s))

        ty1, ty2 = config.CROSSING_Y
        cx1, cx2 = config.CROSSING_X
        (_, t1), (_, t2) = L(0, ty1 - 12), L(0, ty2 + 12)        # 道床比軌道範圍稍寬
        (r1, _), (r2, _) = L(cx1, 0), L(cx2, 0)
        (_, k1), (_, k2) = L(0, ty1), L(0, ty2)

        # 草地與樹
        noise(bg.get_rect(), GRASS, GRASS_DOTS, 9000)
        for x, y, rad in TREES:
            cx, cy = L(x, y)
            rr = round(rad * S)
            sh = pygame.Surface((rr * 2 + 8, rr * 2 + 8), pygame.SRCALPHA)
            pygame.draw.circle(sh, (0, 0, 0, 50), (rr + 4, rr + 4), rr)
            bg.blit(sh, (cx - rr + 3, cy - rr + 5))
            pygame.draw.circle(bg, TREE[0], (cx, cy), rr)
            pygame.draw.circle(bg, TREE[1], (cx - rr // 5, cy - rr // 5), round(rr * 0.78))
            pygame.draw.circle(bg, TREE[2], (cx - rr // 3, cy - rr // 3), round(rr * 0.4))

        # 道床（碎石）
        noise((0, t1, SCENE.w, t2 - t1), BALLAST, BALLAST_DOTS, 5000)
        bg.fill((122, 116, 108), (0, t1, SCENE.w, 2))
        bg.fill((122, 116, 108), (0, t2 - 2, SCENE.w, 2))

        # 道路（柏油）
        noise((r1, 0, r2 - r1, SCENE.h), ASPHALT, ASPHALT_DOTS, 3500)
        for ex in (r1, r2 - 3):
            bg.fill((58, 60, 66), (ex, 0, 3, SCENE.h))
        for ex in (r1 + 6, r2 - 10):                            # 路面邊線
            bg.fill(ROAD_WHITE, (ex, 0, 4, SCENE.h))
        mid = (r1 + r2) // 2
        for dx in (-5, 3):                                      # 雙黃線（平交道上不畫）
            bg.fill(ROAD_YELLOW, (mid + dx, 0, 3, t1 - 70))
            bg.fill(ROAD_YELLOW, (mid + dx, t2 + 70, 3, SCENE.h - t2 - 70))
        # 汽車停止線與路面「STOP」字（靠右行駛：往下的車道在左、往上的車道在右）
        _, sy1 = L(0, -config.GATE_Y_OFFSET - 60)
        _, sy2 = L(0, config.GATE_Y_OFFSET + 60)
        bg.fill(ROAD_WHITE, (r1 + 10, sy1 - 4, mid - r1 - 14, 8))
        bg.fill(ROAD_WHITE, (mid + 6, sy2 - 4, r2 - mid - 16, 8))
        self.text(bg, "STOP", "xs", ROAD_WHITE, ((r1 + mid) // 2, sy1 - 44), "center")
        self.text(bg, "STOP", "xs", ROAD_WHITE, ((mid + r2) // 2, sy2 + 44), "center")

        # 平交道鋪面（混凝土版）與黃色網狀線
        cross = pygame.Rect(r1 + 2, t1, r2 - r1 - 4, t2 - t1)
        bg.fill(PANEL, cross)
        for k in range(1, 4):
            xx = cross.x + cross.w * k // 4
            bg.fill((100, 102, 104), (xx, cross.y, 2, cross.h))
        hatch = pygame.Surface(cross.size, pygame.SRCALPHA)
        for k in range(-cross.h, cross.w + cross.h, 22):
            pygame.draw.line(hatch, (*ROAD_YELLOW, 170), (k, 0), (k + cross.h, cross.h), 3)
            pygame.draw.line(hatch, (*ROAD_YELLOW, 170), (k, cross.h), (k + cross.h, 0), 3)
        pygame.draw.rect(hatch, (*ROAD_YELLOW, 230), hatch.get_rect(), 4)
        bg.blit(hatch, cross)

        # 枕木（平交道內不畫）
        x = -600
        while x < 4200:
            sx, _ = L(x, 0)
            if not (r1 - 8 <= sx <= r2 + 8):
                _, s1 = L(0, -80)
                _, s2 = L(0, 80)
                pygame.draw.rect(bg, SLEEPER, (sx - 6, s1, 12, s2 - s1), border_radius=2)
                pygame.draw.rect(bg, SLEEPER_EDGE, (sx - 6, s1, 12, s2 - s1), 1, border_radius=2)
            x += 75
        # 鋼軌（平交道內畫輪緣槽）
        for ry in (-40, 40):
            _, yy = L(0, ry)
            bg.fill((40, 42, 46), (r1, yy - 5, r2 - r1, 10))
            bg.fill((70, 70, 72), (0, yy - 4, SCENE.w, 8))
            bg.fill(RAIL, (0, yy - 3, SCENE.w, 6))
            bg.fill(RAIL_HI, (0, yy - 1, SCENE.w, 2))

        # 列車停車線
        sx, _ = L(config.STOP_LINE_X, 0)
        bg.fill(WHITE, (sx - 4, k1, 8, k2 - k1))
        self.tag(bg, "Train stop line", (sx, k1 - 26), TEXT)
        # 行進方向
        self.tag(bg, "Train direction  →", (110, k1 - 26), TEXT2)
        return bg

    # ---- 主繪圖 ----

    def draw(self, scr: pygame.Surface, app) -> None:
        self.t = pygame.time.get_ticks() / 1000
        if any(b.rect is None for b in app.buttons):
            layout(app.buttons)
        scr.fill(BG)
        self.draw_scene(scr, app)
        self.draw_header(scr, app)
        self.draw_sidebar(scr, app)
        self.draw_cards(scr, app)
        if app.debug:
            self.draw_debug(scr, app)
        self._update_cursor(app)

    # ---- 場景 ----

    def draw_scene(self, scr, app) -> None:
        scr.blit(self.background, SCENE.topleft)
        scr.set_clip(SCENE)
        train_r, car_r = app.world.snapshot
        ov = self.overlay
        ov.fill((0, 0, 0, 0))

        def loc(p):
            return p[0] - SCENE.x, p[1] - SCENE.y

        # ToF 錐形視野
        xs, ys = config.TOF_POS
        y_edge = mm((0, SCENE.bottom - 24))[1]
        pts, hits = [px(xs, ys)], []
        for dx, dy, d in tof_ray_hits((train_r, car_r)):
            reach = d if d is not None else (y_edge - ys) / dy
            end = px(xs + dx * reach, ys + dy * reach)
            pts.append(end)
            if d is not None:
                hits.append(end)
        cone = TOF if app.tof.sent is not None else UNKNOWN_GRAY     # 停止送值：錐形變灰
        local = [loc(p) for p in pts]
        pygame.draw.polygon(ov, (*cone, 60), local)
        for p in local[1:]:
            pygame.draw.line(ov, (*cone, 110), local[0], p, 1)
        pygame.draw.line(ov, (*cone, 200), local[0], local[1], 2)
        pygame.draw.line(ov, (*cone, 200), local[0], local[-1], 2)

        # 列車頭燈光束
        tr = app.world.train
        if train_r and tr is not None:
            r = px_rect(train_r)
            nose = (r.right, r.centery)
            beam = [loc((nose[0] - 4, nose[1] - r.h // 2 + 8)), loc((nose[0] + 170, nose[1] - r.h)),
                    loc((nose[0] + 170, nose[1] + r.h)), loc((nose[0] - 4, nose[1] + r.h // 2 - 8))]
            pygame.draw.polygon(ov, (255, 246, 196, 55), beam)
        # 柵欄影子
        deg = app.pico.gate if app.pico.gate is not None else config.GATE_UP_DEG
        for pivot, tip in gate_arms(deg):
            a, b = px(*pivot), px(*tip)
            pygame.draw.line(ov, (0, 0, 0, 70), loc((a[0] + 5, a[1] + 8)), loc((b[0] + 5, b[1] + 8)), 10)
        scr.blit(ov, SCENE.topleft)

        # 紅外線光束
        self.draw_beams(scr, app)

        # 列車、車輛
        if train_r:
            self.draw_train(scr, px_rect(train_r), tr)
        if car_r:
            self.draw_car(scr, px_rect(car_r), app.drag_offset is not None, app)

        # ToF 命中點與感測器本體
        for h in hits:
            pygame.draw.circle(scr, HOUSING, h, 6)
            pygame.draw.circle(scr, cone, h, 4)
        tp = px(xs, ys)
        pygame.draw.rect(scr, HOUSING, (tp[0] - 14, tp[1] - 11, 28, 20), border_radius=4)
        pygame.draw.circle(scr, cone, (tp[0], tp[1] + 4), 5)
        self.tag(scr, "ToF sensor", (tp[0], tp[1] - 34), TEXT)

        self.draw_pico_outputs(scr, app.pico)
        self.draw_hint(scr, app)

        st = app.pico.state
        if st in ("EMERGENCY", "FAILSAFE"):
            a = 0.55 + 0.45 * math.sin(self.t * 6)
            col = STATE_INFO[st][1]
            edge = pygame.Surface(SCENE.size, pygame.SRCALPHA)
            for i in range(10):
                pygame.draw.rect(edge, (*col, round((140 - i * 13) * a)), edge.get_rect().inflate(-i * 2, -i * 2), 2)
            scr.blit(edge, SCENE.topleft)
        scr.set_clip(None)

    def draw_beams(self, scr, app) -> None:
        ty1, ty2 = config.CROSSING_Y
        for bid, bx in app.irs.beams.items():
            blocked = app.irs.state[bid]
            col = BEAM_BLOCKED if blocked else BEAM_CLEAR
            (x, y1), (_, y2) = px(bx, ty1 - 40), px(bx, ty2 + 40)
            if blocked:
                for yy in range(y1, y2, 12):
                    scr.blit(self.beam_glow, self.beam_glow.get_rect(center=(x, yy)))
                pygame.draw.line(scr, col, (x, y1), (x, y2), 3)
            else:
                for yy in range(y1, y2, 10):
                    pygame.draw.line(scr, col, (x, yy), (x, min(yy + 5, y2)), 2)
            for yy in (y1, y2):                         # 發射器、接收器
                pygame.draw.rect(scr, HOUSING, (x - 7, yy - 7, 14, 14), border_radius=3)
                pygame.draw.circle(scr, col, (x, yy), 3)
            c = (x + (18 if bid == "X" else 0), y2 + 26)      # X 往右移，避開柵欄支柱
            pygame.draw.circle(scr, WHITE, c, 15)
            pygame.draw.circle(scr, col, c, 13)
            self.text(scr, bid, "sm", WHITE, c, "center")

    def draw_train(self, scr, r: pygame.Rect, train) -> None:
        nose = round(r.h * 0.9)                           # 車頭圓弧長度
        sh = pygame.Surface((r.w, r.h), pygame.SRCALPHA)
        pygame.draw.rect(sh, SHADOW, sh.get_rect(), border_top_right_radius=nose, border_bottom_right_radius=nose,
                         border_radius=6)
        scr.blit(sh, (r.x + 6, r.y + 8))
        rad = dict(border_radius=6, border_top_right_radius=nose, border_bottom_right_radius=nose)
        pygame.draw.rect(scr, TRAIN_BODY, r, **rad)
        # 側面色帶（俯視時看到車身兩側）
        pygame.draw.rect(scr, TRAIN_STRIPE, (r.x, r.y, r.w - nose // 2, 6), border_top_left_radius=6)
        pygame.draw.rect(scr, TRAIN_STRIPE, (r.x, r.bottom - 6, r.w - nose // 2, 6), border_bottom_left_radius=6)
        pygame.draw.rect(scr, TRAIN_ACCENT, (r.x, r.y + 6, r.w - nose // 2, 2))
        pygame.draw.rect(scr, TRAIN_ACCENT, (r.x, r.bottom - 8, r.w - nose // 2, 2))
        # 車頂
        roof = pygame.Rect(r.x + 10, r.y + 12, r.w - nose - 14, r.h - 24)
        pygame.draw.rect(scr, TRAIN_ROOF, roof, border_radius=6)
        for k in (0.18, 0.5, 0.82):                       # 冷氣機
            ax = roof.x + round(roof.w * k)
            pygame.draw.rect(scr, (188, 193, 201), (ax - 22, roof.y + 4, 44, roof.h - 8), border_radius=4)
            for g in range(-14, 16, 7):
                pygame.draw.line(scr, (165, 170, 179), (ax + g, roof.y + 7), (ax + g, roof.bottom - 7), 1)
        px0 = roof.x + round(roof.w * 0.34)               # 集電弓
        cy = r.centery
        pygame.draw.polygon(scr, (70, 76, 88), [(px0 - 16, cy), (px0, cy - 12), (px0 + 16, cy), (px0, cy + 12)], 2)
        pygame.draw.line(scr, (70, 76, 88), (px0, cy - 16), (px0, cy + 16), 3)
        # 車頭：擋風玻璃、黃色警示塗裝、頭燈
        glass = pygame.Rect(r.right - nose, r.y + 8, round(nose * 0.42), r.h - 16)
        pygame.draw.rect(scr, TRAIN_GLASS, glass, border_radius=8)
        pygame.draw.line(scr, (90, 110, 140), (glass.x + 4, glass.y + 6), (glass.x + 4, glass.bottom - 6), 2)
        tipx = r.right - round(nose * 0.36)
        pygame.draw.rect(scr, (250, 204, 21), (tipx, r.y + 10, round(nose * 0.22), r.h - 20), border_radius=6)
        for yy in (r.y + 12, r.bottom - 12):
            pygame.draw.circle(scr, (255, 250, 220), (r.right - 10, yy), 5)
        # 車尾：尾燈、連結器
        for yy in (r.y + 13, r.bottom - 13):
            pygame.draw.circle(scr, (220, 38, 38), (r.x + 6, yy), 4)
        pygame.draw.rect(scr, (70, 76, 88), (r.x - 8, r.centery - 5, 9, 10), border_radius=2)
        pygame.draw.rect(scr, TRAIN_EDGE, r, 2, **rad)
        if train is not None:
            if train.braking and train.v > 0:
                s, col = f"Braking  {train.v:.0f} mm/s", DANGER
            elif train.v == 0:
                s, col = "Stopped", DANGER
            else:
                s, col = f"Train  {train.v:.0f} mm/s", TEXT
            # 標籤放在車尾後方的軌道上（平交道附近標示很多，放上方會互相遮住）；車尾還沒進畫面時放車身上方
            tw = self.f["sm"].size(s)[0] + 18
            if r.x - 20 - tw > SCENE.x + 8:
                self.tag(scr, s, (r.x - 20 - tw // 2, r.centery), col, "sm")
            else:
                self.tag(scr, s, (max(r.centerx, SCENE.x + tw // 2 + 8), r.y - 24), col, "sm")

    def draw_car(self, scr, r: pygame.Rect, dragging: bool, app) -> None:
        hover = r.collidepoint(pygame.mouse.get_pos())
        sh = pygame.Surface((r.w, r.h), pygame.SRCALPHA)
        pygame.draw.rect(sh, SHADOW, sh.get_rect(), border_radius=12)
        scr.blit(sh, (r.x + 4, r.y + 6))
        for wx in (r.x + 8, r.right - 20):                # 輪胎
            for wy in (r.y - 3, r.bottom - 5):
                pygame.draw.rect(scr, (24, 24, 28), (wx, wy, 12, 8), border_radius=3)
        body = CAR_DRAG if dragging else CAR_BODY
        pygame.draw.rect(scr, body, r, border_radius=12)
        roof = pygame.Rect(r.x + round(r.w * 0.3), r.y + 5, round(r.w * 0.38), r.h - 10)
        pygame.draw.rect(scr, CAR_ROOF, roof, border_radius=6)
        # 擋風玻璃（右，車頭）與後窗（左）
        fw = round(r.w * 0.13)
        pygame.draw.polygon(scr, CAR_GLASS, [(roof.right, roof.y + 1), (roof.right + fw, roof.y + 5),
                                             (roof.right + fw, roof.bottom - 5), (roof.right, roof.bottom - 1)])
        pygame.draw.polygon(scr, CAR_GLASS, [(roof.x, roof.y + 1), (roof.x - fw + 3, roof.y + 6),
                                             (roof.x - fw + 3, roof.bottom - 6), (roof.x, roof.bottom - 1)])
        for yy in (r.y + 7, r.bottom - 7):                # 頭燈、尾燈
            pygame.draw.circle(scr, (255, 236, 150), (r.right - 5, yy), 3)
            pygame.draw.circle(scr, (120, 10, 10), (r.x + 4, yy), 3)
        pygame.draw.rect(scr, (120, 30, 26), r, 2, border_radius=12)
        if dragging or hover:
            pygame.draw.rect(scr, ACCENT, r.inflate(10, 10), 3, border_radius=14)
        cur = app.runner.current
        if dragging or hover or (cur and cur[0].key == "2m") or not app.runner.busy:
            self.tag(scr, "Car (drag to move)", (r.centerx, r.bottom + 26), TEXT)

    def draw_pico_outputs(self, scr, p) -> None:
        """柵欄、警示燈、號誌：只依 Pico 回傳值；未知時畫灰色。"""
        lit = p.lamp is not None and any(p.lamp)
        # 柵欄（黃黑相間）
        deg = p.gate if p.gate is not None else config.GATE_UP_DEG
        for pivot, tip in gate_arms(deg):
            a, b = px(*pivot), px(*tip)
            ang = math.atan2(b[1] - a[1], b[0] - a[0])
            back = (a[0] - 22 * math.cos(ang), a[1] - 22 * math.sin(ang))     # 配重
            pygame.draw.line(scr, (60, 62, 68), back, a, 12)
            pygame.draw.line(scr, GATE_BLACK, a, b, 12)
            if p.gate is None:
                pygame.draw.line(scr, UNKNOWN_GRAY, a, b, 8)
            else:
                n = 8
                for i in range(n):
                    p1 = (a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)
                    p2 = (a[0] + (b[0] - a[0]) * (i + 1) / n, a[1] + (b[1] - a[1]) * (i + 1) / n)
                    pygame.draw.line(scr, GATE_YELLOW if i % 2 == 0 else GATE_BLACK, p1, p2, 8)
                tipc = (round(b[0] - 8 * math.cos(ang)), round(b[1] - 8 * math.sin(ang)))
                if lit:
                    g = self.glow[LAMP_ON]
                    scr.blit(g, g.get_rect(center=tipc))
                pygame.draw.circle(scr, LAMP_ON if lit else LAMP_OFF, tipc, 4)
            pygame.draw.rect(scr, (52, 56, 64), (a[0] - 16, a[1] - 16, 32, 32), border_radius=6)
            pygame.draw.rect(scr, (98, 104, 114), (a[0] - 16, a[1] - 16, 32, 32), 2, border_radius=6)
            pygame.draw.circle(scr, (170, 176, 186), a, 6)
        s = px(config.CROSSING_X[1], config.GATE_Y_OFFSET)
        self.tag(scr, "Gate", (s[0] + 106, s[1]), TEXT)

        # 警示燈（黑底板 + 兩顆紅燈 + STOP 牌）
        (l1, ly), (l2, _) = px(*config.LAMP_POS[0]), px(*config.LAMP_POS[1])
        rr = 13
        board = pygame.Rect(l1 - rr - 12, ly - rr - 10, l2 - l1 + 2 * rr + 24, 2 * rr + 20)
        pygame.draw.rect(scr, (0, 0, 0), board.move(4, 5), border_radius=board.h // 2)
        pygame.draw.rect(scr, HOUSING, board, border_radius=board.h // 2)
        pygame.draw.rect(scr, (90, 94, 102), board, 2, border_radius=board.h // 2)
        for i, x in enumerate((l1, l2)):
            if p.lamp is None:
                col, on = UNKNOWN_GRAY, False
            else:
                on = bool(p.lamp[i])
                col = LAMP_ON if on else LAMP_OFF
            if on:
                g = self.glow[LAMP_ON]
                scr.blit(g, g.get_rect(center=(x, ly)))
            pygame.draw.circle(scr, (200, 200, 204), (x, ly), rr + 2)
            pygame.draw.circle(scr, col, (x, ly), rr)
            if on:
                pygame.draw.circle(scr, (255, 190, 180), (x - 4, ly - 4), 4)
        plate = pygame.Rect(0, 0, board.w, 30)
        plate.midbottom = (board.centerx, board.y - 6)
        pygame.draw.rect(scr, WHITE, plate, border_radius=5)
        pygame.draw.rect(scr, DANGER, plate, 2, border_radius=5)
        self.text(scr, "STOP", "xs", DANGER, plate.center, "center")
        self.tag(scr, "Warning lights", (board.x - 76, ly), TEXT)

        # 列車號誌（上紅下綠）
        gx, gy = px(*config.SIGNAL_POS)
        pygame.draw.line(scr, (70, 74, 82), (gx, gy + 34), (gx, gy + 58), 5)
        head = pygame.Rect(gx - 19, gy - 38, 38, 74)
        pygame.draw.rect(scr, (0, 0, 0), head.move(4, 5), border_radius=10)
        pygame.draw.rect(scr, HOUSING, head, border_radius=10)
        pygame.draw.rect(scr, (90, 94, 102), head, 2, border_radius=10)
        for col, y, on in ((SIG_R, gy - 17, p.sig == "R"), (SIG_G, gy + 17, p.sig == "G")):
            if p.sig in ("R", "G", "OFF"):
                if on:
                    g = self.glow[col]
                    scr.blit(g, g.get_rect(center=(gx, y)))
                pygame.draw.circle(scr, col if on else SIG_DIM, (gx, y), 11)
                if on:
                    pygame.draw.circle(scr, WHITE, (gx - 3, y - 3), 3)
            else:
                pygame.draw.circle(scr, UNKNOWN_GRAY, (gx, y), 11)
        self.tag(scr, "Train signal", (gx, gy + 80), TEXT)

    def draw_hint(self, scr, app) -> None:
        s, kind = hint(app)
        if not s:
            return
        f = self.f["md"]
        w, h = f.size(s)
        r = pygame.Rect(0, 0, w + 56, h + 18)
        r.midtop = (SCENE.centerx, SCENE.y + 16)
        col = KIND_COLOR[kind]
        box = pygame.Surface(r.size, pygame.SRCALPHA)
        pygame.draw.rect(box, (*col, 238), box.get_rect(), border_radius=r.h // 2)
        scr.blit(box, r)
        pygame.draw.circle(scr, WHITE, (r.x + 24, r.centery), 6)
        self.text(scr, s, "md", WHITE, (r.x + 40, r.centery), "midleft")

    # ---- 標題列 ----

    def draw_header(self, scr, app) -> None:
        hh = config.HEADER_H_PX
        scr.fill(HEADER, (0, 0, W, hh))
        self.text(scr, "Level Crossing Warning System", "xl", WHITE, (28, 10))
        self.text(scr, "Pico 2 W + FreeRTOS · Simulated train and sensors, decisions made on the Pico",
                  "xs", HEADER_SUB, (30, 54))
        lk = app.link
        if lk.connected:
            rtt = "" if lk.last_rtt_ms is None else f"   RTT {lk.last_rtt_ms:.1f} ms"
            s, col = f"Pico connected  {lk.port_name}{rtt}", OK
        else:
            s, col = f"Waiting for Pico… (attempt {lk.connect_attempts})", WARN
        w = self.f["sm"].size(s)[0] + 52
        r = pygame.Rect(W - 28 - w, 20, w, 44)
        pygame.draw.rect(scr, (32, 46, 70), r, border_radius=22)
        pygame.draw.circle(scr, col, (r.x + 22, r.centery), 8)
        self.text(scr, s, "sm", WHITE, (r.x + 38, r.centery), "midleft")
        cur = app.runner.current
        if app.runner.busy and cur:
            sc, i, n = cur
            t = f"Running: scenario {app.scenario_badge(sc.key)}  {app.scenario_title(sc.key)}"
            if n > 1:
                t += f"   round {i}/{n}"
            w2 = self.f["sm"].size(t)[0] + 40
            r2 = pygame.Rect(r.x - 14 - w2, 20, w2, 44)
            pygame.draw.rect(scr, ACCENT, r2, border_radius=22)
            self.text(scr, t, "sm", WHITE, r2.center, "center")

    # ---- 左側操作欄 ----

    def draw_sidebar(self, scr, app) -> None:
        sw, top = config.SIDEBAR_W_PX, config.HEADER_H_PX
        scr.fill(CARD, (0, top, sw, H - top))
        scr.fill(BORDER, (sw - 1, top, 1, H - top))
        self.text(scr, "Demo scenarios", "md", TEXT, (SIDE_X + 2, top + 22))
        mouse = pygame.mouse.get_pos()
        for b in app.buttons:
            if b.rect is None:
                continue
            hov = b.rect.collidepoint(mouse) and b.clickable
            getattr(self, f"_btn_{b.group}")(scr, b, b.active(), hov)
        y = max(b.rect.bottom for b in app.buttons if b.rect) + 30
        scr.fill(BORDER, (SIDE_X, y - 14, SIDE_W, 1))
        # 圖例
        self.text(scr, "Legend", "sm", TEXT2, (SIDE_X + 2, y))
        y += 34
        for col, head, body in ((TRAIN_STRIPE, "Simulated on this computer", "Train, car, sensor readings"),
                                (DANGER, "Controlled by the Pico", "Gates, warning lights, signal\n(in sync with the breadboard)")):
            pygame.draw.circle(scr, col, (SIDE_X + 9, y + 12), 7)
            self.text(scr, head, "sm", TEXT, (SIDE_X + 24, y))
            y += 28
            for line in self.wrap(body, "xs", SIDE_W - 24):
                self.text(scr, line, "xs", TEXT2, (SIDE_X + 24, y))
                y += 24
            y += 10
        # 快捷鍵
        y += 6
        scr.fill(BORDER, (SIDE_X, y - 14, SIDE_W, 1))
        self.text(scr, "Shortcuts", "sm", TEXT2, (SIDE_X + 2, y))
        y += 36
        keys = (("T", "Send train", 0, 0), ("C", "Car on/off", 0, 1), ("D", "Debug info", 0, 2),
                ("R", "Reset", 1, 0), ("F", "Fullscreen", 1, 1))
        for k, s, col, row in keys:
            cap = pygame.Rect(SIDE_X + 2 + col * 160, y + row * 38, 32, 30)
            pygame.draw.rect(scr, (241, 245, 249), cap, border_radius=6)
            pygame.draw.rect(scr, BORDER, cap, 1, border_radius=6)
            pygame.draw.line(scr, BORDER, (cap.x + 3, cap.bottom), (cap.right - 4, cap.bottom), 2)
            self.text(scr, k, "sm", TEXT, cap.center, "center")
            self.text(scr, s, "sm", TEXT, (cap.right + 12, cap.centery), "midleft")

    def _btn_scenario(self, scr, b, on, hov) -> None:
        r = b.rect
        pygame.draw.rect(scr, ACCENT_SOFT if on else (HOVER if hov else CARD), r, border_radius=14)
        pygame.draw.rect(scr, ACCENT if on else (BORDER if not hov else (180, 196, 220)), r, 2 if on else 1,
                         border_radius=14)
        c = (r.x + 36, r.centery)
        pygame.draw.circle(scr, ACCENT if on else (226, 232, 240), c, 22)
        self.text(scr, b.badge, "lg", WHITE if on else TEXT, c, "center")
        self.text(scr, b.text(), "md", TEXT, (r.x + 72, r.y + 9))
        self.text(scr, self.fit(b.sub, "xs", r.w - 84), "xs", TEXT2, (r.x + 72, r.y + 42))

    def _btn_action(self, scr, b, on, hov) -> None:
        r = b.rect
        pygame.draw.rect(scr, (254, 242, 242) if hov else CARD, r, border_radius=14)
        pygame.draw.rect(scr, (252, 165, 165) if hov else BORDER, r, 1, border_radius=14)
        c = (r.x + 36, r.centery)
        pygame.draw.circle(scr, (254, 226, 226), c, 22)
        pygame.draw.arc(scr, DANGER, pygame.Rect(c[0] - 11, c[1] - 11, 22, 22), 0.6, 5.6, 3)
        pygame.draw.polygon(scr, DANGER, [(c[0] + 9, c[1] - 12), (c[0] + 13, c[1] - 2), (c[0] + 3, c[1] - 4)])
        self.text(scr, b.text(), "md", TEXT, (r.x + 72, r.y + 5))
        self.text(scr, self.fit(b.sub, "xs", r.w - 84), "xs", TEXT2, (r.x + 72, r.y + 35))

    # ---- 下方資訊卡 ----

    def card(self, scr, r: pygame.Rect, title: str) -> None:
        sh = pygame.Surface(r.size, pygame.SRCALPHA)
        pygame.draw.rect(sh, (15, 23, 42, 18), sh.get_rect(), border_radius=16)
        scr.blit(sh, (r.x, r.y + 3))
        pygame.draw.rect(scr, CARD, r, border_radius=16)
        pygame.draw.rect(scr, BORDER, r, 1, border_radius=16)
        self.text(scr, title, "sm", TEXT2, (r.x + 22, r.y + 14))

    def draw_cards(self, scr, app) -> None:
        y = config.SCENE_BOTTOM_PX + 12
        h = H - y - 14
        x0 = config.SIDEBAR_W_PX + 14
        gap = 14
        w1, w2 = 590, 470
        self.draw_state_card(scr, pygame.Rect(x0, y, w1, h), app)
        self.draw_io_card(scr, pygame.Rect(x0 + w1 + gap, y, w2, h), app)
        x3 = x0 + w1 + w2 + 2 * gap
        self.draw_timeline_card(scr, pygame.Rect(x3, y, W - 14 - x3, h), app)

    def draw_state_card(self, scr, r, app) -> None:
        self.card(scr, r, "Pico state machine")
        st = app.pico.state
        name, col, desc = STATE_INFO.get(st, (st, UNKNOWN_GRAY, ""))
        b = pygame.Rect(r.x + 22, r.y + 48, 176, 96)
        pygame.draw.rect(scr, col, b, border_radius=14)
        self.text(scr, name, "lg", WHITE, (b.centerx, b.centery - 12), "center")
        self.text(scr, st, "xs", (255, 255, 255), (b.centerx, b.centery + 26), "center")
        y = b.y + 6
        for line in self.wrap(desc, "sm", r.right - 22 - (b.right + 18))[:3]:
            self.text(scr, line, "sm", TEXT, (b.right + 18, y))
            y += 30
        self.draw_flow(scr, pygame.Rect(r.x + 22, b.bottom + 22, r.w - 44, r.bottom - 14 - (b.bottom + 22)), st)

    def draw_flow(self, scr, r, st) -> None:
        """狀態流程圖：一般流程一列，緊急與故障安全在下一列。"""
        main_ = ["IDLE", "WARNING", "MONITOR", "CROSSING"]
        gap = 22
        w, h = (r.w - 3 * gap) // 4, 30
        y1 = r.y + 6
        y2 = r.bottom - h
        pos = {s: pygame.Rect(r.x + i * (w + gap), y1, w, h) for i, s in enumerate(main_)}
        pos["EMERGENCY"] = pygame.Rect(pos["MONITOR"].x, y2, w, h)
        pos["FAILSAFE"] = pygame.Rect(r.x, y2, 2 * w + gap, h)
        for a, b in zip(main_, main_[1:]):
            ra, rb = pos[a], pos[b]
            _arrow(scr, (ra.right + 3, ra.centery), (rb.x - 3, rb.centery), TEXT3)
        m, e = pos["MONITOR"], pos["EMERGENCY"]
        _arrow(scr, (m.centerx - 10, m.bottom + 2), (e.centerx - 10, e.y - 2), TEXT3)
        _arrow(scr, (e.centerx + 10, e.y - 2), (m.centerx + 10, m.bottom + 2), TEXT3)
        c = pos["CROSSING"]                                  # 列車離開 → 閒置
        _arrow(scr, (c.centerx, c.bottom + 2), (c.centerx, y2 - 2), TEXT3)
        self.text(scr, "Back to idle", "xs", TEXT3, (c.centerx, y2 + h // 2), "center")
        for s, rr in pos.items():
            name, col, _ = STATE_INFO[s]
            if s == "FAILSAFE":
                name += " (from any state)"
            cur = s == st
            pygame.draw.rect(scr, col if cur else (241, 245, 249), rr, border_radius=15)
            if not cur:
                pygame.draw.rect(scr, BORDER, rr, 1, border_radius=15)
            self.text(scr, name, "xs", WHITE if cur else TEXT2, rr.center, "center")

    def draw_io_card(self, scr, r, app) -> None:
        self.card(scr, r, "Sensor inputs → Pico outputs")
        x = r.x + 22
        iw = r.w - 44
        w = (iw - 2 * 10) // 3
        for i, bid in enumerate(("A", "E", "X")):
            blocked = app.faults.reported.get(bid, app.irs.state[bid])
            col = BEAM_BLOCKED if blocked else BEAM_CLEAR
            rr = pygame.Rect(x + i * (w + 10), r.y + 48, w, 36)
            pygame.draw.rect(scr, col, rr, border_radius=10)
            self.text(scr, f"{bid} {BEAM_INFO[bid]} {'blocked' if blocked else 'clear'}", "xs", WHITE, rr.center, "center")
        # ToF
        tof = app.tof
        y = r.y + 98
        self.text(scr, "ToF distance", "sm", TEXT, (x, y))
        if tof.sent is None:
            s, col = "Not sending", DANGER
        elif tof.sent >= config.TOF_MAX:
            s, col = "No target", TEXT2
        else:
            s, col = f"{tof.sent} mm", DANGER if tof.sent < config.FW_OBSTACLE_THRESHOLD_MM else TEXT
        self.text(scr, s, "sm", col, (r.right - 22, y), "topright")
        bar = pygame.Rect(x, y + 32, iw, 10)
        pygame.draw.rect(scr, (226, 232, 240), bar, border_radius=5)
        full = 1000
        if tof.sent is not None and tof.sent < config.TOF_MAX:
            v = min(tof.sent, full) / full
            pygame.draw.rect(scr, col if col != TEXT else ACCENT, (bar.x, bar.y, max(6, round(bar.w * v)), bar.h),
                             border_radius=5)
        tx = bar.x + round(bar.w * config.FW_OBSTACLE_THRESHOLD_MM / full)
        pygame.draw.line(scr, DANGER, (tx, bar.y - 4), (tx, bar.bottom + 4), 3)
        self.text(scr, f"3 readings in a row below {config.FW_OBSTACLE_THRESHOLD_MM} mm → car trapped", "xs", TEXT3,
                  (x, bar.bottom + 8))
        # 輸出
        y = bar.bottom + 44
        scr.fill(BORDER, (r.x + 16, y - 10, r.w - 32, 1))
        p = app.pico
        if p.gate is None:
            gs, gc = "Unknown", TEXT3
        elif p.gate == config.GATE_DOWN_DEG:
            gs, gc = f"Closed ({p.gate}°)", DANGER
        elif p.gate == config.GATE_UP_DEG:
            gs, gc = f"Open ({p.gate}°)", OK
        else:
            gs, gc = f"Moving ({p.gate}°)", WARN
        if p.lamp is None:
            ls, lc = "Unknown", TEXT3
        elif any(p.lamp):
            ls, lc = "Flashing", DANGER
        else:
            ls, lc = "Off", TEXT2
        ss, sc = {"R": ("Red (train must stop)", DANGER), "G": ("Green", OK), "OFF": ("Off", TEXT2)}.get(p.sig, ("Unknown", TEXT3))
        rows = (("Gates", gs, gc), ("Warning lights", ls, lc), ("Train signal", ss, sc))
        step = (r.bottom - 12 - y) // 3
        for i, (k, v, c) in enumerate(rows):
            yy = y + i * step
            self.text(scr, k, "sm", TEXT, (x, yy))
            pygame.draw.circle(scr, c, (r.right - 22 - self.f["sm"].size(v)[0] - 16, yy + 12), 6)
            self.text(scr, v, "sm", c, (r.right - 22, yy), "topright")

    def draw_timeline_card(self, scr, r, app) -> None:
        self.card(scr, r, "Event timeline (newest first)")
        y = r.y + 50
        step = 30
        n = (r.bottom - 10 - y) // step
        items = list(app.timeline)[:n]
        if len(items) > 1:
            pygame.draw.line(scr, BORDER, (r.x + 28, y + 12), (r.x + 28, y + 12 + (len(items) - 1) * step), 2)
        for i, (t, s, kind) in enumerate(items):
            col = KIND_COLOR.get(kind, TEXT2)
            yy = y + i * step
            pygame.draw.circle(scr, WHITE, (r.x + 28, yy + 12), 8)
            pygame.draw.circle(scr, col, (r.x + 28, yy + 12), 6)
            self.text(scr, f"{t:5.1f} s", "xs", TEXT3, (r.x + 46, yy + 2))
            self.text(scr, self.fit(s, "sm", r.w - 140), "sm", TEXT if i else col, (r.x + 118, yy))
        if not items:
            self.text(scr, "No events yet: click a scenario on the left", "sm", TEXT3, (r.x + 22, y))

    # ---- 除錯資訊（D 鍵）----

    def draw_debug(self, scr, app) -> None:
        p, tr, lk = app.pico, app.world.train, app.link
        rtt = "—" if lk.last_rtt_ms is None else f"{lk.last_rtt_ms:.2f} ms"
        off = "—" if lk.last_offset_us is None else f"{lk.last_offset_us / 1000:+.1f} ms"
        tof_true = "—" if app.tof.true is None else round(app.tof.true)
        tof_sent = "not sending" if app.tof.sent is None else app.tof.sent
        lines = [
            f"Link: {'OK' if lk.connected else 'offline'}  port: {lk.port_name}  RTT: {rtt}  clock offset: {off}  "
            f"{'' if lk.connected else (lk.last_error or '')}",
            f"STATE: {p.state}   GATE: {p.gate}   LAMP: {p.lamp}   SIG: {p.sig}",
            f"TX: {lk.tx_count}   RX: {lk.rx_count}   DROP: {lk.drop_count}",
            f"ToF true: {tof_true}   sent: {tof_sent}",
            f"Faults: {', '.join(app.faults.active()) or 'none'}",
            f"Scenario: {app.runner.status()}",
            "Train: " + ("none" if tr is None else
                       f"x_head={tr.x_head:.0f} mm  v={tr.v:.0f} mm/s{'  braking' if tr.braking else ''}"),
            f"Last DROP lines (up to {config.DROP_SHOW_N}):",
        ] + [f"  {s[:110]}" for s in list(lk.drops)]
        h = 20 + len(lines) * config.LINE_H_PX
        box = pygame.Surface((SCENE.w - 32, h), pygame.SRCALPHA)
        box.fill((15, 23, 42, 228))
        scr.blit(box, (SCENE.x + 16, SCENE.y + 76))
        y = SCENE.y + 86
        for s in lines:
            self.text(scr, s, "xs", (226, 232, 240), (SCENE.x + 32, y))
            y += config.LINE_H_PX

    # ---- 滑鼠游標 ----

    def _update_cursor(self, app) -> None:
        mouse = pygame.mouse.get_pos()
        hand = any(b.rect and b.clickable and b.rect.collidepoint(mouse) for b in app.buttons)
        car_r = app.world.snapshot[1]
        if car_r and px_rect(car_r).collidepoint(mouse):
            hand = True
        want = pygame.SYSTEM_CURSOR_HAND if hand else pygame.SYSTEM_CURSOR_ARROW
        if want != self._cursor:
            self._cursor = want
            try:
                pygame.mouse.set_cursor(want)
            except pygame.error:          # 無視窗環境（測試、截圖）
                pass


def hint(app) -> tuple[str, str]:
    """場景上方的操作提示。"""
    st = app.pico.state
    if not app.link.connected:
        return "Waiting for the Pico: check that the USB cable is connected", "warn"
    if st == "FAILSAFE":
        return "Fail-safe: reboot the Pico to clear it (picotool reboot -f)", "danger"
    cur = app.runner.current
    key = cur[0].key if (cur and app.runner.busy) else None
    if key == "3":
        if st == "EMERGENCY":
            return "Emergency: press the button again and hold it for 2 s to release", "danger"
        return "When the train approaches, press the emergency button on the breadboard", "info"
    if key == "2m":
        if st == "EMERGENCY":
            return "Trapped car detected: drag the car off the crossing to turn the signal green", "danger"
        return "Drag the car to the middle of the crossing", "info"
    if st == "EMERGENCY":
        return "Danger detected: signal is red, the train must stop before the line", "danger"
    if key == "4":
        return "ToF sensor stops reporting: the Pico enters fail-safe after 0.5 s", "warn"
    if key == "5":
        return "Beam A fault: the beam always reads clear", "warn"
    if key == "2":
        return "The car drives onto the crossing after the gates close", "info"
    if key == "1":
        return "The train runs on its own: watch the lights, gates and signal", "info"
    if app.runner.busy:
        return "Waiting for the Pico to return to idle…", "muted"
    return "Click a scenario on the left to start, or press T to send a train", "muted"


def _glow(color, radius: int) -> pygame.Surface:
    g = pygame.Surface((radius * 2, radius * 2), pygame.SRCALPHA)
    for r in range(radius, 0, -1):
        a = round(120 * (1 - r / radius) ** 1.6)
        pygame.draw.circle(g, (*color, a), (radius, radius), r)
    return g


def _arrow(scr, a, b, color) -> None:
    pygame.draw.line(scr, color, a, b, 2)
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    for d in (0.5, -0.5):
        pygame.draw.line(scr, color, b, (b[0] - 8 * math.cos(ang + d), b[1] - 8 * math.sin(ang + d)), 2)

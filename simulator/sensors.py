"""虛擬感測器：IrSensors（主執行緒）、ToF（TX 執行緒）、FaultInjector。

資料流：世界快照 → 感測器計算 → FaultInjector → Link。
"""
import math
import random
import threading

import config


# ---------------------------------------------------------------- IR

class IrSensors:
    def __init__(self, beams: dict[str, float] = config.BEAMS):
        self.beams = dict(beams)
        self.state = {b: 0 for b in self.beams}     # 實際遮斷狀態（真值）

    def check(self, train) -> list[tuple[str, int]]:
        """回傳有變化的 [(id, 0/1)]；train 為 None 視為全部未遮斷。"""
        changes = []
        for bid, bx in self.beams.items():
            v = int(train is not None and train.x_head - train.length <= bx <= train.x_head)
            if v != self.state[bid]:
                self.state[bid] = v
                changes.append((bid, v))
        return changes


# ---------------------------------------------------------------- ToF

def tof_rays(fov_deg: float = config.TOF_FOV_DEG,
             n: int = config.TOF_RAYS) -> list[tuple[float, float]]:
    """錐形視野：n 條射線的單位方向 (dx, dy)，以 +y 為中心均分 ±fov/2。n 為奇數時含正中央。"""
    if n <= 1:
        return [(0.0, 1.0)]
    half = math.radians(fov_deg) / 2
    angs = [-half + 2 * half * i / (n - 1) for i in range(n)]
    return [(math.sin(a), math.cos(a)) for a in angs]


def _ray_hit(rect, xs: float, ys: float, dx: float, dy: float) -> float | None:
    """射線 (xs,ys)+t(dx,dy) 與矩形的第一個交點距離 t（沿射線，mm）；t 須 > 0。"""
    x1, y1, x2, y2 = rect
    t_lo, t_hi = -math.inf, math.inf
    for o, d, lo, hi in ((xs, dx, x1, x2), (ys, dy, y1, y2)):
        if abs(d) < 1e-12:
            if not lo <= o <= hi:
                return None
            continue
        a, b = (lo - o) / d, (hi - o) / d
        if a > b:
            a, b = b, a
        t_lo, t_hi = max(t_lo, a), min(t_hi, b)
    if t_lo > t_hi or t_lo <= 0:
        return None
    return t_lo


def tof_ray_hits(rects, pos: tuple[float, float] = config.TOF_POS) -> list[tuple[float, float, float | None]]:
    """每條射線 (dx, dy, 最近距離或 None)。畫面用來畫錐形。"""
    xs, ys = pos
    out = []
    for dx, dy in tof_rays():
        ds = [d for r in rects if r is not None and (d := _ray_hit(r, xs, ys, dx, dy)) is not None]
        out.append((dx, dy, min(ds) if ds else None))
    return out


def tof_true(rects, pos: tuple[float, float] = config.TOF_POS) -> float:
    """無雜訊的距離（mm）：錐形視野內最近的目標；無目標回傳 TOF_MAX。列車與玩具車都要算。"""
    hits = [d for _, _, d in tof_ray_hits(rects, pos) if d is not None]
    return min(min(hits), config.TOF_MAX) if hits else config.TOF_MAX


def tof_measure(true_mm: float, rng: random.Random | None = None) -> int:
    """加高斯雜訊、四捨五入、下限 0；TOF_MAX 不加雜訊。"""
    if true_mm >= config.TOF_MAX:
        return config.TOF_MAX
    g = (rng or random).gauss(0, config.TOF_NOISE_SIGMA)
    return max(0, round(true_mm + g))


def tof_distance(rects, rng: random.Random | None = None) -> int:
    return tof_measure(tof_true(rects), rng)


class TofSource:
    """給 Link 的 tof_source：讀快照 → 量測 → 故障注入。在 TX 執行緒呼叫。"""

    def __init__(self, snapshot_fn, faults: "FaultInjector", rng: random.Random | None = None):
        self._snapshot_fn = snapshot_fn
        self._faults = faults
        self._rng = rng or random.Random()
        self.true: float | None = None      # 畫面顯示用
        self.sent: int | None = None        # None = 這次沒送

    def __call__(self) -> int | None:
        t = tof_true(self._snapshot_fn())
        out = self._faults.filter_tof(tof_measure(t, self._rng))
        self.true, self.sent = t, out
        return out


# ---------------------------------------------------------------- FaultInjector

class FaultInjector:
    """位於感測器計算與 link 之間。主執行緒設定故障，TX 執行緒呼叫 filter_tof。"""

    def __init__(self, beams=config.BEAMS):
        self._lock = threading.Lock()
        self.tof_silent = False
        self.tof_stuck: int | None = None          # 卡住的值；None = 未啟用
        self.ir_stuck: dict[str, int] = {}
        self._last_tof: int | None = None          # 最後一次實際送出的 ToF
        self.reported = {b: 0 for b in beams}      # Pico 目前認知的 IR 狀態

    # ---- ToF ----

    def set_tof_silent(self, on: bool) -> None:
        with self._lock:
            self.tof_silent = on

    def set_tof_stuck(self, on: bool) -> None:
        with self._lock:
            if not on:
                self.tof_stuck = None
            elif self.tof_stuck is None:
                self.tof_stuck = self._last_tof if self._last_tof is not None else config.TOF_MAX

    def filter_tof(self, mm: int) -> int | None:
        with self._lock:
            if self.tof_silent:
                return None
            out = self.tof_stuck if self.tof_stuck is not None else mm
            self._last_tof = out
            return out

    # ---- IR ----

    def filter_ir(self, changes: list[tuple[str, int]]) -> list[tuple[str, int]]:
        out = [(b, v) for b, v in changes if b not in self.ir_stuck]
        for b, v in out:
            self.reported[b] = v
        return out

    def set_ir_stuck(self, beam: str, value: int) -> list[tuple[str, int]]:
        """啟用光束故障；回傳需立即送出的變化（讓 Pico 端與故障值一致）。"""
        self.ir_stuck[beam] = value
        return self._sync(beam, value)

    def clear_ir_stuck(self, beam: str, actual: int) -> list[tuple[str, int]]:
        """解除光束故障；回傳需立即送出的變化（回到真值）。"""
        if self.ir_stuck.pop(beam, None) is None:
            return []
        return self._sync(beam, actual)

    def _sync(self, beam: str, v: int) -> list[tuple[str, int]]:
        if self.reported[beam] == v:
            return []
        self.reported[beam] = v
        return [(beam, v)]

    def clear_all(self, actual: dict[str, int]) -> list[tuple[str, int]]:
        self.set_tof_silent(False)
        self.set_tof_stuck(False)
        out = []
        for b in list(self.ir_stuck):
            out += self.clear_ir_stuck(b, actual[b])
        return out

    def active(self) -> list[str]:
        names = []
        if self.tof_silent:
            names.append("tof_silent")
        if self.tof_stuck is not None:
            names.append(f"tof_stuck({self.tof_stuck})")
        names += [f"ir_stuck({b},{v})" for b, v in self.ir_stuck.items()]
        return names

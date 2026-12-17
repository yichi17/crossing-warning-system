"""世界模型：列車、玩具車、物理更新、快照。單位 mm。不得包含任何故障邏輯。

俯視圖：軌道沿 x 軸、列車單向往 +x；道路沿 y 軸。
"""
from dataclasses import dataclass

import config

Rect = tuple[float, float, float, float]   # (x1, y1, x2, y2)


@dataclass
class Train:
    x_head: float = config.TRAIN_SPAWN_X
    v: float = config.V_CRUISE
    length: float = config.TRAIN_LENGTH

    @property
    def x_tail(self) -> float:
        return self.x_head - self.length

    def rect(self) -> Rect:
        return (self.x_tail, -config.TRAIN_HALF_W, self.x_head, config.TRAIN_HALF_W)

    braking: bool = False       # 已決定在停車線前停下（R 期間維持，避免 Euler 誤差中途放棄）

    def accel(self, sig: str | None) -> float:
        """依號誌決定加速度。R：停得下就以 v²/(2d) 減速停在停車線；停不下照常行駛。"""
        if sig != "R":
            self.braking = False
            return config.A_ACCEL
        d = config.STOP_LINE_X - self.x_head
        if self.braking or (d > 0 and self.v ** 2 / (2 * d) <= config.A_BRAKE_MAX):
            self.braking = True
            return -self.v ** 2 / (2 * d) if d > 0 else 0.0
        return config.A_ACCEL

    def update(self, dt: float, sig: str | None = None) -> None:
        a = self.accel(sig)
        self.x_head += self.v * dt          # Euler：先用舊 v 更新位置
        self.v = min(max(self.v + a * dt, 0.0), config.V_CRUISE)
        if self.braking and self.x_head >= config.STOP_LINE_X:   # 離散誤差：停在線上，不越線
            self.x_head, self.v = config.STOP_LINE_X, 0.0


def car_rect(center: tuple[float, float]) -> Rect:
    cx, cy = center
    w, h = config.CAR_SIZE
    return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)


CROSSING_CENTER = ((config.CROSSING_X[0] + config.CROSSING_X[1]) / 2,
                   (config.CROSSING_Y[0] + config.CROSSING_Y[1]) / 2)


class World:
    def __init__(self):
        self.train: Train | None = None
        self.car: tuple[float, float] | None = None     # 玩具車中心
        # 不可變快照，TX 執行緒只讀這個：(train_rect 或 None, car_rect 或 None)
        self.snapshot: tuple[Rect | None, Rect | None] = (None, None)

    def spawn_train(self) -> None:
        self.train = Train()
        self._publish()

    def remove_train(self) -> None:
        self.train = None
        self._publish()

    def set_car(self, center: tuple[float, float] | None) -> None:
        self.car = center
        self._publish()

    def update(self, dt: float, sig: str | None = None) -> None:
        dt = min(max(dt, 0.0), config.DT_MAX)     # 卡頓後不瞬移，避免漏判光束
        if self.train is not None:
            self.train.update(dt, sig)
            if self.train.x_tail > config.TRAIN_DESPAWN_X:
                self.train = None
        self._publish()

    def _publish(self) -> None:
        self.snapshot = (self.train.rect() if self.train else None,
                         car_rect(self.car) if self.car else None)

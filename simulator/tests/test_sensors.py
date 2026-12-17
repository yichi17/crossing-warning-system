import math
import random

import pytest

import config
from sensors import FaultInjector, IrSensors, TofSource, tof_distance, tof_measure, tof_rays, tof_true
from world import CROSSING_CENTER, Train, World, car_rect

XS, YS = config.TOF_POS


def _run_world(dt: float, steps_max: int = 100000):
    """讓一列車以固定 dt 從 spawn 跑到消失，回傳所有 IR 變化。"""
    w, irs, events = World(), IrSensors(), []
    w.spawn_train()
    for _ in range(steps_max):
        w.update(dt)
        events += irs.check(w.train)
        if w.train is None:
            break
    assert w.train is None
    return events


# ---------------------------------------------------------------- IR

def test_ir_edges_once_per_beam_in_order():
    ev = _run_world(1 / 60)
    # 依位置排序：每道光束先 1 後 0，各一次
    for b in config.BEAMS:
        assert [v for bid, v in ev if bid == b] == [1, 0]
    assert ev[0] == ("A", 1)
    assert ev[-1] == ("X", 0)


def test_ir_no_change_no_output():
    irs = IrSensors()
    t = Train(x_head=config.BEAMS["A"] + 10)
    assert irs.check(t) == [("A", 1)]
    assert irs.check(t) == []
    assert irs.check(None) == [("A", 0)]


def test_ir_boundaries_inclusive():
    bx = config.BEAMS["A"]
    assert IrSensors().check(Train(x_head=bx)) == [("A", 1)]
    assert IrSensors().check(Train(x_head=bx + config.TRAIN_LENGTH)) == [("A", 1)]


def test_dt_cap_no_missed_beam():
    # 卡頓 10 s 也只移動 V_CRUISE * DT_MAX
    w = World()
    w.spawn_train()
    x0 = w.train.x_head
    w.update(10.0)
    assert w.train.x_head - x0 == config.V_CRUISE * config.DT_MAX
    # 每幀都是最大 dt，仍不漏判任一光束
    ev = _run_world(10.0)
    for b in config.BEAMS:
        assert [v for bid, v in ev if bid == b] == [1, 0]


def test_dt_cap_less_than_train_length():
    assert config.V_CRUISE * config.DT_MAX < config.TRAIN_LENGTH


def test_train_despawns_after_tail_passes():
    w = World()
    w.spawn_train()
    w.train.x_head = config.TRAIN_DESPAWN_X + config.TRAIN_LENGTH - 1
    w.update(config.DT_MAX)
    assert w.train is None and w.snapshot == (None, None)


def test_train_accelerates_to_cruise():
    t = Train(v=0)
    for _ in range(100):
        t.update(0.05)
    assert t.v == config.V_CRUISE


# ---------------------------------------------------------------- ToF 幾何

def test_tof_no_target():
    assert tof_true([]) == config.TOF_MAX
    assert tof_true([None, None]) == config.TOF_MAX


def test_tof_train():
    r = Train(x_head=XS + 100).rect()
    assert tof_true([r]) == -config.TRAIN_HALF_W - YS


def _cone_half_w(d):
    return d * math.tan(math.radians(config.TOF_FOV_DEG / 2))


def test_tof_train_not_over_sensor():
    # 斜射線可從側面打到列車，所以看的是遠側面（距 210 mm）的錐形半寬，約 47 mm
    m = _cone_half_w(config.TRAIN_HALF_W - YS) + 5
    assert tof_true([Train(x_head=XS - m).rect()]) == config.TOF_MAX
    assert tof_true([Train(x_head=XS + config.TRAIN_LENGTH + m).rect()]) == config.TOF_MAX


def test_tof_cone_sees_train_slightly_before_sensor():
    assert tof_true([Train(x_head=XS - 10).rect()]) < config.TOF_OBSTACLE_HINT
    assert tof_true([Train(x_head=XS + config.TRAIN_LENGTH + 10).rect()]) < config.TOF_OBSTACLE_HINT


def test_tof_rays_shape():
    rays = tof_rays()
    assert len(rays) == config.TOF_RAYS
    assert rays[config.TOF_RAYS // 2] == pytest.approx((0.0, 1.0))
    half = math.radians(config.TOF_FOV_DEG / 2)
    assert rays[0] == pytest.approx((-math.sin(half), math.cos(half)))
    assert rays[-1] == pytest.approx((math.sin(half), math.cos(half)))
    assert tof_rays(n=1) == [(0.0, 1.0)]


@pytest.mark.parametrize("sign", [-1, 1])
def test_tof_cone_sees_offset_car(sign):
    # 偏 70 mm：車的近側邊緣離中線 10 mm，單射線測不到，錐形（半寬約 24 mm）測得到
    cx, cy = CROSSING_CENTER
    r = car_rect((cx + sign * 70, cy))
    assert not r[0] <= XS <= r[2]
    d = tof_true([r])
    assert r[1] - YS <= d < (r[1] - YS) * 1.03
    assert d < config.TOF_OBSTACLE_HINT


@pytest.mark.parametrize("sign", [-1, 1])
def test_tof_cone_edge_of_offset_car(sign):
    # 車遠側面距 190 mm，錐形半寬約 42 mm；偏 100 mm 時近側邊緣離中線 40 mm，仍從側面打到
    cx, cy = CROSSING_CENTER
    d = tof_true([car_rect((cx + sign * 100, cy))])
    assert 150 < d < config.TOF_OBSTACLE_HINT
    # 偏 110 mm：邊緣離中線 50 mm，超出錐形
    assert tof_true([car_rect((cx + sign * 110, cy))]) == config.TOF_MAX


def test_tof_car():
    r = car_rect(CROSSING_CENTER)
    assert tof_true([r]) == r[1] - YS
    assert tof_true([r]) < config.TOF_OBSTACLE_HINT


def test_tof_takes_nearest_of_train_and_car():
    train = Train(x_head=XS + 100).rect()
    car = car_rect(CROSSING_CENTER)
    assert tof_true([train, car]) == min(tof_true([train]), tof_true([car]))


def test_tof_ignores_rect_behind_sensor():
    assert tof_true([(XS - 10, YS - 100, XS + 10, YS - 50)]) == config.TOF_MAX
    assert tof_true([(XS - 10, YS, XS + 10, YS + 50)]) == config.TOF_MAX   # y1 == ys 不算


def test_tof_noise():
    rng = random.Random(1)
    assert tof_measure(config.TOF_MAX, rng) == config.TOF_MAX
    vals = [tof_measure(100, rng) for _ in range(2000)]
    assert all(isinstance(v, int) for v in vals)
    mean = sum(vals) / len(vals)
    assert abs(mean - 100) < 1 and max(vals) - min(vals) > 10
    assert min(tof_measure(0.5, rng) for _ in range(200)) == 0     # 下限 0


def test_tof_distance_with_world_snapshot():
    w = World()
    w.set_car(CROSSING_CENTER)
    assert tof_distance(w.snapshot, random.Random(0)) < config.TOF_OBSTACLE_HINT


# ---------------------------------------------------------------- FaultInjector

def test_tof_silent_and_stuck():
    f = FaultInjector()
    assert f.filter_tof(123) == 123
    f.set_tof_silent(True)
    assert f.filter_tof(50) is None
    f.set_tof_silent(False)
    f.filter_tof(77)
    f.set_tof_stuck(True)
    assert f.filter_tof(500) == 77 and f.filter_tof(8190) == 77
    f.set_tof_stuck(False)
    assert f.filter_tof(500) == 500


def test_tof_source_records_true_and_sent():
    f = FaultInjector()
    w = World()
    src = TofSource(lambda: w.snapshot, f, random.Random(0))
    assert src() == config.TOF_MAX and src.true == config.TOF_MAX
    f.set_tof_silent(True)
    assert src() is None and src.sent is None and src.true == config.TOF_MAX


def test_ir_stuck_blocks_changes_and_resyncs():
    f = FaultInjector()
    assert f.set_ir_stuck("A", 0) == []                    # Pico 本來就認為是 0
    assert f.filter_ir([("A", 1), ("E", 1)]) == [("E", 1)]
    assert f.filter_ir([("A", 0)]) == []
    assert f.clear_ir_stuck("A", actual=1) == [("A", 1)]   # 解除時回到真值
    assert f.filter_ir([("A", 0)]) == [("A", 0)]


def test_ir_stuck_while_blocked_sends_fault_value():
    f = FaultInjector()
    f.filter_ir([("A", 1)])
    assert f.set_ir_stuck("A", 0) == [("A", 0)]
    assert "ir_stuck(A,0)" in f.active()
    assert f.clear_all({"A": 1, "E": 0, "X": 0}) == [("A", 1)]
    assert f.active() == []

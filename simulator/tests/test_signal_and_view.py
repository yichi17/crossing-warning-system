import pytest

import config
from link import Msg
from main import PicoView, gate_arms
from world import Train


def _run(train: Train, sig_fn, seconds: float, dt: float = 1 / 60):
    for _ in range(int(seconds / dt)):
        train.update(dt, sig_fn(train))


# ---------------------------------------------------------------- 號誌煞車

def test_red_early_stops_at_stop_line():
    t = Train(x_head=config.BEAMS["A"])
    _run(t, lambda tr: "R", 30)
    assert t.v == 0
    assert t.x_head == pytest.approx(config.STOP_LINE_X, abs=1)
    assert t.x_head <= config.STOP_LINE_X


def test_red_too_late_keeps_going():
    brake = config.V_CRUISE ** 2 / (2 * config.A_BRAKE_MAX)
    t = Train(x_head=config.STOP_LINE_X - brake + 20)      # 已停不下
    _run(t, lambda tr: "R", 3)
    assert t.x_head > config.STOP_LINE_X and t.v == config.V_CRUISE


def test_red_just_in_time_never_exceeds_brake_max():
    brake = config.V_CRUISE ** 2 / (2 * config.A_BRAKE_MAX)
    t = Train(x_head=config.STOP_LINE_X - brake - 1)
    a = t.accel("R")
    assert -a <= config.A_BRAKE_MAX
    _run(t, lambda tr: "R", 10)
    assert t.v == 0 and t.x_head <= config.STOP_LINE_X


def test_red_after_passing_stop_line_keeps_going():
    t = Train(x_head=config.STOP_LINE_X + 10)
    _run(t, lambda tr: "R", 1)
    assert t.v == config.V_CRUISE


@pytest.mark.parametrize("sig", ["G", "OFF", "UNKNOWN", None])
def test_non_red_accelerates(sig):
    t = Train(v=0)
    _run(t, lambda tr: sig, 1)
    assert t.v == pytest.approx(config.A_ACCEL, rel=0.05)


def test_green_after_stop_resumes():
    t = Train(x_head=config.BEAMS["A"])
    _run(t, lambda tr: "R", 30)
    assert t.v == 0
    _run(t, lambda tr: "G", 5)
    assert t.v == config.V_CRUISE and t.x_head > config.STOP_LINE_X and not t.braking


# ---------------------------------------------------------------- pico_view

def test_pico_view_apply_and_reset():
    p = PicoView()
    assert (p.state, p.gate, p.lamp, p.sig) == ("UNKNOWN", None, None, "UNKNOWN")
    for m in [Msg("STATE", ("WARNING",), 0), Msg("GATE", (90,), 0),
              Msg("LAMP", (1, 0), 0), Msg("SIG", ("R",), 0), Msg("EVT", ("X", 1), 0)]:
        p.apply(m)
    assert (p.state, p.gate, p.lamp, p.sig) == ("WARNING", 90, (1, 0), "R")
    p.apply(Msg("DISCONNECT", (), 0))
    assert (p.state, p.gate, p.lamp, p.sig) == ("UNKNOWN", None, None, "UNKNOWN")


def test_gate_geometry():
    x1, x2 = config.CROSSING_X
    (n_piv, n_tip), (s_piv, s_tip) = gate_arms(90)       # 放下：橫跨道路
    assert n_tip == pytest.approx((x2, n_piv[1]))
    assert s_tip == pytest.approx((x1, s_piv[1]))
    (n_piv, n_tip), (s_piv, s_tip) = gate_arms(0)        # 升起：指離軌道
    assert n_tip[1] < n_piv[1] and s_tip[1] > s_piv[1]

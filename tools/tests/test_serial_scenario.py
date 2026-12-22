"""serial_scenario.py 不需實機部分的單元測試（只用標準函式庫）：
python3 -m unittest tools/tests/test_serial_scenario.py

demo2b（遲滯區間的實機驗證）用固定種子的雜訊讀值；這裡確認：
  - 序列可重現、符合模擬器的雜訊模型；
  - 實際使用的序列「能區分有／沒有遲滯的韌體」（以和韌體相同邏輯的參考模型驗證）；
  - Link 依序送出序列、Scenario.expect_count 計數正確。
"""
import os
import re
import socket
import statistics
import sys
import unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(__file__), os.path.join(os.path.dirname(__file__), "..")]
import serial_scenario as ss  # noqa: E402

CONFIG_H = os.path.join(os.path.dirname(__file__), "..", "..", "firmware", "src", "core", "config.h")


def filter_events(series, threshold, clear, n=3, present=False):
    """參考模型（與 firmware/src/core/obstacle_filter.c 相同邏輯，只供測試）：
    未受困時連續 n 筆 < threshold → OBSTACLE；已受困時連續 n 筆 >= clear → CLEAR。
    回傳 [(索引, "OBSTACLE"|"CLEAR"), ...]。"""
    out, below, above = [], 0, 0
    for i, mm in enumerate(series):
        if not present:
            below = below + 1 if mm < threshold else 0
            if below >= n:
                out.append((i, "OBSTACLE")); present, below = True, 0
        else:
            above = above + 1 if mm >= clear else 0
            if above >= n:
                out.append((i, "CLEAR")); present, above = False, 0
    return out


def kinds(events, kind):
    return [i for i, k in events if k == kind]


# ---------------------------------------------------------------- T0 門檻常數

class TestThresholdConstants(unittest.TestCase):
    def test_matches_firmware_config(self):
        src = open(CONFIG_H, encoding="utf-8").read()
        val = lambda name: int(re.search(rf"#define\s+{name}\s+(\d+)", src).group(1))
        self.assertEqual(ss.OBSTACLE_THRESHOLD_MM, val("OBSTACLE_THRESHOLD_MM"))
        self.assertEqual(ss.OBSTACLE_CLEAR_MM, val("OBSTACLE_CLEAR_MM"))
        self.assertEqual(ss.OBSTACLE_CONFIRM_N, val("OBSTACLE_CONFIRM_N"))


# ---------------------------------------------------------------- T1 序列可重現

class TestNoiseSeries(unittest.TestCase):
    def test_same_seed_same_series(self):
        self.assertEqual(ss.noise_series(305, 5, 200, 7), ss.noise_series(305, 5, 200, 7))
        self.assertNotEqual(ss.noise_series(305, 5, 200, 7), ss.noise_series(305, 5, 200, 8))

    def test_integers_non_negative_and_statistics(self):
        s = ss.noise_series(305, 5, 200, 7)
        self.assertEqual(len(s), 200)
        self.assertTrue(all(isinstance(v, int) and v >= 0 for v in s))
        self.assertAlmostEqual(statistics.mean(s), 305, delta=1.5)
        self.assertTrue(3 <= statistics.pstdev(s) <= 7)
        self.assertTrue(all(v >= 0 for v in ss.noise_series(2, 5, 200, 7)))  # 下限 0

    def test_does_not_touch_global_random(self):
        import random
        random.seed(1); a = random.random()
        random.seed(1); ss.noise_series(305, 5, 50, 7); b = random.random()
        self.assertEqual(a, b)


# ---------------------------------------------------------------- T2、T3 序列的條件

class TestCheckSeries(unittest.TestCase):
    def test_demo2b_series_pass(self):
        for name, (kind, mean, sigma, n, seed) in ss.DEMO2B_SERIES.items():
            with self.subTest(name=name):
                self.assertEqual(ss.check_series(ss.noise_series(mean, sigma, n, seed), kind), [])

    def test_band_present_needs_runs_on_both_sides(self):
        self.assertNotEqual(ss.check_series([305] * 200, "band_present"), [])   # 沒有 < 300 的連續 3 筆
        self.assertNotEqual(ss.check_series([299] * 200, "band_present"), [])   # 沒有 >= 300 的連續 3 筆
        ok = [299, 299, 299, 301, 301, 301] * 10
        self.assertEqual(ss.check_series(ok, "band_present"), [])

    def test_band_present_rejects_clear_run(self):
        s = [299, 299, 299, 301, 301, 301] * 10 + [320, 321, 322]
        self.assertNotEqual(ss.check_series(s, "band_present"), [])
        s2 = [299, 299, 299, 301, 301, 301] * 10 + [320, 321, 305, 320]  # 不連續 3 筆：可以
        self.assertEqual(ss.check_series(s2, "band_present"), [])

    def test_band_absent_rejects_obstacle_run(self):
        self.assertEqual(ss.check_series([310, 299, 299, 310] * 20, "band_absent"), [])
        self.assertNotEqual(ss.check_series([310] * 20 + [299, 298, 297] + [310] * 20, "band_absent"), [])

    def test_far_requires_all_at_or_above_clear(self):
        self.assertEqual(ss.check_series([500, 320, 510] * 20, "far"), [])
        self.assertNotEqual(ss.check_series([500] * 50 + [319] + [500] * 50, "far"), [])

    def test_unknown_kind_raises(self):
        with self.assertRaises(ValueError):
            ss.check_series([500], "nope")


# ---------------------------------------------------------------- T4 序列能區分韌體

class TestSeriesDiscriminate(unittest.TestCase):
    def series(self, name):
        _, mean, sigma, n, seed = ss.DEMO2B_SERIES[name]
        return ss.noise_series(mean, sigma, n, seed)

    def test_reference_model_matches_firmware_logic(self):
        self.assertEqual(filter_events([299, 299, 299], 300, 320), [(2, "OBSTACLE")])
        self.assertEqual(filter_events([300] * 9, 300, 320), [])
        self.assertEqual(filter_events([319] * 9, 300, 320, present=True), [])
        self.assertEqual(filter_events([320] * 3, 300, 320, present=True), [(2, "CLEAR")])

    def test_correct_firmware(self):
        self.assertEqual(filter_events(self.series("P2"), 300, 320), [])                     # 未受困：不受困
        self.assertEqual(filter_events(self.series("P4"), 300, 320, present=True), [])       # 已受困：不解除
        self.assertEqual(filter_events(self.series("P6"), 300, 320, present=True), [(2, "CLEAR")])

    def test_no_hysteresis_flaps_in_p4(self):
        ev = filter_events(self.series("P4"), 300, 300, present=True)
        self.assertGreaterEqual(len(kinds(ev, "CLEAR")), 5)  # 換種子時也要有同樣的區分能力

    def test_old_threshold_500_flaps_in_p6(self):
        ev = filter_events(self.series("P6"), 500, 500, present=True)
        self.assertGreaterEqual(len(kinds(ev, "OBSTACLE")), 2)


# ---------------------------------------------------------------- T5 Link 送出序列

class TestLinkTofSeries(unittest.TestCase):
    def setUp(self):
        self.a, self.b = socket.socketpair()
        self.b.setblocking(False)
        with mock.patch.object(ss, "open_port", return_value=self.a.fileno()):
            self.link = ss.Link("/dev/null-test")
        self.link._print = lambda text: None

    def tearDown(self):
        self.a.close(); self.b.close()

    def sent(self):
        try:
            data = self.b.recv(65536).decode()
        except BlockingIOError:
            return []
        return [l for l in data.split("\n") if l]

    def tick(self, n):
        for _ in range(n):
            self.link.tof_next = 0.0      # 不等 50 ms，直接送下一筆
            self.link._tick_tof()

    def test_series_in_order_then_holds_last(self):
        self.link.set_tof_series([301, 302, 303])
        self.tick(4)
        self.assertEqual(self.sent(), ["TOF,301", "TOF,302", "TOF,303", "TOF,303", "TOF,303"])
        self.assertEqual(self.link.tof_mm, 303)

    def test_set_tof_unchanged_behaviour(self):
        self.link.set_tof(8190)
        self.tick(2)
        self.assertEqual(self.sent(), ["TOF,8190"] * 3)
        self.link.set_tof(8190)            # 相同值：不重送、不重排
        self.assertEqual(self.sent(), [])
        self.link.set_tof(None)
        self.tick(2)
        self.assertEqual(self.sent(), [])

    def test_set_tof_cancels_pending_series(self):
        self.link.set_tof_series([301, 302, 303, 304])
        self.link.set_tof(900)
        self.tick(2)
        self.assertEqual(self.sent(), ["TOF,301", "TOF,900", "TOF,900", "TOF,900"])

    def test_empty_series_rejected(self):
        with self.assertRaises(ValueError):
            self.link.set_tof_series([])


# ---------------------------------------------------------------- T6 expect_count

class FakeLink:
    def __init__(self, lines):
        self.lines = [(i * 0.05, l) for i, l in enumerate(lines)]
        self.printed = []

    def now(self):
        return 0.0

    def _print(self, text):
        self.printed.append(text)


class TestExpectCount(unittest.TestCase):
    LINES = ["STATE,EMERGENCY", "EVT,CLEAR,100", "STATE,MONITOR", "EVT,CLEAR,200", "SIG,G"]

    def run_count(self, n, lines=None):
        link = FakeLink(["STATE,EMERGENCY"])
        sc = ss.Scenario(link, "t")
        link.lines += [(1.0, l) for l in (lines if lines is not None else self.LINES)]
        return sc.expect_count(r"^EVT,CLEAR,\d+$", n, "CLEAR 次數")

    def test_exact_count_passes(self):
        self.assertTrue(self.run_count(2))

    def test_fewer_or_more_fails(self):
        self.assertFalse(self.run_count(1))
        self.assertFalse(self.run_count(3))

    def test_zero(self):
        self.assertTrue(self.run_count(0, ["STATE,EMERGENCY", "SIG,R"]))
        self.assertFalse(self.run_count(0))

    def test_only_counts_after_mark(self):
        link = FakeLink(["EVT,CLEAR,1", "EVT,CLEAR,2"])
        sc = ss.Scenario(link, "t")          # mark 在這兩行之後
        link.lines.append((1.0, "EVT,CLEAR,3"))
        self.assertTrue(sc.expect_count(r"^EVT,CLEAR,\d+$", 1, "只算 mark 之後"))

    def test_result_recorded_with_count(self):
        link = FakeLink([])
        sc = ss.Scenario(link, "t")
        link.lines += [(1.0, "EVT,CLEAR,1")]
        sc.expect_count(r"^EVT,CLEAR,\d+$", 0, "CLEAR")
        self.assertEqual(sc.results[-1][0], False)
        self.assertIn("1", sc.results[-1][1])


# ---------------------------------------------------------------- P5 的前提：目前狀態為 EMERGENCY

class FakeTofLink(FakeLink):
    """記錄 set_tof 與 pump 的假連線（不送出任何東西）。"""

    def __init__(self, lines):
        super().__init__(lines)
        self.tof_calls, self.pumped = [], 0.0

    def set_tof(self, mm):
        self.tof_calls.append(mm)

    def pump(self, seconds):
        self.pumped += seconds
        return []


class TestPhaseP5(unittest.TestCase):
    def run_p5(self, lines):
        link = FakeTofLink(lines)
        sc = ss.Scenario(link, "t")
        ok = ss.phase_p5(sc, link)
        return ok, sc, link

    def test_current_state_is_latest_state_line(self):
        lines = [(0, "STATE,MONITOR"), (1, "STATE,EMERGENCY"), (2, "SIG,R"), (3, "GATE,90")]
        self.assertEqual(ss.current_state(lines), "EMERGENCY")
        self.assertEqual(ss.current_state(lines + [(4, "STATE,MONITOR"), (5, "SIG,G")]), "MONITOR")
        self.assertIsNone(ss.current_state([(0, "SIG,R"), (1, "LOG,alive,1")]))

    def test_emergency_runs_319_check(self):
        ok, sc, link = self.run_p5(["STATE,MONITOR", "STATE,EMERGENCY", "SIG,R"])
        self.assertTrue(ok)
        self.assertTrue(sc.results[0][0])
        self.assertIn("EMERGENCY", sc.results[0][1])
        self.assertEqual(link.tof_calls, [ss.OBSTACLE_CLEAR_MM - 1])
        self.assertAlmostEqual(link.pumped, 1.0)
        self.assertEqual(len(sc.results), 2)
        self.assertTrue(sc.results[1][0])           # 1 s 內沒有 EVT,CLEAR
        self.assertIn(str(ss.OBSTACLE_CLEAR_MM - 1), sc.results[1][1])

    def test_not_emergency_fails_and_skips_319(self):
        """沒有遲滯的韌體：P4 結束時已經是 MONITOR，319 不解除的檢查沒有意義。"""
        ok, sc, link = self.run_p5(["STATE,EMERGENCY", "SIG,R", "EVT,CLEAR,1", "STATE,MONITOR", "SIG,G"])
        self.assertFalse(ok)
        self.assertEqual(len(sc.results), 1)
        self.assertFalse(sc.results[0][0])
        self.assertIn("MONITOR", sc.results[0][1])
        self.assertEqual(link.tof_calls, [])
        self.assertEqual(link.pumped, 0.0)

    def test_no_state_line_fails(self):
        ok, sc, link = self.run_p5(["SIG,R"])
        self.assertFalse(ok)
        self.assertFalse(sc.passed())
        self.assertEqual(link.tof_calls, [])

    def test_demo2b_uses_phase_p5(self):
        import inspect
        src = inspect.getsource(ss.scenario_demo2b)
        self.assertIn("phase_p5(sc, link)", src)
        self.assertNotIn("link.set_tof(cl - 1)", src)   # P5 只在 phase_p5 裡送 319


# ---------------------------------------------------------------- 情境註冊

class TestRegistry(unittest.TestCase):
    def test_demo2b_registered_and_in_all(self):
        self.assertIs(ss.SCENARIOS["demo2b"], ss.scenario_demo2b)
        self.assertIn("demo2b", ss.ALL)
        self.assertLess(ss.ALL.index("demo2"), ss.ALL.index("demo2b"))


if __name__ == "__main__":
    unittest.main()

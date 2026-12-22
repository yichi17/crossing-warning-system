"""measure.py 的單元測試：python3 -m unittest tools/tests/test_measure.py"""
import csv
import io
import os
import sys
import unittest

sys.path[:0] = [os.path.dirname(__file__), os.path.join(os.path.dirname(__file__), "..")]
import measure as ms  # noqa: E402
from test_demo_check import Builder, button, manual, normal  # noqa: E402

MS = 1000


def us_of(rnd, kind, line):
    return next(t for t, k, l in rnd.rows if k == kind and l == line)


class TestWarning(unittest.TestCase):
    def test_ir_a_to_first_lamp(self):
        rnd = normal(Builder()).rounds()[0]
        self.assertAlmostEqual(ms.warning_latency(rnd), 5.0, places=6)        # normal()：IR,A,1 後 5 ms LAMP,1,0

    def test_lamp_before_approach_ignored(self):
        b = Builder().scn(0, "SCN,normal,start").rx(10, "LAMP,1,0").rx(10, "LAMP,0,0").tx(100, "IR,A,1")
        b.rx(2, "STATE,WARNING").rx(1, "LAMP,1,0").scn(100, "SCN,normal,end")
        self.assertAlmostEqual(ms.warning_latency(b.rounds()[0]), 3.0, places=6)

    def test_not_idle_at_approach_not_counted(self):
        """按鈕在列車到達 A 光束前按下，IR,A,1 時已是 EMERGENCY、警示燈早已在閃，
        之後的 LAMP,1,0 只是閃爍週期的一步，不是警示啟動。"""
        b = Builder().scn(0, "SCN,emergency_button,start").rx(10, "STATE,IDLE").rx(0, "LAMP,0,0")
        b.rx(500, "EVT,BUTTON,1").rx(0, "STATE,EMERGENCY").rx(0, "LAMP,1,0").rx(500, "LAMP,0,1")
        b.tx(200, "IR,A,1").rx(300, "LAMP,1,0").scn(100, "SCN,emergency_button,end")
        self.assertIsNone(ms.warning_latency(b.rounds()[0]))

    def test_idle_state_at_approach_counted(self):
        b = Builder().scn(0, "SCN,normal,start").rx(10, "STATE,IDLE").rx(0, "LAMP,0,0")
        b.tx(500, "IR,A,1").rx(2, "STATE,WARNING").rx(0, "LAMP,1,0").scn(100, "SCN,normal,end")
        self.assertAlmostEqual(ms.warning_latency(b.rounds()[0]), 2.0, places=6)

    def test_missing_returns_none(self):
        b = Builder().scn(0, "SCN,normal,start").tx(100, "IR,A,1").scn(100, "SCN,normal,end")
        self.assertIsNone(ms.warning_latency(b.rounds()[0]))


class TestObstacle(unittest.TestCase):
    def rnd(self, before_monitor=False):
        b = Builder()
        b.tof_stop = 0                                 # 不自動補 TOF,8190（實際紀錄每 50 ms 只有一筆讀值）
        b.scn(0, "SCN,trapped,start").tx(1000, "IR,A,1").rx(5, "STATE,WARNING")
        if before_monitor:                             # 車在受困偵測開啟前就放好：低讀值一路持續到 MONITOR 之後
            b.tx(2400, "TOF,110").tx(50, "TOF,111").rx(45, "STATE,MONITOR").tx(5, "TOF,110").tx(50, "TOF,112")
            b.tx(50, "TOF,108")
        else:
            b.rx(2500, "STATE,MONITOR").tx(200, "TOF,8190").tx(50, "TOF,110").tx(50, "TOF,112").tx(50, "TOF,108")
        b.rx(2, "EVT,OBSTACLE,1").rx(0, "STATE,EMERGENCY").rx(1, "SIG,R").scn(500, "SCN,trapped,end")
        return b

    def test_first_low_to_red_and_processing(self):
        r = ms.obstacle_latency(self.rnd().rounds()[0])
        self.assertAlmostEqual(r[0], 103.0, places=6)   # 第 1 筆 → SIG,R
        self.assertAlmostEqual(r[1], 3.0, places=6)     # 第 3 筆 → SIG,R

    def test_low_before_monitor_ignored(self):
        """受困偵測從 MONITOR 開始：反應時間從 MONITOR 後的第 1 筆低讀值算起（5 ms 後），不是車放下的時間。"""
        rows = self.rnd(before_monitor=True).rounds()[0]
        self.assertAlmostEqual(ms.obstacle_latency(rows)[0], 103.0, places=6)
        self.assertAlmostEqual(ms.obstacle_latency(rows)[1], 3.0, places=6)

    def test_threshold_from_script_constant(self):
        b = Builder()
        b.tof_stop = 0
        b.scn(0, "SCN,trapped,start").tx(1000, "IR,A,1").rx(2500, "STATE,MONITOR")
        b.tx(50, "TOF,300").tx(50, "TOF,299").tx(50, "TOF,299").tx(50, "TOF,299")   # 300 不算低
        b.rx(2, "EVT,OBSTACLE,1").rx(1, "SIG,R").scn(500, "SCN,trapped,end")
        self.assertAlmostEqual(ms.obstacle_latency(b.rounds()[0])[0], 103.0, places=6)

    def test_no_obstacle_none(self):
        self.assertIsNone(ms.obstacle_latency(normal(Builder()).rounds()[0]))


class TestButton(unittest.TestCase):
    def rnd(self, isr_before_evt_ms=0.5, offset_us=5_000_000, red_before=False):
        """Pico 時鐘 = 電腦時鐘 - offset_us。IR,A,1 在 Pico 解析的時間為 TX + 0.4 ms。"""
        b = Builder().scn(0, "SCN,emergency_button,start")
        if red_before:
            b.rx(10, "SIG,R").rx(10, "SIG,G")        # 回合開頭的紅燈（例如前一個狀態的重送）不算
        b.tx(1000, "IR,A,1")
        t_a = b.t
        b.rx(1, f"EVT,IR_APPROACH,{t_a + 400 - offset_us}").rx(0, "STATE,WARNING").rx(1000, "LAMP,1,0")
        b.at(2000, "NOP", "x")
        t_press = b.t                                  # 按下的電腦時間（紀錄裡沒有，只用來組資料）
        b.rx(isr_before_evt_ms, f"EVT,BUTTON,{t_press - offset_us}").rx(0, "STATE,EMERGENCY").rx(1, "SIG,R")
        b.scn(500, "SCN,emergency_button,end")
        rows = [r for r in b.rows if ",NOP," not in r]
        b.rows = rows
        return b.rounds()[0]

    def test_isr_to_red_using_clock_offset(self):
        r = ms.button_latency(self.rnd())
        # 對齊以 IR,A,1 的 TX 為 EVT,IR_APPROACH 的時間（忽略 USB 單程約 0.4 ms），所以結果多算 0.4 ms
        self.assertAlmostEqual(r, 0.5 + 1.0 + 0.4, places=3)

    def test_red_before_button_ignored(self):
        self.assertAlmostEqual(ms.button_latency(self.rnd(red_before=True)), 1.9, places=3)

    def test_without_approach_none(self):
        b = Builder().scn(0, "SCN,emergency_button,start").rx(100, "EVT,BUTTON,123").rx(1, "SIG,R")
        self.assertIsNone(ms.button_latency(b.scn(100, "SCN,emergency_button,end").rounds()[0]))

    def test_demo_check_builder_round(self):
        rnd = button(Builder()).rounds()[0]           # 該測資沒有 EVT,IR_APPROACH → 無法對齊
        self.assertIsNone(ms.button_latency(rnd))


class TestRtt(unittest.TestCase):
    def test_ping_pong_pairs(self):
        b = Builder().scn(0, "SCN,normal,start").tx(10, "PING,1").rx(0.8, "PONG,1").tx(1000, "PING,2")
        b.rx(1.2, "PONG,2").tx(1000, "PING,3").scn(10, "SCN,normal,end")
        rows = ms.load_rows(b.rounds())
        self.assertEqual([round(x, 3) for x in ms.ping_rtts(rows)], [0.8, 1.2])


class TestCollect(unittest.TestCase):
    def test_collect_and_csv(self):
        rounds = normal(Builder()).rounds() + manual(Builder(), name="trapped").rounds()
        recs = ms.collect(rounds, "run_x.csv")
        kinds = sorted({r["metric"] for r in recs})
        self.assertEqual(kinds, ["obstacle_processing", "obstacle_reaction", "warning_start"])
        buf = io.StringIO()
        ms.write_csv(recs, buf)
        rows = list(csv.DictReader(io.StringIO(buf.getvalue())))
        self.assertEqual(rows[0].keys(), {"metric", "run_file", "round", "scenario", "value_ms"})
        self.assertEqual(rows[0]["run_file"], "run_x.csv")

    def test_aborted_round_skipped(self):
        b = normal(Builder())
        b.rows[-1] = b.rows[-1].replace("SCN,normal,end", "SCN,normal,abort")
        self.assertEqual(ms.collect(b.rounds(), "f"), [])

    def test_summary(self):
        recs = [{"metric": "warning_start", "value_ms": v} for v in (1.0, 2.0, 3.0, 6.0)]
        s = ms.summarize(recs)["warning_start"]
        self.assertEqual((s["n"], s["min"], s["max"]), (4, 1.0, 6.0))
        self.assertAlmostEqual(s["mean"], 3.0)


if __name__ == "__main__":
    unittest.main()

"""demo_check.py 的單元測試（只用標準函式庫）：python3 -m unittest tools/test_demo_check.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import demo_check as dc  # noqa: E402

MS = 1000


class Builder:
    """以毫秒為單位組出模擬器的 run CSV（t_host_us,kind,line）。"""

    def __init__(self, tof_hole_ms=None):
        self.t = 1_000_000 * MS
        self.rows = ["t_host_us,kind,line"]
        self.tof_stop = None          # 之後不再自動補 TOF（情境 4 的 tof_silent）
        self.tof_hole = tof_hole_ms   # (從第一行起算的毫秒, 長度毫秒)：這段期間不補 TOF

    def at(self, dt_ms, kind, line):
        self.t += int(dt_ms * MS)
        self.rows.append(f'{self.t},{kind},"{line}"')
        return self

    def tx(self, dt, line): return self.at(dt, "TX", line)
    def rx(self, dt, line): return self.at(dt, "RX", line)
    def scn(self, dt, line): return self.at(dt, "SCN", line)

    def gate(self, dt_step, a, b):
        step = 3 if b > a else -3
        for g in range(a + step, b + step, step):
            self.rx(dt_step, f"GATE,{g}")
        return self

    def lamps(self, n):
        for i in range(n):
            self.rx(500, "LAMP,1,0" if i % 2 == 0 else "LAMP,0,1")
        return self

    def rounds(self):
        """和模擬器一樣每 50 ms 補一筆 TX TOF,8190（到 tof_stop 為止，跳過 tof_hole）。"""
        body = [(int(r.split(",")[0]), 1, r) for r in self.rows[1:]]
        t0, end = body[0][0], body[-1][0]
        stop = end if self.tof_stop is None else min(end, self.tof_stop)
        fill, t = [], t0
        while t <= stop:
            hole = self.tof_hole and t0 + self.tof_hole[0] * MS <= t < t0 + sum(self.tof_hole) * MS
            if not hole:
                fill.append((t, 0, f'{t},TX,"TOF,8190"'))
            t += 50 * MS
        rows = [self.rows[0]] + [r for _, _, r in sorted(body + fill, key=lambda x: (x[0], x[1]))]
        return dc.split_rounds(dc.parse_run(rows))


def normal(b, warn_ms=3000):
    b.scn(0, "SCN,normal,start").tx(4000, "IR,A,1")
    b.rx(5, "EVT,IR_APPROACH,100000000").rx(0, "STATE,WARNING").rx(0, "LAMP,1,0").lamps(5)
    b.rx(warn_ms - 2500, "STATE,MONITOR").gate(20, 0, 90).tx(2000, "IR,E,1").rx(5, "EVT,IR_ENTRY,106000000")
    b.rx(0, "STATE,CROSSING").tx(300, "IR,A,0").tx(100, "IR,X,1").tx(1000, "IR,E,0")
    b.tx(1500, "IR,X,0").rx(5, "EVT,IR_EXIT,106400000")       # X 恢復（車尾通過）才離開
    b.rx(0, "STATE,IDLE").rx(0, "LAMP,0,0").gate(20, 90, 0).rx(0, "SIG,G")
    b.scn(2000, "SCN,normal,end")
    return b


def normal_early_raise(b):
    """12/19 之前的韌體：X 遮斷（車頭到達出口）就升起柵欄，車尾還在平交道上。"""
    b.scn(0, "SCN,normal,start").tx(4000, "IR,A,1")
    b.rx(5, "EVT,IR_APPROACH,100000000").rx(0, "STATE,WARNING").rx(0, "LAMP,1,0").lamps(5)
    b.rx(500, "STATE,MONITOR").gate(20, 0, 90).tx(2000, "IR,E,1").rx(5, "STATE,CROSSING")
    b.tx(400, "IR,X,1").rx(5, "EVT,IR_EXIT,106400000").rx(0, "STATE,IDLE").rx(0, "LAMP,0,0").gate(20, 90, 0)
    b.rx(0, "SIG,G").tx(1000, "IR,E,0").tx(1500, "IR,X,0").scn(2000, "SCN,normal,end")
    return b


def ok_all(results):
    return all(ok for ok, _ in results)


def failed(results):
    return [w for ok, w in results if not ok]


class TestParse(unittest.TestCase):
    def test_rows_sorted_by_time(self):
        """模擬器的 SCN 由主行程經佇列交給子行程寫入，行序可能比時間戳晚幾毫秒。"""
        rows = dc.parse_run(["t_host_us,kind,line", '2000,RX,"STATE,IDLE"', '1000,SCN,"SCN,normal,start"',
                             '1500,TX,"IR,A,1"'])
        self.assertEqual([t for t, _, _ in rows], [1000, 1500, 2000])
        self.assertEqual(dc.split_rounds(rows)[0].rows[0][1], "TX")

    def test_parse_and_split(self):
        b = Builder().scn(0, "SCN,normal,start").tx(10, "TOF,8190").scn(10, "SCN,normal,end")
        b.scn(10, "SCN,trapped,start").rx(10, "STATE,IDLE")
        rs = b.rounds()
        self.assertEqual([(r.name, r.how) for r in rs], [("normal", "end"), ("trapped", "open")])
        self.assertEqual(rs[0].rows[0][1:], ("TX", "TOF,8190"))
        self.assertEqual(rs[1].rows[-1][1:], ("RX", "STATE,IDLE"))

    def test_line_with_comma_quoted(self):
        rows = dc.parse_run(['t_host_us,kind,line', '5,RX,"LAMP,1,0"'])
        self.assertEqual(rows, [(5, "RX", "LAMP,1,0")])

    def test_abort(self):
        rs = Builder().scn(0, "SCN,tof_fault,start").scn(10, "SCN,tof_fault,abort").rounds()
        self.assertEqual(rs[0].how, "abort")


class TestNormal(unittest.TestCase):
    def test_pass(self):
        res = dc.check_round(normal(Builder()).rounds()[0])
        self.assertTrue(ok_all(res), failed(res))

    def test_abort_fails(self):
        b = normal(Builder())
        b.rows[-1] = b.rows[-1].replace("SCN,normal,end", "SCN,normal,abort")
        self.assertIn("回合正常結束", " ".join(failed(dc.check_round(b.rounds()[0]))))

    def test_emergency_fails(self):
        b = normal(Builder())
        b.rows.insert(20, f'{b.t},RX,"STATE,EMERGENCY"')
        self.assertTrue(failed(dc.check_round(b.rounds()[0])))

    def test_gate_jump_fails(self):
        b = normal(Builder())
        b.rows = [r for r in b.rows if '"GATE,45"' not in r and '"GATE,48"' not in r]
        self.assertIn("柵欄", " ".join(failed(dc.check_round(b.rounds()[0]))))

    def test_lamp_not_alternating_fails(self):
        b = normal(Builder())
        b.rows = [r.replace('"LAMP,0,1"', '"LAMP,1,0"') for r in b.rows]
        self.assertIn("交替", " ".join(failed(dc.check_round(b.rounds()[0]))))

    def test_lamp_resend_duplicates_ok(self):
        b = normal(Builder())
        i = next(i for i, r in enumerate(b.rows) if '"LAMP,0,1"' in r)
        b.rows.insert(i + 1, b.rows[i])                     # 每秒重送：同一個值連續出現
        res = dc.check_round(b.rounds()[0])
        self.assertTrue(ok_all(res), failed(res))

    def test_lamp_both_on_fails(self):
        b = normal(Builder())
        i = next(i for i, r in enumerate(b.rows) if '"LAMP,0,1"' in r)
        b.rows[i] = b.rows[i].replace('"LAMP,0,1"', '"LAMP,1,1"')
        self.assertIn("交替", " ".join(failed(dc.check_round(b.rounds()[0]))))

    def test_warning_to_monitor_timing(self):
        b = normal(Builder())
        b.rows = [r for r in b.rows if '"STATE,MONITOR"' not in r]
        self.assertTrue(failed(dc.check_round(b.rounds()[0])))

    def test_warning_too_short_or_long_fails(self):
        for warn_ms in (2500, 3500):
            res = dc.check_round(normal(Builder(), warn_ms=warn_ms).rounds()[0])
            self.assertIn("WARNING → MONITOR", " ".join(failed(res)), warn_ms)

    def test_gate_down_before_train_enters(self):
        b = Builder().scn(0, "SCN,normal,start").tx(4000, "IR,A,1").rx(5, "STATE,WARNING").lamps(2)
        b.tx(100, "IR,E,1").rx(3000, "STATE,MONITOR").gate(20, 0, 90).rx(0, "STATE,CROSSING")
        b.tx(300, "IR,X,1").rx(5, "STATE,IDLE").gate(20, 90, 0).scn(100, "SCN,normal,end")
        self.assertIn("柵欄放下後列車才進入", " ".join(failed(dc.check_round(b.rounds()[0]))))

    def test_garbled_drop_fails_but_log_drop_ok(self):
        b = normal(Builder())
        b.rows.insert(5, f'{b.t},DROP,"LOG,alive,10"')
        self.assertTrue(ok_all(dc.check_round(b.rounds()[0])))
        b.rows.insert(6, f'{b.t},DROP,"GATE,9LAMP,1,0"')
        self.assertIn("格式錯誤", " ".join(failed(dc.check_round(b.rounds()[0]))))


def trapped(b, red_at_ms=4250, enter_while_red=False):
    b.scn(0, "SCN,trapped,start").tx(4000, "IR,A,1").rx(5, "STATE,WARNING").lamps(6)
    b.rx(0, "STATE,MONITOR").gate(20, 0, 90)                 # A 後 3005 + 3000 + 600 ms
    b.tx(red_at_ms - 3605 - 200, "TOF,110").rx(200, "EVT,OBSTACLE,104200000").rx(0, "STATE,EMERGENCY").rx(0, "SIG,R")
    if enter_while_red:
        b.tx(1000, "IR,E,1").rx(5, "STATE,CROSSING")
    b.tx(4000, "TOF,8190").rx(150, "EVT,CLEAR,108500000").rx(0, "STATE,MONITOR").rx(0, "SIG,G")
    if not enter_while_red:
        b.tx(1500, "IR,E,1").rx(5, "STATE,CROSSING")
    b.tx(400, "IR,X,1").tx(2400, "IR,X,0").rx(5, "STATE,IDLE").gate(20, 90, 0).scn(2000, "SCN,trapped,end")
    return b


class TestTofGap(unittest.TestCase):
    def test_normal_gap_under_limit_ok(self):
        res = dc.check_round(normal(Builder(tof_hole_ms=(2000, 400))).rounds()[0])   # 間隔 0.45 s
        self.assertTrue(ok_all(res), failed(res))

    def test_gap_over_limit_fails(self):
        res = dc.check_round(normal(Builder(tof_hole_ms=(2000, 500))).rounds()[0])   # 間隔 0.55 s
        self.assertIn("TOF 間隔", " ".join(failed(res)))

    def test_no_tof_fails(self):
        b = normal(Builder())
        b.tof_stop = 0
        self.assertIn("TOF", " ".join(failed(dc.check_round(b.rounds()[0]))))

    def test_tof_fault_silence_not_counted(self):
        b = tof_fault(Builder())
        end = b.rows.pop()                                  # 靜默 30 s 後恢復送 TOF（Pico 沒有鎖在 FAILSAFE 時）
        b.tx(1000, "TOF,8190").tx(50, "TOF,8190").rows.append(end.replace(end.split(",")[0], str(b.t + 50 * MS)))
        res = dc.check_round(b.rounds()[0])
        self.assertFalse([w for w in failed(res) if "TOF 間隔" in w], res)


class TestTrapped(unittest.TestCase):
    def test_pass_and_reports_red_time(self):
        res = dc.check_round(trapped(Builder()).rounds()[0])
        self.assertTrue(ok_all(res), failed(res))
        self.assertTrue(any("4.25" in w for _, w in res), res)

    def test_train_entered_while_red_fails(self):
        res = dc.check_round(trapped(Builder(), enter_while_red=True).rounds()[0])
        self.assertIn("停在停車線前", " ".join(failed(res)))

    def test_red_before_approach_not_used(self):
        """Pico 已在 FAILSAFE（IR,A,1 之前就一直重送 SIG,R）：不可拿來算轉紅時間，紅燈期間的檢查也不可空洞地通過。"""
        b = Builder().scn(0, "SCN,trapped,start").rx(100, "STATE,FAILSAFE").rx(0, "SIG,R").rx(0, "GATE,90")
        b.tx(500, "TOF,110").tx(4000, "IR,A,1").rx(1000, "STATE,FAILSAFE").rx(0, "SIG,R")
        b.scn(2000, "SCN,trapped,abort")
        res = dc.check_round(b.rounds()[0])
        self.assertIn("IR,A,1 之後", " ".join(failed(res)))
        self.assertFalse([w for ok, w in res if ok and ("SIG,R" in w or "停在停車線前" in w)], res)

    def test_emergency_before_approach_not_used(self):
        """IR,A,1 之前就是 EMERGENCY：之後沒有再進入 EMERGENCY 時不可算出轉紅時間。"""
        b = Builder().scn(0, "SCN,trapped,start").rx(100, "STATE,EMERGENCY").rx(0, "SIG,R")
        b.tx(4000, "IR,A,1").rx(1000, "SIG,R").scn(2000, "SCN,trapped,abort")
        res = dc.check_round(b.rounds()[0])
        self.assertIn("IR,A,1 之後", " ".join(failed(res)))

    def test_red_too_late_fails(self):
        res = dc.check_round(trapped(Builder(), red_at_ms=4500).rounds()[0])
        self.assertIn("4.37", " ".join(failed(res)))


def button(b, press_after_a_ms=2000, sig_delay_ms=1):
    b.scn(0, "SCN,emergency_button,start").tx(4000, "IR,A,1").rx(5, "STATE,WARNING").lamps(4)
    b.rx(press_after_a_ms - 1005, "EVT,BUTTON,102000000").rx(0, "STATE,EMERGENCY").rx(sig_delay_ms, "SIG,R")
    b.rx(3000, "EVT,BUTTON_LONG,105000000").rx(0, "STATE,MONITOR").rx(0, "SIG,G").gate(20, 0, 90)
    b.tx(3000, "IR,E,1").rx(5, "STATE,CROSSING").tx(400, "IR,X,1").tx(2400, "IR,X,0")
    b.rx(5, "STATE,IDLE").gate(20, 90, 0).scn(1000, "SCN,emergency_button,end")
    return b


class TestButton(unittest.TestCase):
    def test_pass(self):
        res = dc.check_round(button(Builder()).rounds()[0])
        self.assertTrue(ok_all(res), failed(res))

    def test_no_button_fails(self):
        b = Builder().scn(0, "SCN,emergency_button,start").tx(4000, "IR,A,1").rx(5, "STATE,WARNING")
        b.rx(3000, "STATE,MONITOR").tx(3000, "IR,E,1").rx(5, "STATE,CROSSING").tx(400, "IR,X,1")
        b.rx(5, "STATE,IDLE").scn(1000, "SCN,emergency_button,end")
        self.assertIn("EVT,BUTTON", " ".join(failed(dc.check_round(b.rounds()[0]))))

    def test_slow_red_fails(self):
        res = dc.check_round(button(Builder(), sig_delay_ms=150).rounds()[0])
        self.assertIn("SIG,R", " ".join(failed(res)))


def tof_fault(b, gap_ms=560):
    b.scn(0, "SCN,tof_fault,start").tx(4000, "IR,A,1").rx(5, "STATE,WARNING").lamps(1)
    b.tx(10, "TOF,8190")
    b.tof_stop = b.t
    b.rx(gap_ms, "EVT,FAULT,100600000").rx(0, "STATE,FAILSAFE").rx(0, "SIG,R").lamps(2).gate(20, 0, 90)
    b.lamps(6).scn(3000, "SCN,tof_fault,end")
    return b


class TestGateHeldUntilExit(unittest.TestCase):
    """列車接近（IR,A,1）到完全離開（IR,X,0）之間柵欄不升起（R2.2：X 光束恢復才算離開）。"""

    def test_raise_after_exit_ok(self):
        res = dc.check_round(normal(Builder()).rounds()[0])
        self.assertTrue([w for ok, w in res if ok and "完全離開" in w], res)

    def test_raise_on_exit_blocked_fails(self):
        res = dc.check_round(normal_early_raise(Builder()).rounds()[0])
        self.assertIn("列車完全離開前升起", " ".join(failed(res)))

    def test_raise_without_exit_clear_fails(self):
        b = Builder().scn(0, "SCN,trapped,start").tx(4000, "IR,A,1").rx(5, "STATE,WARNING").lamps(6)
        b.rx(0, "STATE,MONITOR").gate(20, 0, 90).tx(2000, "IR,E,1").rx(5, "STATE,CROSSING")
        b.tx(400, "IR,X,1").rx(5, "STATE,IDLE").gate(20, 90, 0).scn(2000, "SCN,trapped,abort")
        self.assertIn("列車完全離開前升起", " ".join(failed(dc.check_round(b.rounds()[0]))))

    def test_button_release_while_approaching_raise_fails(self):
        """R4.5：列車接近中解除緊急狀態要回到 MONITOR（柵欄維持放下），不能升起。"""
        b = Builder().scn(0, "SCN,emergency_button,start").tx(4000, "IR,A,1").rx(5, "STATE,WARNING").lamps(4)
        b.rx(500, "EVT,BUTTON,101000000").rx(0, "STATE,EMERGENCY").rx(1, "SIG,R").gate(20, 0, 90)
        b.rx(3000, "EVT,BUTTON_LONG,104000000").rx(0, "STATE,IDLE").rx(0, "SIG,G").gate(20, 90, 0)
        b.tx(3000, "IR,E,1").tx(400, "IR,X,1").tx(2400, "IR,X,0").scn(1000, "SCN,emergency_button,end")
        self.assertIn("列車完全離開前升起", " ".join(failed(dc.check_round(b.rounds()[0]))))

    def test_tof_fault_gate_only_lowers_ok(self):
        res = dc.check_round(tof_fault(Builder()).rounds()[0])
        self.assertFalse([w for w in failed(res) if "完全離開" in w], res)
        self.assertIn("列車離開前柵欄沒有升起", [w for ok, w in res if ok], res)


class TestTofFault(unittest.TestCase):
    def test_pass(self):
        res = dc.check_round(tof_fault(Builder()).rounds()[0])
        self.assertTrue(ok_all(res), failed(res))

    def test_fault_too_late_fails(self):
        self.assertTrue(failed(dc.check_round(tof_fault(Builder(), gap_ms=900).rounds()[0])))

    def test_leaving_failsafe_fails(self):
        b = tof_fault(Builder())
        b.rows.insert(-1, f'{b.t},RX,"STATE,IDLE"')
        self.assertIn("FAILSAFE", " ".join(failed(dc.check_round(b.rounds()[0]))))


class TestMqtt(unittest.TestCase):
    MQ_HEAD = "t_host_us,topic,payload,type,state,t_ms"

    def mq(self, items):
        return dc.parse_mqtt([self.MQ_HEAD] + [f'1,crossing/event,"{{}}",{t},{s},{ms}' for t, s, ms in items])

    def test_all_matched(self):
        rs = normal(Builder()).rounds()
        mq = self.mq([("IR_APPROACH", "WARNING", 100000), ("TIMER", "MONITOR", 103000),
                      ("IR_ENTRY", "CROSSING", 106000), ("IR_EXIT", "IDLE", 106400)])
        res = dc.check_mqtt(rs, mq)
        self.assertTrue(ok_all(res), failed(res))

    def test_missing_reported(self):
        rs = normal(Builder()).rounds()
        res = dc.check_mqtt(rs, self.mq([("IR_APPROACH", "WARNING", 100000)]))
        self.assertIn("1/3", " ".join(w for _, w in res))
        self.assertTrue(failed(res))

    def test_status_rows_ignored(self):
        rows = dc.parse_mqtt([self.MQ_HEAD, '1,crossing/status,"{}",STATUS,IDLE,5'])
        self.assertEqual(rows, [])


class TestPrompt(unittest.TestCase):
    def test_button_prompts(self):
        self.assertIsNotNone(dc.prompt_for(None, "SCN", "SCN,emergency_button,start"))
        self.assertIn("按", dc.prompt_for("emergency_button", "TX", "IR,A,1"))
        self.assertIn("2 秒", dc.prompt_for("emergency_button", "RX", "STATE,EMERGENCY"))
        self.assertIn("放開", dc.prompt_for("emergency_button", "RX", "EVT,BUTTON_LONG,123"))

    def test_quiet_elsewhere(self):
        self.assertIsNone(dc.prompt_for("normal", "TX", "IR,A,1"))
        self.assertIsNone(dc.prompt_for("emergency_button", "TX", "TOF,8190"))
        self.assertIsNone(dc.prompt_for("emergency_button", "RX", "STATE,EMERGENCY,x"))


class TestPrompter(unittest.TestCase):
    """--follow：Pico 每秒重送 STATE，只在狀態改變時提示（12/19 情境 3「請按住 2 秒解除」唸了 9 次）。"""

    @staticmethod
    def run_lines(lines):
        p = dc.Prompter()
        return [m for m in (p.feed(k, l) for k, l in lines) if m]

    def test_resent_emergency_prompts_once(self):
        msgs = self.run_lines([("SCN", "SCN,emergency_button,start"), ("RX", "STATE,IDLE"),
                               ("TX", "IR,A,1"), ("RX", "STATE,WARNING"), ("RX", "STATE,MONITOR"),
                               ("RX", "STATE,EMERGENCY"), ("RX", "SIG,R"), ("RX", "LAMP,1,0"),   # 實際的重送夾著其他行
                               ("RX", "STATE,EMERGENCY"), ("RX", "SIG,R"), ("RX", "LAMP,0,1"), ("RX", "STATE,EMERGENCY"),
                               ("RX", "EVT,BUTTON_LONG,123"), ("RX", "STATE,MONITOR"), ("RX", "STATE,MONITOR")])
        self.assertEqual(len(msgs), 4, msgs)
        self.assertIn("2 秒", msgs[2])
        self.assertIn("放開", msgs[3])

    def test_reentering_emergency_prompts_again(self):
        msgs = self.run_lines([("SCN", "SCN,emergency_button,start"), ("RX", "STATE,EMERGENCY"),
                               ("RX", "STATE,MONITOR"), ("RX", "STATE,MONITOR"), ("RX", "STATE,EMERGENCY")])
        self.assertEqual(sum("2 秒" in m for m in msgs), 2, msgs)

    def test_resent_failsafe_prompts_once(self):
        msgs = self.run_lines([("SCN", "SCN,tof_fault,start")] + [("RX", "STATE,FAILSAFE")] * 5)
        self.assertEqual(sum("FAILSAFE" in m for m in msgs), 1, msgs)

    def test_new_round_resets(self):
        msgs = self.run_lines([("SCN", "SCN,emergency_button,start"), ("RX", "STATE,EMERGENCY"),
                               ("SCN", "SCN,emergency_button,end"), ("RX", "STATE,EMERGENCY"),
                               ("SCN", "SCN,emergency_button,start"), ("RX", "STATE,EMERGENCY")])
        self.assertEqual(sum("2 秒" in m for m in msgs), 2, msgs)


if __name__ == "__main__":
    unittest.main()

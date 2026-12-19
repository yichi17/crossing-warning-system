"""demo_check.py 的單元測試（只用標準函式庫）：python3 -m unittest tools/test_demo_check.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import demo_check as dc  # noqa: E402

MS = 1000


class Builder:
    """以毫秒為單位組出模擬器的 run CSV（t_host_us,kind,line）。"""

    def __init__(self):
        self.t = 1_000_000 * MS
        self.rows = ["t_host_us,kind,line"]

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
        return dc.split_rounds(dc.parse_run(self.rows))


def normal(b, warn_ms=3000):
    b.scn(0, "SCN,normal,start").tx(4000, "IR,A,1")
    b.rx(5, "EVT,IR_APPROACH,100000000").rx(0, "STATE,WARNING").rx(0, "LAMP,1,0").lamps(5)
    b.rx(warn_ms - 2500, "STATE,MONITOR").gate(20, 0, 90).tx(2000, "IR,E,1").rx(5, "EVT,IR_ENTRY,106000000")
    b.rx(0, "STATE,CROSSING").tx(300, "IR,A,0").tx(100, "IR,X,1").rx(5, "EVT,IR_EXIT,106400000")
    b.rx(0, "STATE,IDLE").rx(0, "LAMP,0,0").gate(20, 90, 0).rx(0, "SIG,G")
    b.tx(1000, "IR,E,0").tx(500, "IR,X,0").scn(2000, "SCN,normal,end")
    return b


def ok_all(results):
    return all(ok for ok, _ in results)


def failed(results):
    return [w for ok, w in results if not ok]


class TestParse(unittest.TestCase):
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
    b.tx(400, "IR,X,1").rx(5, "STATE,IDLE").gate(20, 90, 0).scn(2000, "SCN,trapped,end")
    return b


class TestTrapped(unittest.TestCase):
    def test_pass_and_reports_red_time(self):
        res = dc.check_round(trapped(Builder()).rounds()[0])
        self.assertTrue(ok_all(res), failed(res))
        self.assertTrue(any("4.25" in w for _, w in res), res)

    def test_train_entered_while_red_fails(self):
        res = dc.check_round(trapped(Builder(), enter_while_red=True).rounds()[0])
        self.assertIn("停在停車線前", " ".join(failed(res)))

    def test_red_too_late_fails(self):
        res = dc.check_round(trapped(Builder(), red_at_ms=4500).rounds()[0])
        self.assertIn("4.37", " ".join(failed(res)))


def button(b, press_after_a_ms=2000, sig_delay_ms=1):
    b.scn(0, "SCN,emergency_button,start").tx(4000, "IR,A,1").rx(5, "STATE,WARNING").lamps(4)
    b.rx(press_after_a_ms - 1005, "EVT,BUTTON,102000000").rx(0, "STATE,EMERGENCY").rx(sig_delay_ms, "SIG,R")
    b.rx(3000, "EVT,BUTTON_LONG,105000000").rx(0, "STATE,MONITOR").rx(0, "SIG,G").gate(20, 0, 90)
    b.tx(3000, "IR,E,1").rx(5, "STATE,CROSSING").tx(400, "IR,X,1").rx(5, "STATE,IDLE").gate(20, 90, 0)
    b.scn(1000, "SCN,emergency_button,end")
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
    b.rx(gap_ms, "EVT,FAULT,100600000").rx(0, "STATE,FAILSAFE").rx(0, "SIG,R").lamps(2).gate(20, 0, 90)
    b.lamps(6).scn(3000, "SCN,tof_fault,end")
    return b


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


if __name__ == "__main__":
    unittest.main()

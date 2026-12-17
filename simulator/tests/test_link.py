import csv
import time

import pytest

import config
from fake_pico import FakePico
from link import TX_SPEC, LineReader, Link, LoopbackTransport, Parsed, decode, parse
from logger import Logger


# ---------------------------------------------------------------- LineReader

def test_half_line_is_held_until_newline():
    r = LineReader()
    assert r.feed(b"GATE,") == []
    assert r.feed(b"9") == []
    assert r.feed(b"0\n") == [b"GATE,90"]


def test_multiple_lines_in_one_chunk():
    r = LineReader()
    assert r.feed(b"GATE,90\nSIG,R\nLAMP,1") == [b"GATE,90", b"SIG,R"]
    assert r.feed(b",0\n") == [b"LAMP,1,0"]


def test_crlf_is_stripped():
    r = LineReader()
    lines = r.feed(b"STATE,IDLE\r\nSIG,G\r\n")
    assert [decode(x) for x in lines] == ["STATE,IDLE", "SIG,G"]
    assert parse(decode(lines[0])) == Parsed("STATE", ("IDLE",))


def test_garbage_overflow_is_cleared():
    r = LineReader(max_buf=256)
    assert r.feed(b"x" * 300) == []
    # buffer 已清空：下一行完整收到，不會被前面的垃圾污染
    assert r.feed(b"\nGATE,0\n") == [b"", b"GATE,0"]


def test_garbage_bytes_decode_and_drop():
    r = LineReader()
    (line,) = r.feed(b"\xff\xfe\x00GA\x80TE\n")
    text = decode(line)
    assert "�" in text
    assert parse(text) is None


def test_read_lines_from_transport():
    a, b = LoopbackTransport.pair(host_timeout=0.01, pico_timeout=0.01)
    a.open(); b.open()
    b.write(b"SIG,G\r\nGA")
    r = LineReader()
    t_us, lines = r.read_lines(a)
    assert lines == [b"SIG,G\r"] and t_us > 0
    assert r.read_lines(a)[1] == []          # 半行保留


# ---------------------------------------------------------------- parse

@pytest.mark.parametrize("line,expected", [
    ("STATE,WARNING", Parsed("STATE", ("WARNING",))),
    ("GATE,90", Parsed("GATE", (90,))),
    ("LAMP,1,0", Parsed("LAMP", (1, 0))),
    ("SIG,OFF", Parsed("SIG", ("OFF",))),
    ("EVT,WARNING,123456", Parsed("EVT", ("WARNING", 123456))),
])
def test_parse_ok(line, expected):
    assert parse(line) == expected


def test_parse_unknown_kind():
    assert parse("HELLO,1") is None
    assert parse("dbg: tick") is None
    assert parse("") is None


def test_parse_wrong_field_count():
    assert parse("GATE") is None
    assert parse("GATE,90,1") is None
    assert parse("LAMP,1") is None
    assert parse("PONG") is None
    assert parse("PONG,1,2,3") is None


def test_parse_conversion_failure():
    assert parse("GATE,abc") is None
    assert parse("GATE,") is None
    assert parse("LAMP,2,0") is None           # 不是 0/1
    assert parse("STATE,SLEEPING") is None     # 不在允許清單
    assert parse("SIG,Y") is None
    assert parse("EVT,,5") is None


def test_pong_both_formats():
    assert parse("PONG,7") == Parsed("PONG", (7,))
    assert parse("PONG,7,123456789") == Parsed("PONG", (7, 123456789))


def test_tx_spec():
    assert parse("IR,A,1", TX_SPEC) == Parsed("IR", ("A", 1))
    assert parse("IR,Q,1", TX_SPEC) is None
    assert parse("TOF,8190", TX_SPEC) == Parsed("TOF", (8190,))
    assert parse("GATE,90", TX_SPEC) is None


# ---------------------------------------------------------------- Link + FakePico

def _rows(path):
    return list(csv.DictReader(open(path, newline="", encoding="ascii")))


@pytest.fixture
def rig(tmp_path):
    logger = Logger(tmp_path / "run.csv")
    host, pico = LoopbackTransport.pair()
    fake = FakePico(pico)
    tof = {"mm": config.TOF_MAX}
    link = Link(host, logger, tof_source=lambda: tof["mm"])
    fake.start()
    link.start()
    yield link, tof, logger
    link.stop()
    fake.stop()
    logger.close()


def _wait_for(link, pred, timeout):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        try:
            m = link.rx_queue.get(timeout=0.05)
        except Exception:
            continue
        if pred(m):
            return m
    return None


def test_send_when_disconnected_logs_txdrop(tmp_path):
    logger = Logger(tmp_path / "x.csv")
    host, _ = LoopbackTransport.pair()
    link = Link(host, logger)
    assert link.send("IR,A,1") is None
    logger.close()
    assert [(r["kind"], r["line"]) for r in _rows(tmp_path / "x.csv")] == [("TXDROP", "IR,A,1")]


def test_ping_rtt_and_offset(rig):
    link, _, _ = rig
    assert _wait_for(link, lambda m: m.kind == "PONG", 2.5)
    assert link.last_rtt_ms is not None and link.last_rtt_ms >= 0
    assert link.last_offset_us is not None


def test_warning_then_gate_down(rig):
    link, _, _ = rig
    _wait_for(link, lambda m: m.kind == "CONNECT", 1)
    link.send("IR,A,1")
    assert _wait_for(link, lambda m: m.kind == "STATE" and m.args == ("WARNING",), 1)
    assert _wait_for(link, lambda m: m.kind == "GATE" and m.args == (90,), 3)


def test_emergency_on_low_tof(rig):
    link, tof, _ = rig
    _wait_for(link, lambda m: m.kind == "CONNECT", 1)
    link.send("IR,A,1")
    tof["mm"] = 100
    assert _wait_for(link, lambda m: m.kind == "STATE" and m.args == ("EMERGENCY",), 2)
    assert _wait_for(link, lambda m: m.kind == "SIG" and m.args == ("R",), 1)


def test_failsafe_when_tof_silent(rig):
    link, tof, _ = rig
    time.sleep(0.3)
    tof["mm"] = None          # tof_source 回傳 None = 不送
    assert _wait_for(link, lambda m: m.kind == "STATE" and m.args == ("FAILSAFE",), 2)


def test_debug_text_is_dropped(rig):
    link, _, logger = rig
    deadline = time.perf_counter() + config.FAKE_DBG_PERIOD_S + 1.5
    while not link.drops and time.perf_counter() < deadline:
        time.sleep(0.05)
    assert "dbg: tick" in link.drops
    assert any(r["kind"] == "DROP" for r in _rows(logger.path))

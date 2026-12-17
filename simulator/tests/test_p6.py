"""P6：analyze_latency 與 mqtt_logger。"""
import csv
import sys
import time
from pathlib import Path

import paho.mqtt.publish as publish
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import config
from analyze_latency import analyze, clock_offsets, split_rounds, Row, to_host
from mini_broker import MiniBroker
from mqtt_logger import MqttCsvLogger, split_payload


# ---------------------------------------------------------------- analyze_latency

def _write_log(path: Path, rows: list[tuple[int, str, str]]) -> Path:
    with open(path, "w", newline="", encoding="ascii") as f:
        w = csv.writer(f)
        w.writerow(["t_host_us", "kind", "line"])
        w.writerows(rows)
    return path


THETA = 5_000_000      # Pico 時鐘比主機快 5 s


def _synthetic(tmp_path: Path) -> Path:
    ms = 1000
    rows = [
        (0, "CONNECT", "loopback"),
        (100 * ms, "TX", "PING,1"),
        (102 * ms, "RX", f"PONG,1,{101 * ms + THETA}"),
        (200 * ms, "SCN", "SCN,trapped,start"),
        (1000 * ms, "TX", "IR,A,1"),
        (1003 * ms, "RX", f"EVT,WARNING,{1002 * ms + THETA}"),
        (1004 * ms, "RX", "STATE,WARNING"),
        (2000 * ms, "TX", "TOF,8190"),
        (2050 * ms, "TX", "TOF,110"),            # 玩具車放入
        (2100 * ms, "TX", "TOF,112"),
        (2260 * ms, "RX", "STATE,EMERGENCY"),
        (2300 * ms, "TX", "PING,2"),
        (2304 * ms, "RX", "PONG,2"),             # 沒有 Pico 時間戳的格式也要接受
        (3000 * ms, "SCN", "SCN,trapped,end"),
        (4000 * ms, "SCN", "SCN,trapped,start"),
        (5000 * ms, "TX", "IR,A,1"),
        (5010 * ms, "RX", "STATE,WARNING"),
        (5500 * ms, "SCN", "SCN,trapped,abort"),
        (6000 * ms, "SCN", "SCN,normal,start"),
        (7000 * ms, "TX", "IR,A,1"),             # 沒有回應（超過等待上限）
        (7000 * ms + int(config.ANALYZE_MAX_WAIT_S * 1e6) + 1, "RX", "STATE,WARNING"),
        (20000 * ms, "SCN", "SCN,normal,end"),
    ]
    return _write_log(tmp_path / "run_test.csv", rows)


def test_analyze_three_metrics(tmp_path, capsys):
    s = analyze(_synthetic(tmp_path))
    assert s[("trapped", "warn")][1] == pytest.approx(4.0)       # 只計 end 的回合
    assert s[("trapped", "trap")][1] == pytest.approx(210.0)
    assert s[("trapped", "rtt")][0] == 1 and s[("trapped", "rtt")][1] == pytest.approx(4.0)
    assert s[("(all)", "rtt")][0] == 2
    assert ("normal", "warn") not in s                           # 超過等待上限不配對
    out = capsys.readouterr().out
    assert "abort" in out


def test_analyze_outputs_csv(tmp_path):
    analyze(_synthetic(tmp_path))
    rows = list(csv.DictReader(open(tmp_path / "run_test_latency.csv", encoding="ascii")))
    metrics = {(r["scenario"], r["round"], r["status"], r["metric"]) for r in rows}
    assert ("trapped", "1", "end", "trap") in metrics
    assert ("trapped", "2", "abort", "warn") in metrics
    ev = list(csv.DictReader(open(tmp_path / "run_test_events.csv", encoding="ascii")))
    assert ev[0]["name"] == "WARNING"
    # θ = t_pico - (t_send + t_recv)/2 = (101ms + THETA) - 101ms = THETA → EVT 換回主機 1002 ms
    assert float(ev[0]["t_host_est_us"]) == pytest.approx(1002_000)


def test_clock_offset_and_conversion():
    rows = [Row(100, "TX", "PING,1"), Row(300, "RX", f"PONG,1,{200 + THETA}")]
    (mid, th, rtt), = clock_offsets(rows)
    assert (mid, th, rtt) == (200, THETA, 200)
    assert to_host(1000 + THETA, [(mid, th, rtt)]) == 1000


def test_split_rounds_numbering():
    rows = [Row(1, "SCN", "SCN,a,start"), Row(2, "SCN", "SCN,a,end"),
            Row(3, "SCN", "SCN,a,start"), Row(4, "SCN", "SCN,b,start")]
    r = split_rounds(rows)
    assert [(x.scenario, x.index, x.status) for x in r] == [("a", 1, "end"), ("a", 2, "open"), ("b", 1, "open")]


# ---------------------------------------------------------------- mqtt_logger

def test_split_payload():
    assert split_payload('{"type":"evt","state":"WARNING","t_ms":1234}') == ["evt", "WARNING", "1234"]
    assert split_payload('{"state":"IDLE"}') == ["", "IDLE", ""]
    assert split_payload("hello") == ["", "", ""]
    assert split_payload("[1,2]") == ["", "", ""]


def _wait(pred, timeout):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


def test_mqtt_logger_end_to_end_and_reconnect(tmp_path):
    broker = MiniBroker()
    port = broker.start()
    lg = MqttCsvLogger("127.0.0.1", port, tmp_path / "mqtt.csv", verbose=False)
    lg.start()
    try:
        assert lg.subscribed.wait(5)
        publish.single("crossing/test", '{"type":"evt","state":"WARNING","t_ms":42}',
                       hostname="127.0.0.1", port=port)
        publish.single("other/topic", "ignored", hostname="127.0.0.1", port=port)
        publish.single("crossing/raw", "hello", hostname="127.0.0.1", port=port)
        assert _wait(lambda: lg.count == 2, 3)

        broker.stop()                                     # broker 停機
        assert _wait(lambda: not lg.connected.is_set(), 3)
        time.sleep(0.5)
        broker = MiniBroker(port)
        broker.start()                                    # 重新開機，同一個 port
        assert lg.subscribed.wait(config.MQTT_RECONNECT_MAX_S)
        publish.single("crossing/after", "back", hostname="127.0.0.1", port=port)
        assert _wait(lambda: lg.count == 3, 3)
    finally:
        lg.stop()
        broker.stop()
    rows = list(csv.DictReader(open(tmp_path / "mqtt.csv", encoding="utf-8")))
    assert [r["topic"] for r in rows] == ["crossing/test", "crossing/raw", "crossing/after"]
    assert (rows[0]["type"], rows[0]["state"], rows[0]["t_ms"]) == ("evt", "WARNING", "42")
    assert rows[1]["payload"] == "hello" and rows[1]["state"] == ""
    assert all(int(r["t_host_us"]) > 0 for r in rows)


def test_mqtt_logger_waits_for_broker_at_startup(tmp_path):
    """啟動時 broker 還沒開：持續重試，broker 開了就連上。"""
    probe = MiniBroker()
    port = probe.start()
    probe.stop()                                          # 取得一個空的 port
    lg = MqttCsvLogger("127.0.0.1", port, tmp_path / "m.csv", verbose=False)
    lg.start()
    try:
        time.sleep(1.5)
        assert not lg.connected.is_set()
        broker = MiniBroker(port)
        broker.start()
        assert lg.subscribed.wait(config.MQTT_RECONNECT_MAX_S)
    finally:
        lg.stop()
        broker.stop()

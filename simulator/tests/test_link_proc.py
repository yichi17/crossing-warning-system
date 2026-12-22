"""ProcessLink：序列埠連線（TX／RX／重連／紀錄）在獨立子行程執行，不受主行程 GIL 影響。

背景：pygame 的 event.get／draw 會長時間佔住 GIL（視窗被啟用時 0.27～0.38 s），
同一行程的 TX 執行緒送不出 TOF；間隔超過 500 ms 時 Pico 判定 ToF 逾時並進入 FAILSAFE。
"""
import csv
import os
import select
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

import config
from fake_pico import FakePico
from link import Link, LoopbackTransport, Transport
from link_proc import ProcessLink, RemoteLogger, TransportSpec
from logger import Logger, now_us

SIM_DIR = Path(__file__).resolve().parent.parent


def _rows(path):
    with open(path, newline="", encoding="ascii") as f:
        return list(csv.DictReader(f))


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


def _tof_times(path, t_from=None, t_to=None):
    ts = [int(r["t_host_us"]) for r in _rows(path) if r["kind"] == "TX" and r["line"].startswith("TOF,")]
    return [t for t in ts if (t_from is None or t >= t_from) and (t_to is None or t <= t_to)]


def _max_gap_s(ts):
    return max((b - a for a, b in zip(ts, ts[1:])), default=float("inf")) / 1e6


def _hold_gil(seconds):
    """模擬 pygame 長時間佔住 GIL：拉長切換間隔後在主執行緒忙迴圈。"""
    old = sys.getswitchinterval()
    sys.setswitchinterval(seconds + 1)
    try:
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            pass
    finally:
        sys.setswitchinterval(old)


@pytest.fixture
def plink(tmp_path):
    tof = {"mm": config.TOF_MAX}
    lk = ProcessLink(TransportSpec("fake", None), tmp_path / "run.csv", tof_source=lambda: tof["mm"])
    lk.start()
    yield lk, tof, tmp_path / "run.csv"
    lk.stop()


def _pump_tof(lk, seconds):
    """主迴圈的替身：每 16 ms 呼叫 publish_tof，同時取出 rx_queue（讓狀態更新）。"""
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        lk.publish_tof()
        while not lk.rx_queue.empty():
            lk.rx_queue.get_nowait()
        time.sleep(0.016)


# ---------------------------------------------------------------- P1 介面

def test_p1_interface_matches_link(plink):
    lk, _, path = plink
    for attr in ("connected", "tx_count", "rx_count", "drop_count", "drops", "last_error",
                 "connect_attempts", "last_rtt_ms", "last_offset_us", "port_name", "tof_source"):
        assert hasattr(lk, attr), attr
    for meth in ("start", "stop", "send", "publish_tof"):
        assert callable(getattr(lk, meth)), meth
    for meth in ("empty", "get_nowait", "get"):
        assert callable(getattr(lk.rx_queue, meth)), meth
    assert isinstance(lk.logger, RemoteLogger) and Path(lk.logger.path) == path
    assert callable(getattr(Link, "publish_tof", None)), "執行緒版 Link 也要有 publish_tof（不做事）"


# ---------------------------------------------------------------- P2 端對端

def test_p2_fake_end_to_end(plink):
    lk, _, _ = plink
    lk.publish_tof()
    assert _wait_for(lk, lambda m: m.kind == "CONNECT", 3)
    lk.send("IR,A,1")
    assert _wait_for(lk, lambda m: m.kind == "STATE" and m.args == ("WARNING",), 2)
    assert _wait_for(lk, lambda m: m.kind == "GATE" and m.args == (90,), 4)
    assert _wait_for(lk, lambda m: m.kind == "PONG", 2.5)
    _pump_tof(lk, 0.5)
    assert lk.connected is True
    assert lk.last_rtt_ms is not None and lk.last_rtt_ms >= 0
    assert lk.tx_count > 0 and lk.rx_count > 0
    assert lk.port_name == "loopback"


# ---------------------------------------------------------------- P3 TOF 來自共享值

def test_p3_tof_from_published_value(plink):
    lk, tof, path = plink
    tof["mm"] = 100
    _pump_tof(lk, 1.0)
    assert any(r["kind"] == "TX" and r["line"] == "TOF,100" for r in _rows(path))
    tof["mm"] = None                      # tof_silent
    _pump_tof(lk, 0.2)
    t_silent = now_us()
    _pump_tof(lk, 0.5)
    assert _tof_times(path, t_from=t_silent) == []


# ---------------------------------------------------------------- P4 GIL 卡住時不停頓

def test_p4_tof_keeps_flowing_while_main_holds_gil(plink):
    lk, _, path = plink
    _pump_tof(lk, 1.0)                    # 等連線穩定
    t0 = now_us()
    _hold_gil(1.0)
    t1 = now_us()
    _pump_tof(lk, 0.2)
    ts = _tof_times(path, t0 - 100_000, t1 + 100_000)
    assert len(ts) >= 15, ts
    assert _max_gap_s(ts) < 0.15


def test_p4c_threaded_link_stalls_under_same_condition(tmp_path):
    """對照組：同樣條件下執行緒版 Link 確實會停頓，證明 P4 的條件有效。"""
    logger = Logger(tmp_path / "t.csv")
    host, pico = LoopbackTransport.pair()
    fake = FakePico(pico)
    lk = Link(host, logger, tof_source=lambda: config.TOF_MAX)
    fake.start(); lk.start()
    try:
        time.sleep(0.5)
        t0 = now_us()
        _hold_gil(1.0)
        t1 = now_us()
        time.sleep(0.2)
    finally:
        lk.stop(); fake.stop(); logger.close()
    assert _max_gap_s(_tof_times(tmp_path / "t.csv", t0 - 100_000, t1 + 100_000)) > 0.5


# ---------------------------------------------------------------- P5 RemoteLogger

def test_p5_remote_logger_keeps_main_side_timestamp(plink):
    lk, _, path = plink
    _pump_tof(lk, 0.5)
    t_call = now_us()
    lk.logger.log("SCN", "SCN,test,start")
    _pump_tof(lk, 0.3)
    lk.stop()
    scn = [r for r in _rows(path) if r["kind"] == "SCN"]
    assert [r["line"] for r in scn] == ["SCN,test,start"]
    assert t_call <= int(scn[0]["t_host_us"]) <= t_call + 5_000


def test_p5_remote_logger_default_timestamp_is_call_time(tmp_path):
    lk = ProcessLink(TransportSpec("fake", None), tmp_path / "r.csv")
    t_call = now_us()
    lk.logger.log("SCN", "SCN,early,start")        # start 之前就記錄也不能遺失
    time.sleep(0.3)
    lk.start()
    time.sleep(0.5)
    lk.stop()
    scn = [r for r in _rows(tmp_path / "r.csv") if r["kind"] == "SCN"]
    assert len(scn) == 1 and int(scn[0]["t_host_us"]) - t_call < 5_000


# ---------------------------------------------------------------- P6 stop

def test_p6_stop_ends_child_and_flushes(plink):
    lk, _, path = plink
    _pump_tof(lk, 0.5)
    lk.send("IR,A,1")
    t = time.perf_counter()
    lk.stop()
    assert time.perf_counter() - t < 3
    assert lk.proc.exitcode is not None
    assert any(r["kind"] == "TX" and r["line"] == "IR,A,1" for r in _rows(path))
    assert lk.connected is False


# ---------------------------------------------------------------- P7 主行程被強制結束

def test_p7_child_exits_when_parent_killed(tmp_path):
    pid_file = tmp_path / "child.pid"
    script = textwrap.dedent(f"""
        import os, sys, time
        sys.path.insert(0, {str(SIM_DIR)!r})
        from link_proc import ProcessLink, TransportSpec
        if __name__ == "__main__":
            lk = ProcessLink(TransportSpec("fake", None), {str(tmp_path / "p.csv")!r})
            lk.start()
            time.sleep(1.0)
            open({str(pid_file)!r}, "w").write(str(lk.proc.pid))
            os._exit(0)          # 不呼叫 stop：模擬被 SIGALRM／SIGKILL 結束
    """)
    (tmp_path / "parent.py").write_text(script)
    subprocess.run([sys.executable, str(tmp_path / "parent.py")], timeout=30, check=True)
    pid = int(pid_file.read_text())
    end = time.perf_counter() + 3
    while time.perf_counter() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    os.kill(pid, 9)
    pytest.fail("主行程結束後子行程仍在執行")


# ---------------------------------------------------------------- P8 子行程意外死亡

def test_p8_child_death_is_reported(plink):
    lk, _, _ = plink
    _pump_tof(lk, 1.0)
    assert lk.connected
    lk.proc.kill()
    lk.proc.join(2)
    _pump_tof(lk, 0.5)
    assert lk.connected is False
    assert "link process exited" in (lk.last_error or "")


# ---------------------------------------------------------------- P9 實際的序列埠路徑（pty）

class _PtyTransport(Transport):
    name = "pty-master"

    def __init__(self, fd):
        self.fd, self._open = fd, False

    def open(self):
        self._open = True

    def close(self):
        self._open = False

    def read(self, n):
        if not self._open:
            raise OSError("closed")
        r, _, _ = select.select([self.fd], [], [], config.FAKE_TICK_S)
        return os.read(self.fd, max(n, 1)) if r else b""

    def write(self, data):
        os.write(self.fd, data)

    def in_waiting(self):
        return 0


@pytest.mark.skipif(not hasattr(os, "openpty"), reason="Windows 沒有 pty")
def test_p9_serial_transport_in_child(tmp_path):
    import tty
    master, slave = os.openpty()
    tty.setraw(slave)
    fake = FakePico(_PtyTransport(master))
    fake.transport.open()
    fake.start()
    lk = ProcessLink(TransportSpec("serial", os.ttyname(slave)), tmp_path / "s.csv",
                     tof_source=lambda: config.TOF_MAX)
    lk.start()
    try:
        assert _wait_for(lk, lambda m: m.kind == "CONNECT", 5)
        lk.send("IR,A,1")
        assert _wait_for(lk, lambda m: m.kind == "STATE" and m.args == ("WARNING",), 3)
        _pump_tof(lk, 0.3)
        assert lk.port_name == os.ttyname(slave)
    finally:
        lk.stop(); fake.stop()
        os.close(slave); os.close(master)

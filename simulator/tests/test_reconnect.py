"""VID 尋找、SerialTransport、斷線重連、重連後重送 IR。"""
import csv
import queue
import time
from types import SimpleNamespace

import pytest

import config
import link as link_mod
from fake_pico import FakePico
from link import Link, LoopbackTransport, Msg, SerialTransport, find_pico_port
from logger import Logger


def _port(device, vid, pid):
    return SimpleNamespace(device=device, vid=vid, pid=pid)


# ---------------------------------------------------------------- VID 尋找

def test_find_pico_port_by_vid():
    ports = [_port("COM1", None, None), _port("COM7", 0x2E8A, 0x000A), _port("COM3", 0x1234, 1)]
    assert find_pico_port(ports=ports) == "COM7"


def test_find_pico_port_none():
    assert find_pico_port(ports=[_port("COM1", None, None)]) is None
    assert find_pico_port(ports=[]) is None


def test_find_pico_prefers_stdio_pid_over_debugprobe():
    ports = [_port("COM4", 0x2E8A, 0x000C), _port("COM9", 0x2E8A, 0x000A)]
    assert find_pico_port(ports=ports) == "COM9"


def test_serial_transport_open_without_pico_raises_oserror(monkeypatch):
    monkeypatch.setattr(link_mod.list_ports, "comports", lambda: [])
    t = SerialTransport()
    with pytest.raises(OSError):
        t.open()
    with pytest.raises(OSError):        # 未開啟時讀寫也是 OSError（SerialException）
        t.read(1)
    assert t.name == "auto"


# ---------------------------------------------------------------- 斷線重連

class PluggableTransport(LoopbackTransport):
    """可模擬 USB 拔插的 loopback：拔除時 open 失敗、read/write 丟 OSError。"""
    name = "fake-usb"

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.plugged = True
        self.open_calls = 0

    def open(self):
        self.open_calls += 1
        if not self.plugged:
            raise OSError("not plugged")
        super().open()

    def read(self, n):
        if not self.plugged:
            raise OSError("device removed")
        return super().read(n)

    def write(self, data):
        if not self.plugged:
            raise OSError("device removed")
        super().write(data)


@pytest.fixture
def usb(tmp_path):
    h2p, p2h = link_mod._Pipe(), link_mod._Pipe()
    host = PluggableTransport(p2h, h2p, config.SERIAL_TIMEOUT_S)
    pico = LoopbackTransport(h2p, p2h, config.FAKE_TICK_S)
    logger = Logger(tmp_path / "run.csv")
    fake = FakePico(pico)
    lk = Link(host, logger, tof_source=lambda: config.TOF_MAX)
    fake.start()
    lk.start()
    yield host, lk, logger
    lk.stop()
    fake.stop()
    logger.close()


def _wait(lk, kind, timeout):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        try:
            m = lk.rx_queue.get(timeout=0.05)
        except queue.Empty:
            continue
        if m.kind == kind:
            return m
    return None


def test_no_device_keeps_retrying(tmp_path, monkeypatch):
    monkeypatch.setattr(link_mod.list_ports, "comports", lambda: [])
    logger = Logger(tmp_path / "x.csv")
    lk = Link(SerialTransport(), logger, tof_source=lambda: config.TOF_MAX)
    lk.start()
    time.sleep(1.3)
    assert lk.connect_attempts >= 2 and not lk.connected and "no device" in lk.last_error
    lk.stop()
    logger.close()
    kinds = {r["kind"] for r in csv.DictReader(open(tmp_path / "x.csv", encoding="ascii"))}
    assert kinds == {"TXDROP"}          # TOF/PING 未連線時只記 TXDROP，不當機


def test_unplug_and_replug(usb):
    host, lk, logger = usb
    assert _wait(lk, "CONNECT", 1)
    assert _wait(lk, "PONG", 2)
    host.plugged = False
    assert _wait(lk, "DISCONNECT", 1)
    assert not lk.connected
    n = host.open_calls
    time.sleep(1.2)
    assert host.open_calls - n >= 2         # 每 0.5 s 重試
    assert lk.send("IR,A,1") is None        # 斷線中送出 → TXDROP
    host.plugged = True
    assert _wait(lk, "CONNECT", 1.5)
    assert _wait(lk, "PONG", 2.5)           # 恢復通訊
    rows = [(r["kind"], r["line"]) for r in csv.DictReader(open(logger.path, encoding="ascii"))]
    kinds = [k for k, _ in rows if k in ("CONNECT", "DISCONNECT")]
    assert kinds == ["CONNECT", "DISCONNECT", "CONNECT"]
    assert ("TXDROP", "IR,A,1") in rows


def test_alive_check_detects_silent_removal(usb, monkeypatch):
    """read 不丟例外、只回空（某些驅動）時，靠 alive() 偵測。"""
    host, lk, _ = usb
    assert _wait(lk, "CONNECT", 1)
    monkeypatch.setattr(host, "alive", lambda: False)
    assert _wait(lk, "DISCONNECT", config.ALIVE_CHECK_PERIOD_S + 1)


# ---------------------------------------------------------------- 重連後重送 IR

class StubLink:
    def __init__(self):
        self.rx_queue = queue.Queue()
        self.sent = []
        self.tof_source = None

    def send(self, text):
        self.sent.append(text)
        return 0

    def publish_tof(self):          # App.step 每幀呼叫（ProcessLink 介面）
        pass


def test_resend_blocked_ir_on_connect():
    from main import App
    from world import Train
    lk = StubLink()
    app = App(lk, logger=None)
    app.world.train = Train(x_head=config.BEAMS["E"] + 100)   # 遮斷 E（車尾未到 A 之後）
    app.step(0)
    first = list(lk.sent)
    assert "IR,E,1" in first
    lk.sent.clear()
    app.pico.gate = 90
    lk.rx_queue.put(Msg("DISCONNECT", (), 0))
    lk.rx_queue.put(Msg("CONNECT", (), 0))
    app.step(0)
    assert app.pico.gate is None                       # pico_view 重設為 UNKNOWN
    assert sorted(lk.sent) == sorted(f"IR,{b},1" for b, v in app.irs.state.items() if v)
    assert "IR,E,1" in lk.sent


def test_resend_respects_ir_stuck():
    from main import App
    from world import Train
    lk = StubLink()
    app = App(lk, logger=None)
    app.world.train = Train(x_head=config.BEAMS["A"] + 10)
    app.step(0)
    app.toggle_ir_stuck_a()            # A 實際遮斷，但故障回報 0
    lk.sent.clear()
    lk.rx_queue.put(Msg("CONNECT", (), 0))
    app.step(0)
    assert "IR,A,1" not in lk.sent

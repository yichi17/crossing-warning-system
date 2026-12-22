"""序列埠連線：Transport 抽象、LineReader、parse、Link（TX/RX 執行緒）。

協定以 docs/protocol.md 為唯一依據。上層只透過 Link 收發，不知道接的是哪種 Transport。
"""
import queue
import threading
import time
from collections import deque, namedtuple

import serial
from serial.tools import list_ports

import config
from logger import now_us

# ---------------------------------------------------------------- parse

STATES = ("IDLE", "WARNING", "MONITOR", "EMERGENCY", "CROSSING", "FAILSAFE")
SIGS = ("R", "G", "OFF")
BEAM_IDS = ("A", "E", "X")


class Opt:
    """選擇性欄位（只能放在尾端）。"""
    def __init__(self, conv):
        self.conv = conv


def _one_of(*allowed):
    def conv(s: str) -> str:
        if s not in allowed:
            raise ValueError(s)
        return s
    return conv


def _bit(s: str) -> int:
    v = int(s)
    if v not in (0, 1):
        raise ValueError(s)
    return v


def _name(s: str) -> str:
    if not s:
        raise ValueError("empty")
    return s


# Pico → 模擬器
RX_SPEC = {
    "STATE": [_one_of(*STATES)],
    "GATE": [int],
    "LAMP": [_bit, _bit],
    "SIG": [_one_of(*SIGS)],
    "EVT": [_name, int],
    "PONG": [int, Opt(int)],       # PONG,<seq> 或 PONG,<seq>,<t_pico_us>
}

# 模擬器 → Pico（供 fake_pico 使用）
TX_SPEC = {
    "IR": [_one_of(*BEAM_IDS), _bit],
    "TOF": [int],
    "PING": [int],
}

Parsed = namedtuple("Parsed", "kind args")
Msg = namedtuple("Msg", "kind args t_us")   # 放入 rx_queue；kind 也可能是 CONNECT / DISCONNECT


def decode(raw: bytes) -> str:
    return raw.decode("ascii", errors="replace").strip()


def parse(line: str, spec: dict = RX_SPEC) -> Parsed | None:
    """類型不認識、欄位數不符、轉型失敗（含不在允許清單）皆回傳 None。"""
    kind, *fields = line.split(",")
    convs = spec.get(kind)
    if convs is None:
        return None
    required = sum(1 for c in convs if not isinstance(c, Opt))
    if not required <= len(fields) <= len(convs):
        return None
    try:
        args = tuple((c.conv if isinstance(c, Opt) else c)(f) for c, f in zip(convs, fields))
    except ValueError:
        return None
    return Parsed(kind, args)


# ---------------------------------------------------------------- LineReader

class LineReader:
    """累積 bytes、以 \\n 切出完整行。buffer 超過上限仍未見換行則清空。"""

    def __init__(self, max_buf: int = config.LINE_BUF_MAX):
        self._buf = bytearray()
        self._max = max_buf

    def reset(self) -> None:
        self._buf.clear()

    def feed(self, data: bytes) -> list[bytes]:
        self._buf += data
        *lines, rest = self._buf.split(b"\n")
        self._buf = bytearray(rest)
        if len(self._buf) > self._max:
            self._buf.clear()
        return [bytes(x) for x in lines]

    def read_lines(self, transport: "Transport") -> tuple[int, list[bytes]]:
        """從 transport 讀一次（阻塞至多其 timeout），回傳 (收到當下的 t_us, 完整行)。"""
        data = transport.read(transport.in_waiting() or 1)
        t_us = now_us()
        return t_us, (self.feed(data) if data else [])


# ---------------------------------------------------------------- Transport

class Transport:
    """read 阻塞至多 timeout，回傳可能為空。斷線時 read/write 丟 OSError（含 SerialException）。"""
    name = "?"

    def open(self) -> None: ...
    def close(self) -> None: ...
    def read(self, n: int) -> bytes: ...
    def write(self, data: bytes) -> None: ...
    def in_waiting(self) -> int: ...

    def alive(self) -> bool:
        """連線中定期呼叫的備援檢查；回傳 False 視為斷線。"""
        return True


def find_pico_port(vid: int = config.PICO_VID, ports=None) -> str | None:
    """依 USB VID 找 Pico 的 COM port；同 VID 多個時優先 stdio_usb 的 PID。"""
    if ports is None:
        ports = list_ports.comports()
    cands = [p for p in ports if p.vid == vid]
    cands.sort(key=lambda p: (p.pid != config.PICO_PID_STDIO, p.device))
    return cands[0].device if cands else None


class SerialTransport(Transport):
    """包裝 pyserial。port 為 None 時每次 open 都依 VID 重新尋找（重新插拔後 COM 編號可能改變）。"""

    def __init__(self, port: str | None = None):
        self._port_override = port
        self._ser: serial.Serial | None = None
        self.name = port or "auto"

    def open(self) -> None:
        port = self._port_override or find_pico_port()
        if port is None:
            raise OSError(f"no device with VID {config.PICO_VID:#06x}")
        self._ser = serial.Serial(port, config.SERIAL_BAUD,
                                  timeout=config.SERIAL_TIMEOUT_S,
                                  write_timeout=config.SERIAL_WRITE_TIMEOUT_S)
        self.name = port

    def close(self) -> None:
        ser, self._ser = self._ser, None
        if ser is not None:
            try:
                ser.close()
            except (OSError, serial.SerialException):
                pass

    def _s(self) -> serial.Serial:
        if self._ser is None:
            raise serial.SerialException("port not open")
        return self._ser

    def read(self, n: int) -> bytes:
        return self._s().read(n)

    def write(self, data: bytes) -> None:
        self._s().write(data)

    def in_waiting(self) -> int:
        return self._s().in_waiting

    def alive(self) -> bool:
        # 有些驅動拔除後 read 只回空而不丟例外：確認 port 仍在系統清單中
        return self._ser is not None and any(p.device == self.name for p in list_ports.comports())


class _Pipe:
    def __init__(self):
        self.buf = bytearray()
        self.cond = threading.Condition()


class LoopbackTransport(Transport):
    """行程內連線，一端給 Link，另一端給 FakePico。"""
    name = "loopback"

    def __init__(self, rx: _Pipe, tx: _Pipe, timeout: float):
        self._rx, self._tx, self._timeout = rx, tx, timeout
        self._open = False

    @classmethod
    def pair(cls, host_timeout: float = config.SERIAL_TIMEOUT_S,
             pico_timeout: float = config.FAKE_TICK_S):
        h2p, p2h = _Pipe(), _Pipe()
        return cls(p2h, h2p, host_timeout), cls(h2p, p2h, pico_timeout)

    def open(self) -> None:
        self._open = True

    def close(self) -> None:
        self._open = False
        with self._rx.cond:
            self._rx.cond.notify_all()

    def _check(self) -> None:
        if not self._open:
            raise OSError("loopback closed")

    def read(self, n: int) -> bytes:
        self._check()
        with self._rx.cond:
            if not self._rx.buf:
                self._rx.cond.wait(self._timeout)
            self._check()
            data = bytes(self._rx.buf[:n])
            del self._rx.buf[:n]
        return data

    def write(self, data: bytes) -> None:
        self._check()
        with self._tx.cond:
            self._tx.buf += data
            self._tx.cond.notify_all()

    def in_waiting(self) -> int:
        with self._rx.cond:
            return len(self._rx.buf)


# ---------------------------------------------------------------- Link

class Link:
    """TX 執行緒：每 TOF_PERIOD_S 送 TOF、每 PING_PERIOD_S 送 PING（deadline 排程，不補送）。
    RX 執行緒：讀行、打時間戳、寫紀錄、解析後放入 rx_queue；負責斷線偵測與重連。

    tof_source: TX 執行緒呼叫的函式，回傳要送的 mm 整數，或 None 表示這次不送。
    """

    def __init__(self, transport: Transport, logger, tof_source=None):
        self.transport = transport
        self.logger = logger
        self.tof_source = tof_source or (lambda: None)
        self.tx_lock = threading.Lock()
        self.connected = False
        self.rx_queue: queue.Queue[Msg] = queue.Queue()
        self.drops: deque[str] = deque(maxlen=config.DROP_SHOW_N)
        self.tx_count = 0
        self.rx_count = 0
        self.drop_count = 0
        self.last_error: str | None = None            # 最近一次連線失敗 / 斷線原因（畫面顯示）
        self.connect_attempts = 0                     # 連線失敗次數（畫面顯示「持續重試」）
        self.last_rtt_ms: float | None = None
        self.last_offset_us: float | None = None     # θ = t_pico - (t_send + t_recv)/2
        self._ping_seq = 0
        self._pending_pings: dict[int, int] = {}      # seq -> t_send_us
        self._reader = LineReader()
        self._stop = threading.Event()
        self._rx_thread = threading.Thread(target=self._rx_loop, name="link-rx", daemon=True)
        self._tx_thread = threading.Thread(target=self._tx_loop, name="link-tx", daemon=True)

    @property
    def port_name(self) -> str:
        return self.transport.name

    def start(self) -> None:
        self._rx_thread.start()
        self._tx_thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._tx_thread.join(timeout=1)
        self._rx_thread.join(timeout=1)
        with self.tx_lock:
            self.connected = False
            self.transport.close()

    def publish_tof(self) -> None:
        """執行緒版直接在 TX 執行緒呼叫 tof_source，不需要主迴圈發布（介面與 link_proc.ProcessLink 一致）。"""

    # ---- TX ----

    def send(self, text: str) -> int | None:
        """送一行。回傳送出時間戳 t_us；未送出回傳 None。"""
        with self.tx_lock:
            if not self.connected:
                self.logger.log("TXDROP", text)
                return None
            t_us = now_us()
            try:
                self.transport.write((text + "\n").encode("ascii"))
            except serial.SerialTimeoutException:
                self.logger.log("TXFAIL", text, t_us)
                return None
            except OSError:          # 斷線由 RX 執行緒處理
                self.logger.log("TXFAIL", text, t_us)
                return None
            self.logger.log("TX", text, t_us)
            self.tx_count += 1
            return t_us

    def _send_ping(self) -> None:
        self._ping_seq += 1
        seq = self._ping_seq
        t = self.send(f"PING,{seq}")
        if t is not None:
            self._pending_pings[seq] = t
            while len(self._pending_pings) > config.PING_PENDING_MAX:
                self._pending_pings.pop(next(iter(self._pending_pings)))

    def _tx_loop(self) -> None:
        T_tof, T_ping = config.TOF_PERIOD_S, config.PING_PERIOD_S
        next_tof = next_ping = time.perf_counter()
        while not self._stop.is_set():
            now = time.perf_counter()
            if now >= next_tof:
                v = self.tof_source()
                if v is not None:
                    self.send(f"TOF,{int(v)}")
                next_tof += T_tof
                if now - next_tof > T_tof:      # 落後超過一個週期：重新對齊，不補送
                    next_tof = now
            if now >= next_ping:
                self._send_ping()
                next_ping += T_ping
                if now - next_ping > T_ping:
                    next_ping = now
            d = min(next_tof, next_ping) - time.perf_counter()
            if d > 0:
                time.sleep(d)   # time.sleep 在 Windows 為高解析度計時器（3.11+）

    # ---- RX ----

    def _rx_loop(self) -> None:
        next_alive = 0.0
        while not self._stop.is_set():
            if not self.connected:
                if not self._try_connect():
                    self._stop.wait(config.RECONNECT_PERIOD_S)
                    continue
                next_alive = time.perf_counter() + config.ALIVE_CHECK_PERIOD_S
            try:
                t_us, lines = self._reader.read_lines(self.transport)
                if time.perf_counter() >= next_alive:
                    next_alive += config.ALIVE_CHECK_PERIOD_S
                    if not self.transport.alive():
                        raise OSError("port no longer exists")
            except OSError as e:     # SerialException 是 OSError 子類別
                if not self._stop.is_set():
                    self._on_disconnect(e)
                continue
            for raw in lines:
                self._handle_line(raw, t_us)

    def _try_connect(self) -> bool:
        try:
            self.transport.open()
        except (OSError, ValueError) as e:     # ValueError：pyserial 參數錯誤（如 port 名稱不合法）
            self.last_error = str(e)
            self.connect_attempts += 1
            return False
        self.last_error = None
        self._reader.reset()
        self._pending_pings.clear()
        with self.tx_lock:
            self.connected = True
        t = now_us()
        self.logger.log("CONNECT", self.port_name, t)
        self.rx_queue.put(Msg("CONNECT", (), t))
        return True

    def _on_disconnect(self, err: Exception | None = None) -> None:
        self.last_error = str(err) if err else None
        with self.tx_lock:
            self.connected = False
            try:
                self.transport.close()
            except OSError:
                pass
        t = now_us()
        self.logger.log("DISCONNECT", self.port_name, t)
        self.rx_queue.put(Msg("DISCONNECT", (), t))

    def _handle_line(self, raw: bytes, t_us: int) -> None:
        text = decode(raw)
        if not text:
            return
        p = parse(text)
        if p is None:
            self.logger.log("DROP", text, t_us)
            self.drops.append(text)
            self.drop_count += 1
            return
        self.logger.log("RX", text, t_us)
        self.rx_count += 1
        if p.kind == "PONG":
            t_send = self._pending_pings.pop(p.args[0], None)
            if t_send is not None:
                self.last_rtt_ms = (t_us - t_send) / 1000
                if len(p.args) == 2:
                    self.last_offset_us = p.args[1] - (t_send + t_us) / 2
        self.rx_queue.put(Msg(p.kind, p.args, t_us))

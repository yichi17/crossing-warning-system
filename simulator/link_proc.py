"""在獨立子行程執行序列埠連線（Link 的 TX／RX／重連／紀錄），主行程透過 ProcessLink 使用。

為什麼：pygame 的 event.get／draw 會長時間佔住 GIL（macOS 視窗被啟用時 0.27～0.38 s），
同一行程的 TX 執行緒因此送不出 TOF；間隔超過 500 ms 時 Pico 判定 ToF 逾時並進入 FAILSAFE。
子行程有自己的 GIL，TOF／PING 的送出與 RX 時間戳都不再受主迴圈影響。

    主行程                                   子行程（_child_main）
    ProcessLink.publish_tof() ── tof_value ──▶ Link 的 tof_source（-1 = 不送）
    ProcessLink.send()        ── cmd_q ─────▶ link.send()
    RemoteLogger.log()        ── cmd_q ─────▶ Logger.log()（時間戳在主行程取得）
    ProcessLink.rx_queue      ◀── evt_q ──── link.rx_queue 的 Msg ＋ 每 0.1 s 的 ("_STATUS", {...})

ProcessLink 的介面與 Link 相同（App 不需要知道是哪一種）；ThreadedLink 是原本的執行緒版，留作比較與退路。
"""
import multiprocessing as mp
import queue
import threading
import time
from collections import deque, namedtuple
from pathlib import Path

import config
from link import Link, LoopbackTransport, Msg, SerialTransport
from logger import Logger, _default_path, now_us

TransportSpec = namedtuple("TransportSpec", "kind port")   # kind: "serial"（port=None 依 VID 自動尋找）或 "fake"

STATUS_PERIOD_S = 0.1
STOP_JOIN_S = 3.0
_STATUS_FIELDS = ("connected", "tx_count", "rx_count", "drop_count", "last_error",
                  "connect_attempts", "last_rtt_ms", "last_offset_us", "port_name")
_CTX = mp.get_context("spawn")          # Windows 只有 spawn；macOS 預設也是，統一行為


def build_transport(spec: TransportSpec):
    """依 spec 建立 (transport, fake_pico 或 None)。在使用它的行程內呼叫（開啟的序列埠無法跨行程傳遞）。"""
    if spec.kind == "fake":
        from fake_pico import FakePico
        host, pico = LoopbackTransport.pair()
        return host, FakePico(pico)
    if spec.kind == "serial":
        return SerialTransport(spec.port), None
    raise ValueError(f"unknown TransportSpec.kind: {spec.kind}")


# ---------------------------------------------------------------- 子行程

def _child_main(spec, log_path, tof_value, cmd_q, evt_q) -> None:
    evt_q.cancel_join_thread()          # 主行程消失時不要卡在送出剩餘資料
    stop = threading.Event()
    parent = mp.parent_process()

    def watch_parent():                 # 主行程被強制結束（SIGALRM／SIGKILL）時也要釋放序列埠
        parent.join()
        stop.set()

    threading.Thread(target=watch_parent, name="watch-parent", daemon=True).start()

    logger = Logger(log_path)
    transport, fake = build_transport(spec)

    def tof_source():
        v = tof_value.value
        return v if v >= 0 else None

    link = Link(transport, logger, tof_source=tof_source)

    def status():
        d = {f: getattr(link, f) for f in _STATUS_FIELDS}
        d["drops"] = list(link.drops)
        return ("_STATUS", d)

    def forward():
        next_status = 0.0
        while not stop.is_set():
            try:
                m = link.rx_queue.get(timeout=0.05)
            except queue.Empty:
                m = None
            if m is not None:
                evt_q.put(m)
            now = time.perf_counter()
            if now >= next_status or (m is not None and m.kind in ("CONNECT", "DISCONNECT")):
                evt_q.put(status())
                next_status = now + STATUS_PERIOD_S

    if fake:
        fake.start()
    link.start()
    fwd = threading.Thread(target=forward, name="forward", daemon=True)
    fwd.start()
    try:
        while not stop.is_set():
            try:
                cmd = cmd_q.get(timeout=0.1)
            except queue.Empty:
                continue
            if cmd[0] == "SEND":
                link.send(cmd[1])
            elif cmd[0] == "LOG":
                logger.log(cmd[1], cmd[2], cmd[3])
            elif cmd[0] == "STOP":
                break
    finally:
        stop.set()
        fwd.join(timeout=1)
        link.stop()
        if fake:
            fake.stop()
        logger.close()
        evt_q.put(status())


# ---------------------------------------------------------------- 主行程

class RemoteLogger:
    """與 Logger 相同的 log() 介面；時間戳在主行程呼叫當下取得，由子行程寫入同一個 CSV。"""

    def __init__(self, path: Path, cmd_q):
        self.path = Path(path)
        self._q = cmd_q

    def log(self, kind: str, line: str = "", t_us: int | None = None) -> None:
        self._q.put(("LOG", kind, line, now_us() if t_us is None else t_us))

    def close(self) -> None:
        """檔案由子行程在 stop() 時關閉。"""


class _RxQueue:
    """主行程的 rx_queue：從 evt_q 取出 Msg；狀態更新（_STATUS）套用到 ProcessLink，不交給上層。"""

    def __init__(self, owner: "ProcessLink"):
        self._o = owner
        self._buf: deque[Msg] = deque()

    def _pull(self, timeout: float | None = None) -> None:
        o, wait = self._o, timeout
        while True:
            try:
                item = o._evt_q.get(timeout=wait) if wait else o._evt_q.get_nowait()
            except (queue.Empty, OSError, EOFError, ValueError):
                break
            wait = None
            if item[0] == "_STATUS":
                o._apply_status(item[1])
                continue
            if item.kind in ("CONNECT", "DISCONNECT"):
                o.connected = item.kind == "CONNECT"
            self._buf.append(item)
        o._check_child()

    def empty(self) -> bool:
        self._pull()
        return not self._buf

    def get_nowait(self) -> Msg:
        return self.get(block=False)

    def get(self, block: bool = True, timeout: float | None = None) -> Msg:
        end = None if timeout is None else time.perf_counter() + timeout
        while True:
            self._pull()
            if self._buf:
                return self._buf.popleft()
            if not block:
                raise queue.Empty
            rem = 0.05 if end is None else min(0.05, end - time.perf_counter())
            if rem <= 0:
                raise queue.Empty
            self._pull(timeout=rem)
            if self._buf:
                return self._buf.popleft()


class ProcessLink:
    """介面同 Link。tof_source 由主迴圈每幀經 publish_tof() 求值，子行程以固定週期送出最新值。"""

    def __init__(self, spec: TransportSpec, log_path=None, tof_source=None):
        self.spec = spec
        self.tof_source = tof_source
        self._tof_value = _CTX.Value("i", -1, lock=False)     # -1 = 不送
        self._cmd_q = _CTX.Queue()
        self._evt_q = _CTX.Queue()
        self.logger = RemoteLogger(Path(log_path) if log_path else _default_path(), self._cmd_q)
        self.rx_queue = _RxQueue(self)
        self.proc = None
        self._stopping = False
        self.connected = False
        self.tx_count = self.rx_count = self.drop_count = self.connect_attempts = 0
        self.drops: deque[str] = deque(maxlen=config.DROP_SHOW_N)
        self.last_error: str | None = None
        self.last_rtt_ms: float | None = None
        self.last_offset_us: float | None = None
        self.port_name = spec.port or ("loopback" if spec.kind == "fake" else "auto")

    def start(self) -> None:
        self.proc = _CTX.Process(target=_child_main, name="crossing-link", daemon=True,
                                 args=(self.spec, self.logger.path, self._tof_value, self._cmd_q, self._evt_q))
        self.proc.start()

    def stop(self) -> None:
        self._stopping = True
        if self.proc is not None and self.proc.is_alive():
            self._cmd_q.put(("STOP",))
            self.proc.join(STOP_JOIN_S)
            if self.proc.is_alive():
                self.proc.terminate()
                self.proc.join(1)
        self.rx_queue._pull()
        self.connected = False

    def send(self, text: str) -> None:
        """交給子行程送出；實際送出時間（或 TXDROP）記在紀錄檔。"""
        self._cmd_q.put(("SEND", text))

    def publish_tof(self) -> None:
        v = self.tof_source() if self.tof_source is not None else None
        self._tof_value.value = -1 if v is None else int(v)

    def _apply_status(self, d: dict) -> None:
        drops = d.pop("drops")
        for k, v in d.items():
            setattr(self, k, v)
        self.drops.clear()
        self.drops.extend(drops)

    def _check_child(self) -> None:
        p = self.proc
        if p is not None and not self._stopping and not p.is_alive():
            self.connected = False
            self.last_error = f"link process exited (exitcode={p.exitcode})"


class ThreadedLink(Link):
    """原本的執行緒版（與主迴圈共用 GIL），建構參數同 ProcessLink。main.py --threaded-link 使用。"""

    def __init__(self, spec: TransportSpec, log_path=None, tof_source=None):
        transport, self._fake = build_transport(spec)
        self.logger = Logger(log_path)
        super().__init__(transport, self.logger, tof_source)

    def start(self) -> None:
        if self._fake:
            self._fake.start()
        super().start()

    def stop(self) -> None:
        if self._tx_thread.ident is not None:
            super().stop()
            if self._fake:
                self._fake.stop()
        self.logger.close()

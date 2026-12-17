"""假 Pico（替身，不是韌體的參考實作）。在 LoopbackTransport 另一端以獨立執行緒執行。"""
import threading
import time

import config
from link import TX_SPEC, LineReader, Transport, decode, parse
from logger import now_us

DOWN, UP = config.GATE_DOWN_DEG, config.GATE_UP_DEG


class FakePico:
    def __init__(self, transport: Transport):
        self.transport = transport
        self.reader = LineReader()
        self.state = "IDLE"
        self.gate = UP
        self.lamp = (0, 0)
        self.sig = "G"
        self.was_crossing = False
        self.low = self.high = 0          # 連續 TOF 低 / 高筆數
        self.last_tof: float | None = None
        self.gate_due: float | None = None
        self.next_lamp: float | None = None
        now = time.perf_counter()
        self.next_resend = now + config.FAKE_RESEND_PERIOD_S
        self.next_dbg = now + config.FAKE_DBG_PERIOD_S
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="fake-pico", daemon=True)

    def start(self) -> None:
        self.transport.open()
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=1)
        self.transport.close()

    # ---- 輸出 ----

    def _send(self, text: str) -> None:
        try:
            self.transport.write((text + "\r\n").encode("ascii"))   # Pico stdio 送 \r\n
        except OSError:
            pass

    def _enter(self, name: str) -> None:
        self.state = name
        self._send(f"STATE,{name}")
        self._send(f"EVT,{name},{now_us()}")

    def _set_gate(self, deg: int) -> None:
        self.gate = deg
        self.gate_due = None
        self._send(f"GATE,{deg}")

    def _set_sig(self, s: str) -> None:
        self.sig = s
        self._send(f"SIG,{s}")

    def _set_lamp(self, l: int, r: int) -> None:
        self.lamp = (l, r)
        self._send(f"LAMP,{l},{r}")

    def _lamps_on(self, now: float) -> None:
        if self.next_lamp is None:
            self._set_lamp(1, 0)
            self.next_lamp = now + config.FAKE_LAMP_PERIOD_S

    def _lamps_off(self) -> None:
        self.next_lamp = None
        self._set_lamp(0, 0)

    def _to_idle(self) -> None:
        self._enter("IDLE")
        self.was_crossing = False
        self._set_gate(UP)
        self._lamps_off()
        if self.sig != "G":
            self._set_sig("G")

    # ---- 主迴圈 ----

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                _, lines = self.reader.read_lines(self.transport)
            except OSError:
                return
            now = time.perf_counter()
            for raw in lines:
                p = parse(decode(raw), TX_SPEC)
                if p is not None:
                    self._on_msg(p.kind, p.args, now)
            self._tick(now)

    def _on_msg(self, kind: str, args: tuple, now: float) -> None:
        if kind == "PING":
            self._send(f"PONG,{args[0]},{now_us()}")
        elif kind == "TOF":
            self._on_tof(args[0], now)
        elif kind == "IR":
            self._on_ir(*args, now=now)

    def _on_ir(self, beam: str, v: int, now: float) -> None:
        if self.state == "FAILSAFE":
            return
        if beam == "A" and v == 1 and self.state == "IDLE":
            self._enter("WARNING")
            self._lamps_on(now)
            self.gate_due = now + config.FAKE_GATE_DELAY_S
        elif beam == "E" and v == 1:
            self._enter("CROSSING")
            self.was_crossing = True
            self._lamps_on(now)
            if self.gate != DOWN and self.gate_due is None:
                self.gate_due = now
        elif beam == "X" and v == 0 and self.was_crossing and self.state == "CROSSING":
            self._to_idle()

    def _on_tof(self, mm: int, now: float) -> None:
        self.last_tof = now
        if self.state == "FAILSAFE":     # 替身行為：ToF 恢復即回 IDLE
            self._to_idle()
        if mm < config.FAKE_TOF_THRESHOLD:
            self.low, self.high = self.low + 1, 0
        else:
            self.low, self.high = 0, self.high + 1
        n = config.FAKE_TOF_COUNT
        if self.state == "WARNING" and self.low >= n:
            self._enter("EMERGENCY")
            self._set_sig("R")
        elif self.state == "EMERGENCY" and self.high >= n:
            self._enter("WARNING")
            self._set_sig("G")

    def _tick(self, now: float) -> None:
        if (self.last_tof is not None and self.state != "FAILSAFE"
                and now - self.last_tof > config.FAKE_TOF_TIMEOUT_S):
            self._enter("FAILSAFE")
            self._set_gate(DOWN)
            self._set_sig("R")
            self._lamps_on(now)
        if self.gate_due is not None and now >= self.gate_due:
            self._set_gate(DOWN)
        if self.next_lamp is not None and now >= self.next_lamp:
            self._set_lamp(*reversed(self.lamp))
            self.next_lamp += config.FAKE_LAMP_PERIOD_S
        if now >= self.next_resend:
            self._send(f"STATE,{self.state}")
            self._send(f"GATE,{self.gate}")
            self._send(f"LAMP,{self.lamp[0]},{self.lamp[1]}")
            self._send(f"SIG,{self.sig}")
            self.next_resend += config.FAKE_RESEND_PERIOD_S
        if now >= self.next_dbg:
            self._send("dbg: tick")
            self.next_dbg += config.FAKE_DBG_PERIOD_S

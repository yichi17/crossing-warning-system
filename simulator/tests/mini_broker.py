"""測試用的極簡 MQTT 3.1.1 broker（只支援 QoS 0、'#' 萬用字元）。不是正式 broker。"""
import socket
import threading


def _enc_len(n: int) -> bytes:
    out = bytearray()
    while True:
        b, n = n % 128, n // 128
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError
        buf += chunk
    return buf


def _read_packet(sock: socket.socket) -> tuple[int, bytes]:
    h = _recv_exact(sock, 1)[0]
    mult, n = 1, 0
    while True:
        b = _recv_exact(sock, 1)[0]
        n += (b & 0x7F) * mult
        mult *= 128
        if not b & 0x80:
            break
    return h, _recv_exact(sock, n)


def _match(filt: str, topic: str) -> bool:
    if filt.endswith("/#"):
        base = filt[:-2]
        return topic == base or topic.startswith(base + "/")
    return filt == "#" or filt == topic


class MiniBroker:
    def __init__(self, port: int = 0):
        self.port = port
        self._srv: socket.socket | None = None
        self._clients: dict[socket.socket, list[str]] = {}
        self._lock = threading.Lock()

    def start(self) -> int:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", self.port))
        srv.listen()
        self.port = srv.getsockname()[1]
        self._srv = srv
        threading.Thread(target=self._accept, args=(srv,), daemon=True).start()
        return self.port

    def stop(self) -> None:
        """關閉 broker 並切斷所有連線（模擬 broker 停機）。"""
        if self._srv:
            try:
                self._srv.shutdown(socket.SHUT_RDWR)   # Linux：只 close 無法喚醒 accept()，port 仍被占用
            except OSError:
                pass                                   # macOS：監聽中的 socket 不支援 shutdown，close 即可
            self._srv.close()
            self._srv = None
        with self._lock:
            for c in list(self._clients):
                try:
                    c.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                c.close()
            self._clients.clear()

    def _accept(self, srv: socket.socket) -> None:
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            with self._lock:
                self._clients[c] = []
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c: socket.socket) -> None:
        try:
            while True:
                h, body = _read_packet(c)
                t = h >> 4
                if t == 1:                                   # CONNECT
                    c.sendall(b"\x20\x02\x00\x00")
                elif t == 8:                                 # SUBSCRIBE
                    pid, i, granted = body[:2], 2, b""
                    while i < len(body):
                        ln = int.from_bytes(body[i:i + 2], "big")
                        with self._lock:
                            self._clients[c].append(body[i + 2:i + 2 + ln].decode())
                        i += 2 + ln + 1
                        granted += b"\x00"
                    c.sendall(bytes([0x90]) + _enc_len(2 + len(granted)) + pid + granted)
                elif t == 3:                                 # PUBLISH
                    ln = int.from_bytes(body[:2], "big")
                    topic = body[2:2 + ln].decode()
                    off = 2 + ln + (2 if (h >> 1) & 3 else 0)
                    if (h >> 1) & 3 == 1:
                        c.sendall(b"\x40\x02" + body[2 + ln:off])   # PUBACK
                    fwd_body = body[:2 + ln] + body[off:]
                    pkt = bytes([0x30]) + _enc_len(len(fwd_body)) + fwd_body
                    with self._lock:
                        subs = [s for s, fs in self._clients.items() if any(_match(f, topic) for f in fs)]
                    for s in subs:
                        try:
                            s.sendall(pkt)
                        except OSError:
                            pass
                elif t == 12:                                # PINGREQ
                    c.sendall(b"\xd0\x00")
                elif t == 14:                                # DISCONNECT
                    break
        except (ConnectionError, OSError):
            pass
        finally:
            with self._lock:
                self._clients.pop(c, None)
            try:
                c.close()
            except OSError:
                pass

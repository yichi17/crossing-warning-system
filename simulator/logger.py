"""訊息紀錄 CSV：t_host_us,kind,line。執行緒安全、每行 flush。"""
import csv
import threading
import time
from pathlib import Path

import config

KINDS = ("TX", "RX", "DROP", "TXDROP", "TXFAIL", "CONNECT", "DISCONNECT", "SCN")


def now_us() -> int:
    return time.perf_counter_ns() // 1000


def _default_path() -> Path:
    d = Path(__file__).resolve().parent / config.LOG_DIR
    d.mkdir(parents=True, exist_ok=True)
    stem = f"run_{time.strftime('%Y%m%d_%H%M%S')}"   # 檔名用牆上時間；紀錄內時間戳用 perf_counter
    path, n = d / f"{stem}.csv", 1
    while path.exists():
        path, n = d / f"{stem}_{n}.csv", n + 1
    return path


class Logger:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else _default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._f = open(self.path, "w", newline="", encoding="ascii", errors="replace")
        self._w = csv.writer(self._f)
        self._w.writerow(["t_host_us", "kind", "line"])
        self._f.flush()

    def log(self, kind: str, line: str = "", t_us: int | None = None) -> None:
        if t_us is None:
            t_us = now_us()
        with self._lock:
            if self._f.closed:
                return
            self._w.writerow([t_us, kind, line])
            self._f.flush()

    def close(self) -> None:
        with self._lock:
            if not self._f.closed:
                self._f.close()

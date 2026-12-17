"""獨立程式：訂閱 Pico 的 MQTT 事件並寫入 CSV。

    .venv\\Scripts\\python mqtt_logger.py                       # localhost:1883
    .venv\\Scripts\\python mqtt_logger.py --host 192.168.1.10 --port 1883

訂閱 crossing/#，每筆寫入 logs/mqtt_YYYYmmdd_HHMMSS.csv：
    t_host_us,topic,payload,type,state,t_ms
payload 若為 JSON 物件，另拆出 type、state、t_ms 欄（沒有的欄位留空）。
斷線自動重連（含啟動時 broker 尚未開啟）。Ctrl+C 結束。
"""
import argparse
import csv
import json
import sys
import threading
import time
from pathlib import Path

import paho.mqtt.client as mqtt

import config
from logger import now_us

JSON_FIELDS = ("type", "state", "t_ms")


def split_payload(payload: str) -> list[str]:
    """JSON 物件 → [type, state, t_ms]；否則三欄空白。"""
    try:
        obj = json.loads(payload)
    except (ValueError, TypeError):
        return [""] * len(JSON_FIELDS)
    if not isinstance(obj, dict):
        return [""] * len(JSON_FIELDS)
    return ["" if obj.get(k) is None else str(obj.get(k)) for k in JSON_FIELDS]


def default_path() -> Path:
    d = Path(__file__).resolve().parent / config.LOG_DIR
    d.mkdir(parents=True, exist_ok=True)
    stem = f"mqtt_{time.strftime('%Y%m%d_%H%M%S')}"
    path, n = d / f"{stem}.csv", 1
    while path.exists():
        path, n = d / f"{stem}_{n}.csv", n + 1
    return path


class MqttCsvLogger:
    def __init__(self, host: str, port: int, path: Path | None = None, topic: str = config.MQTT_TOPIC,
                 verbose: bool = True):
        self.host, self.port, self.topic, self.verbose = host, port, topic, verbose
        self.path = path or default_path()
        self.count = 0
        self.connected = threading.Event()
        self.subscribed = threading.Event()     # 訂閱已被 broker 確認
        self._lock = threading.Lock()
        self._f = open(self.path, "w", newline="", encoding="utf-8")
        self._w = csv.writer(self._f)
        self._w.writerow(["t_host_us", "topic", "payload", *JSON_FIELDS])
        self._f.flush()

        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.on_subscribe = self._on_subscribe
        self.client.reconnect_delay_set(config.MQTT_RECONNECT_MIN_S, config.MQTT_RECONNECT_MAX_S)

    # ---- paho 2.x callbacks ----

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self._say(f"連線被拒：{reason_code}")
            return
        client.subscribe(self.topic)        # 每次（重）連線都重新訂閱
        self.connected.set()
        self._say(f"已連線 {self.host}:{self.port}，訂閱 {self.topic}")

    def _on_subscribe(self, client, userdata, mid, reason_code_list, properties):
        self.subscribed.set()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self.connected.clear()
        self.subscribed.clear()
        self._say(f"斷線（{reason_code}），自動重連中…")

    def _on_message(self, client, userdata, msg):
        t = now_us()                         # 收到當下打時間戳
        payload = msg.payload.decode("utf-8", errors="replace")
        self.write(t, msg.topic, payload)
        if self.verbose:
            print(f"{msg.topic}  {payload}")

    # ---- ----

    def write(self, t_us: int, topic: str, payload: str) -> None:
        with self._lock:
            if self._f.closed:
                return
            self._w.writerow([t_us, topic, payload, *split_payload(payload)])
            self._f.flush()
            self.count += 1

    def _say(self, s: str) -> None:
        if self.verbose:
            print(f"[mqtt] {s}")

    def start(self) -> None:
        """背景執行（測試用）。connect_async + loop_start 會持續重試直到連上。"""
        self.client.connect_async(self.host, self.port, config.MQTT_KEEPALIVE_S)
        self.client.loop_start()

    def run_forever(self) -> None:
        self.client.connect_async(self.host, self.port, config.MQTT_KEEPALIVE_S)
        self.client.loop_forever(retry_first_connection=True)

    def stop(self) -> None:
        self.client.disconnect()
        self.client.loop_stop()
        self.close()

    def close(self) -> None:
        with self._lock:
            if not self._f.closed:
                self._f.close()


def main() -> None:
    # 主控台編碼（如 cp950）無法顯示的字元以 ? 取代，避免 print 在 callback 內丟例外中斷接收迴圈
    sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    a = ap.parse_args()
    lg = MqttCsvLogger(a.host, a.port)
    print(f"紀錄檔：{lg.path}")
    print(f"連線 {a.host}:{a.port} …（Ctrl+C 結束）")
    try:
        lg.run_forever()
    except KeyboardInterrupt:
        pass
    finally:
        lg.client.disconnect()
        lg.close()
        print(f"共 {lg.count} 筆，紀錄檔：{lg.path}")


if __name__ == "__main__":
    main()

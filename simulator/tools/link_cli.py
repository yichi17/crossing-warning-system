"""P1 無畫面命令列測試：Link + 假 Pico，跑一段腳本後從 CSV 驗收。

    .venv\\Scripts\\python tools\\link_cli.py --fake --duration 30

驗收：TOF 間隔平均 50.0 ms ±0.5、RTT 有值、DROP 有紀錄、假 Pico 狀態序列正確。
"""
import argparse
import csv
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
from link import Link  # noqa: E402
from main import make_transport  # noqa: E402
from logger import Logger  # noqa: E402

CAR_MM = 150          # 腳本中「車在平交道」時的 ToF 讀值
TRAIN_MM = 60         # 列車經過 ToF 下方時的讀值

# (秒, 動作)；動作為 ("IR", "A", 1) 或 ("TOF", mm)。TOF 全程連續送，不製造缺口。
SCRIPT = [
    (1.0, ("IR", "A", 1)),
    (4.0, ("IR", "A", 0)),
    (5.0, ("TOF", CAR_MM)),
    (8.0, ("TOF", config.TOF_MAX)),
    (10.0, ("IR", "E", 1)),
    (10.5, ("TOF", TRAIN_MM)),
    (11.0, ("IR", "X", 1)),
    (12.5, ("IR", "E", 0)),
    (13.0, ("TOF", config.TOF_MAX)),
    (13.5, ("IR", "X", 0)),
]
EXPECTED_STATES = ["WARNING", "EMERGENCY", "WARNING", "CROSSING", "IDLE"]


def run(duration: float, fake: bool, port: str | None) -> Path:
    for w in config.check():
        print("[config 警告]", w)
    logger = Logger()
    transport, fake_pico = make_transport(fake, port)
    tof = {"mm": config.TOF_MAX}
    link = Link(transport, logger, tof_source=lambda: tof["mm"])
    if fake_pico:
        fake_pico.start()
    link.start()
    print(f"紀錄檔：{logger.path}")

    t0 = time.perf_counter()
    pending = list(SCRIPT)
    last_state = None
    try:
        while (t := time.perf_counter() - t0) < duration:
            while pending and pending[0][0] <= t:
                _, act = pending.pop(0)
                if act[0] == "IR":
                    link.send(f"IR,{act[1]},{act[2]}")
                else:
                    tof["mm"] = act[1]
            while not link.rx_queue.empty():
                m = link.rx_queue.get_nowait()
                if m.kind in ("CONNECT", "DISCONNECT"):
                    print(f"{t:6.2f}s  {m.kind}")
                elif m.kind == "STATE" and m.args[0] != last_state:
                    last_state = m.args[0]
                    print(f"{t:6.2f}s  STATE -> {last_state}")
            time.sleep(1 / 60)
    finally:
        link.stop()
        if fake_pico:
            fake_pico.stop()
        logger.close()
    print(f"TX={link.tx_count} RX={link.rx_count} 最近 RTT={link.last_rtt_ms} ms "
          f"時鐘偏移={link.last_offset_us} us")
    print(f"最近 DROP：{list(link.drops)}")
    return logger.path


def summarize(path: Path, fake: bool = True) -> bool:
    """fake=False（真 Pico）時，DROP 與狀態序列只列出供參考，不計入 PASS/FAIL。"""
    rows = list(csv.DictReader(open(path, newline="", encoding="ascii")))
    ok = True

    tof_t = [int(r["t_host_us"]) for r in rows if r["kind"] == "TX" and r["line"].startswith("TOF,")]
    iv = [(b - a) / 1000 for a, b in zip(tof_t, tof_t[1:])]
    if len(iv) < 2:
        ok = False
        print(f"[FAIL] TOF 間隔：送出的 TOF 不足（{len(tof_t)} 筆），連線可能未建立")
    else:
        mean = statistics.mean(iv)
        good = abs(mean - config.TOF_PERIOD_S * 1000) <= 0.5
        ok &= good
        print(f"[{'PASS' if good else 'FAIL'}] TOF 間隔：n={len(iv)} 平均={mean:.3f} ms "
              f"min={min(iv):.3f} max={max(iv):.3f} sd={statistics.stdev(iv):.3f}")

    sent = {}
    rtts = []
    for r in rows:
        kind, line, t = r["kind"], r["line"], int(r["t_host_us"])
        if kind == "TX" and line.startswith("PING,"):
            sent[line.split(",")[1]] = t
        elif kind == "RX" and line.startswith("PONG,"):
            seq = line.split(",")[1]
            if seq in sent:
                rtts.append((t - sent.pop(seq)) / 1000)
    good = bool(rtts)
    ok &= good
    if rtts:
        print(f"[PASS] RTT：n={len(rtts)} 平均={statistics.mean(rtts):.3f} ms "
              f"min={min(rtts):.3f} max={max(rtts):.3f}")
    else:
        print("[FAIL] RTT：沒有配對到 PING/PONG")

    drops = [r["line"] for r in rows if r["kind"] == "DROP"]
    if fake:      # 假 Pico 會送 dbg 行，必須被記為 DROP
        good = bool(drops)
        ok &= good
        print(f"[{'PASS' if good else 'FAIL'}] DROP：{len(drops)} 筆，例：{drops[:3]}")
    else:
        print(f"[INFO] DROP：{len(drops)} 筆（無法辨識的行，含 printf），例：{drops[:3]}")

    states = []
    for r in rows:
        if r["kind"] == "RX" and r["line"].startswith("STATE,"):
            s = r["line"].split(",")[1]
            if not states or states[-1] != s:
                states.append(s)
    # 開頭可能有定期重送的 IDLE
    seq = states[1:] if states and states[0] == "IDLE" else states
    if fake:
        good = seq == EXPECTED_STATES
        ok &= good
        print(f"[{'PASS' if good else 'FAIL'}] 狀態序列：{seq}（預期 {EXPECTED_STATES}）")
    else:
        print(f"[INFO] 狀態序列：{seq}（假 Pico 為 {EXPECTED_STATES}；真 Pico 依韌體而定）")

    other = {k: sum(1 for r in rows if r["kind"] == k) for k in ("TXDROP", "TXFAIL", "DISCONNECT")}
    print(f"其他：{other}")
    return ok


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fake", action="store_true", help="接假 Pico")
    ap.add_argument("--port", help="指定 COM port；未指定且無 --fake 時依 VID 自動尋找")
    ap.add_argument("--duration", type=float, default=30.0)
    ap.add_argument("--csv", type=Path, help="只分析既有 CSV，不執行")
    a = ap.parse_args()
    if a.csv:
        sys.exit(0 if summarize(a.csv, a.fake) else 1)
    path = run(a.duration, a.fake, a.port)
    sys.exit(0 if summarize(path, a.fake) else 1)


if __name__ == "__main__":
    main()

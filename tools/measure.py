#!/usr/bin/env python3
"""
measure.py — T14 量測：從模擬器的 simulator/logs/run_*.csv 計算三項延遲，存成 CSV。

用法：
    python3 tools/measure.py run_A.csv [run_B.csv ...] [--out docs/measurements/t14.csv]

時間一律用電腦端的時間戳（t_host_us：TX 為送出時、RX 為收到時；同一個時鐘）。量到的延遲包含 Pico 的處理時間
與 USB 傳輸；USB 來回（PING → PONG）12/20 實測中位數約 1.9 ms，摘要一併列出。只計正常結束（end）的回合。

    warning_start       警示啟動延遲：送出 IR,A,1 → 收到第一個 LAMP,1,0（R1.1）；只算送出時狀態為 IDLE 的回合
    obstacle_reaction   受困偵測反應時間：MONITOR 後、觸發 EVT,OBSTACLE 的那段連續低讀值（< OBSTACLE_THRESHOLD_MM）
                        的第 1 筆送出 → 收到 SIG,R（含連續 OBSTACLE_CONFIRM_N 筆的確認時間，R3.1）
    obstacle_processing 同上，但從第 N 筆（確認的那一筆）送出 → 收到 SIG,R
    button_preempt      緊急事件搶占延遲：按鈕中斷（EVT,BUTTON 的 Pico t_us）→ 收到 SIG,R（R4.1）。
                        Pico 時鐘以同一回合的 EVT,IR_APPROACH（t_us 為 Pico 解析 IR,A,1 的時間）對齊到
                        送出 IR,A,1 的電腦時間；因忽略 USB 單程（約 1 ms），結果偏大（偏保守）。
"""
import argparse
import csv
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(__file__))
import demo_check as dc  # noqa: E402
from serial_scenario import OBSTACLE_CONFIRM_N, OBSTACLE_THRESHOLD_MM  # noqa: E402

FIELDS = ["metric", "run_file", "round", "scenario", "value_ms"]


def _ms(a_us, b_us):
    return (b_us - a_us) / 1000.0


def _first_after(items, t):
    return next(((u, l) for u, l in items if u >= t), None)


def warning_latency(rnd):
    """只在送出 IR,A,1 時狀態為 IDLE（或尚未收到狀態）才算：已在 EMERGENCY 等狀態時警示燈早已在閃，
    之後的 LAMP,1,0 只是閃爍週期的一步（12/20 情境 3 第 8 回量到 715.9 ms）。"""
    a1 = dc._first(dc._tx(rnd, "IR,A,1"))
    if a1 is None:
        return None
    before = [s for t, s in dc._states(rnd) if t < a1[0]]
    if before and before[-1] != "IDLE":
        return None
    lamp = _first_after(dc._rx(rnd, "LAMP,1,0"), a1[0])
    return _ms(a1[0], lamp[0]) if lamp else None


def obstacle_latency(rnd):
    """回傳 (第 1 筆低讀值 → SIG,R, 第 N 筆 → SIG,R)，單位 ms；沒有受困時 None。"""
    a1 = dc._first(dc._tx(rnd, "IR,A,1"))
    if a1 is None:
        return None
    mon = _first_after([(t, l) for t, l in dc._rx(rnd, "STATE,MONITOR")], a1[0])
    if mon is None:
        return None
    obs = _first_after(dc._rx(rnd, "EVT,OBSTACLE,"), mon[0])
    if obs is None:
        return None
    red = _first_after(dc._rx(rnd, "SIG,R"), obs[0])
    tofs = [(t, int(l.split(",")[1])) for t, l in dc._tx(rnd, "TOF,") if mon[0] <= t <= obs[0]]
    run = []
    for t, v in reversed(tofs):                 # EVT,OBSTACLE 之前、結尾連續的低讀值
        if v < OBSTACLE_THRESHOLD_MM:
            run.append(t)
        elif run:
            break
    run.reverse()
    if red is None or not run:
        return None
    nth = run[min(OBSTACLE_CONFIRM_N, len(run)) - 1]
    return _ms(run[0], red[0]), _ms(nth, red[0])


def button_latency(rnd):
    a1 = dc._first(dc._tx(rnd, "IR,A,1"))
    appr = dc._first(dc._rx(rnd, "EVT,IR_APPROACH,"))
    btn = dc._first(dc._rx(rnd, "EVT,BUTTON,"))
    if not (a1 and appr and btn):
        return None
    offset = a1[0] - int(appr[1].split(",")[2])           # 電腦時間 = Pico 時間 + offset
    isr_host = int(btn[1].split(",")[2]) + offset
    red = _first_after(dc._rx(rnd, "SIG,R"), btn[0])
    return _ms(isr_host, red[0]) if red else None


def load_rows(rounds):
    return [row for r in rounds for row in r.rows]


def ping_rtts(rows):
    sent = {}
    out = []
    for t, k, l in rows:
        if k == "TX" and l.startswith("PING,"):
            sent[l.split(",")[1]] = t
        elif k == "RX" and l.startswith("PONG,"):
            seq = l.split(",")[1]
            if seq in sent:
                out.append(_ms(sent.pop(seq), t))
    return out


def collect(rounds, run_file):
    recs = []
    for i, rnd in enumerate(rounds, 1):
        if rnd.how != "end":
            continue
        add = lambda m, v: recs.append({"metric": m, "run_file": run_file, "round": i,
                                        "scenario": rnd.name, "value_ms": round(v, 3)})
        w = warning_latency(rnd)
        if w is not None:
            add("warning_start", w)
        if rnd.name in ("trapped", "trapped_manual"):
            o = obstacle_latency(rnd)
            if o is not None:
                add("obstacle_reaction", o[0])
                add("obstacle_processing", o[1])
        if rnd.name == "emergency_button":
            b = button_latency(rnd)
            if b is not None:
                add("button_preempt", b)
    return recs


def write_csv(recs, fh):
    w = csv.DictWriter(fh, fieldnames=FIELDS)
    w.writeheader()
    for r in recs:
        w.writerow({k: r[k] for k in FIELDS})


def summarize(recs):
    out = {}
    for m in sorted({r["metric"] for r in recs}):
        v = [r["value_ms"] for r in recs if r["metric"] == m]
        out[m] = {"n": len(v), "min": min(v), "max": max(v), "mean": statistics.mean(v),
                  "std": statistics.pstdev(v)}
    return out


NAMES = {"warning_start": "警示啟動延遲（IR,A,1 → LAMP,1,0）",
         "obstacle_reaction": "受困偵測反應時間（第 1 筆低讀值 → SIG,R）",
         "obstacle_processing": f"受困處理時間（第 {OBSTACLE_CONFIRM_N} 筆 → SIG,R）",
         "button_preempt": "緊急事件搶占延遲（按鈕中斷 → SIG,R）"}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args()
    recs, rows = [], []
    for f in a.runs:
        with open(f, encoding="utf-8") as fh:
            rounds = dc.split_rounds(dc.parse_run(fh.read().splitlines()))
        recs += collect(rounds, os.path.basename(f))
        rows += load_rows(rounds)
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w", encoding="utf-8", newline="") as fh:
            write_csv(recs, fh)
        print(f"已寫入 {a.out}（{len(recs)} 筆）")
    print(f"{'項目':<34} {'筆數':>4} {'最小':>8} {'平均':>8} {'最大':>8} {'標準差':>7}（ms）")
    for m, s in summarize(recs).items():
        print(f"{NAMES.get(m, m):<34} {s['n']:>4} {s['min']:>8.3f} {s['mean']:>8.3f} {s['max']:>8.3f} {s['std']:>7.3f}")
    rtt = ping_rtts(rows)
    if rtt:
        print(f"USB 來回（PING → PONG）{len(rtt)} 筆：中位數 {statistics.median(rtt):.3f} ms、最大 {max(rtt):.3f} ms")


if __name__ == "__main__":
    main()

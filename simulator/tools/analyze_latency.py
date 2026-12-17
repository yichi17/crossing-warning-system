"""從模擬器紀錄 CSV 計算反應時間。

    .venv\\Scripts\\python tools\\analyze_latency.py                    # 分析 logs\\ 裡最新的 run_*.csv
    .venv\\Scripts\\python tools\\analyze_latency.py logs\\run_xxx.csv

量測項目（每個情境回合）：
    warn   警示啟動延遲：TX IR,A,1 → 下一筆 RX STATE,WARNING
    trap   受困偵測反應：回合內第一筆 TX TOF < TOF_OBSTACLE_HINT → 下一筆 RX STATE,EMERGENCY
    rtt    連線 RTT：TX PING,n → RX PONG,n
若 PONG 含 Pico 時間戳：估計時鐘偏移 θ = t_pico - (t_send + t_recv)/2，
並以時間上最接近的 θ 將 EVT 換算到主機時間軸（另輸出 warn_evt：TX IR,A,1 → EVT WARNING）。

輸出：
    <紀錄檔>_latency.csv   每筆樣本（scenario, round, status, metric, t_host_us, value_ms），供畫圖
    <紀錄檔>_events.csv    EVT 換算到主機時間（有 Pico 時間戳時）
    終端機：每回合一列 + 各情境 / 各項目的 平均、最小、最大、標準差
"""
import argparse
import bisect
import csv
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402

METRICS = ("warn", "trap", "rtt", "warn_evt")


@dataclass
class Row:
    t: int          # t_host_us
    kind: str
    line: str


@dataclass
class Round:
    scenario: str
    index: int                     # 該情境第幾回（1 起算）
    status: str                    # end / abort / open（沒有結束紀錄）/ none（不在任何回合內）
    rows: list[Row] = field(default_factory=list)
    samples: dict[str, list[tuple[int, float]]] = field(default_factory=dict)   # metric -> [(t_us, ms)]


def load(path: Path) -> list[Row]:
    with open(path, newline="", encoding="ascii", errors="replace") as f:
        return [Row(int(r["t_host_us"]), r["kind"], r["line"]) for r in csv.DictReader(f)]


def split_rounds(rows: list[Row]) -> list[Round]:
    rounds: list[Round] = []
    outside = Round("(none)", 0, "none")
    count: dict[str, int] = {}
    cur: Round | None = None
    for r in rows:
        if r.kind == "SCN":
            parts = r.line.split(",")
            if len(parts) != 3:
                continue
            _, name, how = parts
            if how == "start":
                if cur:
                    cur.status = "open"
                count[name] = count.get(name, 0) + 1
                cur = Round(name, count[name], "open")
                rounds.append(cur)
            elif cur and cur.scenario == name:
                cur.status = how
                cur = None
            continue
        (cur or outside).rows.append(r)
    if outside.rows:
        rounds.insert(0, outside)
    return rounds


def _next_rx(rows: list[Row], i: int, line: str, t0: int) -> Row | None:
    limit = t0 + config.ANALYZE_MAX_WAIT_S * 1e6
    for r in rows[i + 1:]:
        if r.t > limit:
            return None
        if r.kind == "RX" and r.line == line:
            return r
    return None


def clock_offsets(rows: list[Row]) -> list[tuple[int, float, float]]:
    """回傳 [(t_host_mid_us, θ_us, rtt_us)]，只取含 Pico 時間戳的 PONG。"""
    sent: dict[str, int] = {}
    out = []
    for r in rows:
        if r.kind == "TX" and r.line.startswith("PING,"):
            sent[r.line.split(",")[1]] = r.t
        elif r.kind == "RX" and r.line.startswith("PONG,"):
            p = r.line.split(",")
            ts = sent.pop(p[1], None)
            if ts is not None and len(p) == 3:
                mid = (ts + r.t) / 2
                out.append((int(mid), int(p[2]) - mid, r.t - ts))
    # θ 的誤差上限為 RTT/2：去掉 RTT 異常大的樣本（如開機時排程延遲）
    if out:
        lim = statistics.median(o[2] for o in out) * config.ANALYZE_RTT_OUTLIER_FACTOR
        out = [o for o in out if o[2] <= lim] or out
    return out


def to_host(t_pico_us: int, offsets: list[tuple[int, float, float]]) -> float | None:
    """以 Pico 時間上最接近的那次 θ 換算（容許兩邊時鐘漂移）。"""
    if not offsets:
        return None
    picos = [mid + th for mid, th, _ in offsets]
    i = bisect.bisect_left(picos, t_pico_us)
    best = min((j for j in (i - 1, i) if 0 <= j < len(offsets)), key=lambda j: abs(picos[j] - t_pico_us))
    return t_pico_us - offsets[best][1]


def measure(rnd: Round, offsets) -> None:
    rows, s = rnd.rows, rnd.samples
    for m in METRICS:
        s[m] = []
    sent_ping: dict[str, int] = {}
    trap_done = False
    for i, r in enumerate(rows):
        if r.kind == "TX" and r.line == "IR,A,1":
            hit = _next_rx(rows, i, "STATE,WARNING", r.t)
            if hit:
                s["warn"].append((r.t, (hit.t - r.t) / 1000))
            if offsets:
                for e in rows[i + 1:]:
                    if e.t > r.t + config.ANALYZE_MAX_WAIT_S * 1e6:
                        break
                    if e.kind == "RX" and e.line.startswith("EVT,WARNING,"):
                        th = to_host(int(e.line.split(",")[2]), offsets)
                        if th is not None:
                            s["warn_evt"].append((r.t, (th - r.t) / 1000))
                        break
        elif r.kind == "TX" and r.line.startswith("TOF,") and not trap_done:
            if int(r.line.split(",")[1]) < config.TOF_OBSTACLE_HINT:
                trap_done = True       # 只取回合內第一筆低值（玩具車放入）
                hit = _next_rx(rows, i, "STATE,EMERGENCY", r.t)
                if hit:
                    s["trap"].append((r.t, (hit.t - r.t) / 1000))
        elif r.kind == "TX" and r.line.startswith("PING,"):
            sent_ping[r.line.split(",")[1]] = r.t
        elif r.kind == "RX" and r.line.startswith("PONG,"):
            ts = sent_ping.pop(r.line.split(",")[1], None)
            if ts is not None:
                s["rtt"].append((ts, (r.t - ts) / 1000))


def stats(v: list[float]) -> tuple[int, float, float, float, float]:
    sd = statistics.stdev(v) if len(v) > 1 else 0.0
    return len(v), statistics.mean(v), min(v), max(v), sd


def _fmt(v: list[float]) -> str:
    if not v:
        return "      —"
    return f"{statistics.mean(v):7.2f}"


def analyze(path: Path, out_dir: Path | None = None) -> dict:
    rows = load(path)
    offsets = clock_offsets(rows)
    rounds = split_rounds(rows)
    for rnd in rounds:
        measure(rnd, offsets)

    out_dir = out_dir or path.parent
    samples_path = out_dir / f"{path.stem}_latency.csv"
    with open(samples_path, "w", newline="", encoding="ascii") as f:
        w = csv.writer(f)
        w.writerow(["scenario", "round", "status", "metric", "t_host_us", "value_ms"])
        for rnd in rounds:
            for m in METRICS:
                for t, v in rnd.samples[m]:
                    w.writerow([rnd.scenario, rnd.index, rnd.status, m, t, f"{v:.3f}"])

    events_path = None
    if offsets:
        events_path = out_dir / f"{path.stem}_events.csv"
        with open(events_path, "w", newline="", encoding="ascii") as f:
            w = csv.writer(f)
            w.writerow(["name", "t_pico_us", "t_host_est_us", "t_rx_us", "rx_minus_est_ms"])
            for r in rows:
                if r.kind == "RX" and r.line.startswith("EVT,"):
                    _, name, tp = r.line.split(",")
                    th = to_host(int(tp), offsets)
                    w.writerow([name, tp, f"{th:.0f}", r.t, f"{(r.t - th) / 1000:.3f}"])

    # ---- 終端機輸出 ----
    print(f"紀錄檔：{path}")
    if offsets:
        ths = [th for _, th, _ in offsets]
        print(f"時鐘偏移 θ：{len(ths)} 筆，首 {ths[0] / 1000:+.3f} ms，末 {ths[-1] / 1000:+.3f} ms"
              f"（漂移 {(ths[-1] - ths[0]) / 1000:+.3f} ms）")
    else:
        print("PONG 未含 Pico 時間戳：不計算時鐘偏移與 EVT 換算")
    print()
    print(f"{'情境':18s} {'回':>3s} {'狀態':6s} {'warn ms':>8s} {'trap ms':>8s} {'rtt ms(平均)':>12s} {'warn_evt':>8s}")
    for rnd in rounds:
        s = rnd.samples
        print(f"{rnd.scenario:18s} {rnd.index:3d} {rnd.status:6s} {_fmt([v for _, v in s['warn']]):>8s} "
              f"{_fmt([v for _, v in s['trap']]):>8s} {_fmt([v for _, v in s['rtt']]):>12s} "
              f"{_fmt([v for _, v in s['warn_evt']]):>8s}")

    print()
    print("統計（只計 status=end 的回合；rtt 另列全檔）")
    print(f"{'情境':18s} {'項目':8s} {'n':>4s} {'平均':>8s} {'最小':>8s} {'最大':>8s} {'標準差':>8s}")
    summary: dict = {}
    names = sorted({r.scenario for r in rounds if r.status == "end"})
    for name in names:
        for m in METRICS:
            v = [x for r in rounds if r.scenario == name and r.status == "end" for _, x in r.samples[m]]
            if v:
                summary[(name, m)] = st = stats(v)
                print(f"{name:18s} {m:8s} {st[0]:4d} {st[1]:8.3f} {st[2]:8.3f} {st[3]:8.3f} {st[4]:8.3f}")
    all_rtt = [x for r in rounds for _, x in r.samples["rtt"]]
    if all_rtt:
        summary[("(all)", "rtt")] = st = stats(all_rtt)
        print(f"{'(全檔)':18s} {'rtt':8s} {st[0]:4d} {st[1]:8.3f} {st[2]:8.3f} {st[3]:8.3f} {st[4]:8.3f}")
    print()
    print(f"樣本：{samples_path}")
    if events_path:
        print(f"EVT：{events_path}")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", nargs="?", type=Path, help="紀錄檔；省略則取 logs 裡最新的 run_*.csv")
    ap.add_argument("-o", "--out-dir", type=Path, help="輸出資料夾（預設與紀錄檔相同）")
    a = ap.parse_args()
    path = a.csv
    if path is None:
        logs = Path(__file__).resolve().parent.parent / config.LOG_DIR
        cands = sorted(p for p in logs.glob("run_*.csv") if not p.stem.endswith(("_latency", "_events")))
        if not cands:
            ap.error(f"{logs} 沒有紀錄檔")
        path = cands[-1]
    analyze(path, a.out_dir)


if __name__ == "__main__":
    main()

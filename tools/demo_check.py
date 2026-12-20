#!/usr/bin/env python3
"""
demo_check.py — 全系統串聯：檢查模擬器的紀錄（與 MQTT 紀錄），或即時唸出操作提示

用法：
    python3 tools/demo_check.py [run_*.csv] [--mqtt mqtt_*.csv]   檢查（預設讀 simulator/logs 最新的 run_*.csv）
    python3 tools/demo_check.py --follow [--quiet]                即時跟著最新的 run_*.csv 唸出提示（情境 3 按按鈕時機）

模擬器（戴卓彥，simulator/）每行收發都寫入 logs/run_*.csv（t_host_us,kind,line），每回合以
SCN,<name>,start 與 SCN,<name>,end|abort 包住。本工具依回合檢查計畫書第七節 4 個 Demo 情境：

  normal           WARNING → MONITOR → CROSSING → IDLE、沒有 EMERGENCY；WARNING → MONITOR 約 3 s（R2.1）；
                   柵欄放下到 90° 後列車才進入（TX IR,E,1）
  trapped          受困 → EMERGENCY、SIG,R；IR,A,1 → （之後進入 EMERGENCY 的）SIG,R 須在 4.37 s 內（protocol.md 4.4）；
                   號誌紅燈期間列車沒有進入（停在停車線前）；淨空後 MONITOR、SIG,G，列車通過回到 IDLE
  emergency_button 收到 EVT,BUTTON 後 100 ms 內 EMERGENCY 與 SIG,R；最後回到 IDLE
  tof_fault        最後一筆 TX TOF 到 EVT,FAULT 0.50～0.70 s；之後一直是 FAILSAFE，SIG,R、柵欄到 90°
  全部情境          回合正常結束（end）、柵欄每步 ≤ 3°、警示燈左右交替、沒有格式錯誤的行（LOG 以外的 DROP）；
                   tof_fault 以外的回合：模擬器送 TOF 的最大間隔 < 0.5 s（否則 Pico 會因 ToF 逾時進入 FAILSAFE）；
                   列車接近（TX IR,A,1）到完全離開（其後的 TX IR,X,0，沒有就到回合結束）之間柵欄不升起（R2.2）

--mqtt：每個 RX EVT,<name>,<t_us> 都要有 crossing/event 的 type = name、t_ms = t_us / 1000（R6.1）。
只用 Python 標準函式庫。結束碼：全部通過為 0，否則為 1。
"""
import argparse
import csv
import glob
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field

LOG_DIR = os.path.join(os.path.dirname(__file__), "..", "simulator", "logs")

WARN_MIN_S, WARN_MAX_S = 2.9, 3.2        # WARNING → MONITOR（WARNING_DELAY_MS 3000）
RED_DEADLINE_S = 4.37                    # IR,A,1 → 最晚轉紅（protocol.md 4.4）
BUTTON_RED_MAX_S = 0.10                  # EVT,BUTTON → SIG,R
FAULT_MIN_S, FAULT_MAX_S = 0.50, 0.70    # 最後一筆 TOF → EVT,FAULT（TOF_TIMEOUT_MS 500 + 檢查週期 100）
GATE_STEP_MAX = 3
TOF_GAP_MAX_S = 0.50                     # 模擬器送 TOF 的最大間隔：超過 TOF_TIMEOUT_MS（500）Pico 就進入 FAILSAFE


@dataclass
class Round:
    name: str
    how: str                                    # end / abort / open（紀錄結束時仍未結束）
    rows: list = field(default_factory=list)    # (t_us, kind, line)


# ---------------------------------------------------------------- 讀取

def parse_run(lines):
    """run CSV 的各行（含表頭）→ [(t_us, kind, line)]。"""
    out = []
    for rec in csv.reader(lines):
        if len(rec) < 2 or not rec[0].isdigit():
            continue
        out.append((int(rec[0]), rec[1], rec[2] if len(rec) > 2 else ""))
    # 模擬器的 SCN／IR 由主行程經佇列交給連線子行程寫入，行序可能比時間戳晚幾毫秒：依時間排序（穩定）
    return sorted(out, key=lambda r: r[0])


def split_rounds(rows):
    rounds, cur = [], None
    for t, kind, line in rows:
        if kind == "SCN":
            _, name, how = (line.split(",") + ["", ""])[:3]
            if how == "start":
                cur = Round(name, "open")
                rounds.append(cur)
            elif cur is not None and cur.name == name:
                cur.how = how
                cur = None
            continue
        if cur is not None:
            cur.rows.append((t, kind, line))
    return rounds


def parse_mqtt(lines):
    """mqtt_logger 的 CSV → 只留 crossing/event：[{type, state, t_ms}]。"""
    out = []
    for rec in csv.DictReader(lines):
        if rec.get("topic") == "crossing/event" and (rec.get("t_ms") or "").isdigit():
            out.append({"type": rec["type"], "state": rec["state"], "t_ms": int(rec["t_ms"])})
    return out


# ---------------------------------------------------------------- 檢查

def _rx(rnd, prefix=""):
    return [(t, l) for t, k, l in rnd.rows if k == "RX" and l.startswith(prefix)]


def _tx(rnd, prefix=""):
    return [(t, l) for t, k, l in rnd.rows if k == "TX" and l.startswith(prefix)]


def _first(items, after=None):
    return next(((t, l) for t, l in items if after is None or t >= after), None)


def _states(rnd):
    """狀態變化（去掉每秒重送的重複）：[(t, state)]。"""
    out = []
    for t, l in _rx(rnd, "STATE,"):
        s = l.split(",", 1)[1]
        if not out or out[-1][1] != s:
            out.append((t, s))
    return out


def _secs(a, b):
    return (b - a) / 1e6


def _common(rnd, res):
    res.append((rnd.how == "end", f"回合正常結束（{rnd.how}）"))
    bad = [l for t, k, l in rnd.rows if k == "DROP" and not l.startswith("LOG,")]
    res.append((not bad, f"沒有格式錯誤的行（{bad[0] if bad else '無'}）"))
    gates = [int(l.split(",")[1]) for _, l in _rx(rnd, "GATE,")]
    jumps = [(a, b) for a, b in zip(gates, gates[1:]) if abs(b - a) > GATE_STEP_MAX]
    res.append((not jumps, f"柵欄每步 ≤ {GATE_STEP_MAX}°（{'跳動 %d→%d' % jumps[0] if jumps else '平順'}）"))
    # R1.2：去掉每秒重送的重複值；警示期間（第一個到最後一個非 0,0 之間）只在 1,0 與 0,1 間切換
    vals = [l for _, l in _rx(rnd, "LAMP,")]
    changes = [v for i, v in enumerate(vals) if i == 0 or v != vals[i - 1]]
    on = [i for i, v in enumerate(changes) if v != "LAMP,0,0"]
    active = changes[on[0]:on[-1] + 1] if on else []
    ok = len(active) >= 3 and all(v in ("LAMP,1,0", "LAMP,0,1") for v in active)
    shown = " → ".join(v[5:] for v in active[:5]) + (" …" if len(active) > 5 else "")
    res.append((ok, f"警示燈左右交替（{shown or '沒有亮'}）"))


def _tof_gap(rnd, res):
    tofs = [t for t, _ in _tx(rnd, "TOF,")]
    if len(tofs) < 2:
        res.append((False, "模擬器沒有持續送 TOF"))
        return
    gap, at = max((b - a, a) for a, b in zip(tofs, tofs[1:]))
    res.append((gap / 1e6 < TOF_GAP_MAX_S,
                f"模擬器送 TOF 間隔最大 {gap / 1e6:.3f} s（< {TOF_GAP_MAX_S} s；回合第 {_secs(rnd.rows[0][0], at):.1f} s）"))


def _seq_check(res, states, want, what):
    got = [s for _, s in states]
    while got and got[0] == "IDLE":
        got = got[1:]
    res.append((got == want, f"{what}：{' → '.join(got) or '無'}"))


def _warn_timing(rnd, res, states):
    w = next((t for t, s in states if s == "WARNING"), None)
    m = next((t for t, s in states if s == "MONITOR" and w is not None and t > w), None)
    ok = w is not None and m is not None and WARN_MIN_S <= _secs(w, m) <= WARN_MAX_S
    res.append((ok, f"WARNING → MONITOR {_secs(w, m):.3f} s" if ok or (w and m) else "WARNING → MONITOR 沒有發生"))


def _red_windows(rnd, start):
    """start 之後的每一段紅燈：[(開始, 結束)]。由 SIG,R 開始，到下一個 SIG,G 或 SIG,OFF 結束（沒有則到回合結束）；
    每秒重送的 SIG,R 不切出新的一段。"""
    out, cur = [], None
    for t, l in _rx(rnd, "SIG,"):
        if t < start:
            continue
        if l == "SIG,R" and cur is None:
            cur = t
        elif l in ("SIG,G", "SIG,OFF") and cur is not None:
            out.append((cur, t))
            cur = None
    if cur is not None:
        out.append((cur, float("inf")))
    return out


def _red_window_entry(rnd, res, start, allow_first=False):
    """start 之後每一段紅燈期間列車都沒有進入（TX IR,E,1）。12/20 前只檢查第一段。
    allow_first：放車太晚、列車已停不下時，第一段紅燈中進入不算失敗（R3.6：號誌維持紅燈直到列車離開）。"""
    wins = _red_windows(rnd, start)
    entries = [(i, t) for i, (a, b) in enumerate(wins) for t, _ in _tx(rnd, "IR,E,1") if a <= t < b]
    bad = [(i, t) for i, t in entries if not (allow_first and i == 0)]
    if bad:
        res.append((False, f"號誌紅燈期間列車進入，沒有停在停車線前（第 {bad[0][0] + 1} 段紅燈，共 {len(wins)} 段）"))
    elif entries:
        res.append((True, "列車在第 1 段紅燈進入：放車太晚、已來不及停，依 R3.6 號誌維持紅燈直到列車離開"))
    else:
        res.append((True, "號誌紅燈期間列車沒有進入，停在停車線前" + (f"（共 {len(wins)} 段紅燈）" if len(wins) > 1 else "")))


def _obstacle_checks(rnd, res, a1, need_detect):
    """受困判定沒有反覆切換（EVT,OBSTACLE 最多 1 次；12/20 C 階段手動受困時 3 次）；need_detect 時至少 1 次。"""
    obs = [t for t, _ in _rx(rnd, "EVT,OBSTACLE,")]
    when = "、".join(f"{_secs(a1, t):+.2f}" for t in obs) if a1 else ""
    res.append((len(obs) <= 1, f"受困判定沒有反覆切換（EVT,OBSTACLE {len(obs)} 次"
                + (f"：IR,A,1 後 {when} s）" if len(obs) > 1 and when else "）")))
    if need_detect:
        res.append((bool(obs), "偵測到受困（EVT,OBSTACLE）" if obs else "沒有偵測到受困（玩具車沒有放進平交道？）"))


def _gate_held_until_exit(rnd, res):
    """IR,A,1 到其後的 IR,X,0（車尾通過 X）之間，GATE 值不可變小（柵欄開始升起）。"""
    a1 = _first(_tx(rnd, "IR,A,1"))
    if a1 is None:
        return
    x0 = _first(_tx(rnd, "IR,X,0"), a1[0])
    end = x0[0] if x0 else float("inf")
    gs = [(t, int(l.split(",")[1])) for t, l in _rx(rnd, "GATE,") if t >= a1[0]]
    prev, raised = None, None
    for t, l in _rx(rnd, "GATE,"):
        g = int(l.split(",")[1])
        if prev is not None and g < prev and a1[0] <= t < end:
            raised = t
            break
        prev = g
    start = rnd.rows[0][0]
    x0_txt = f"IR,X,0 +{_secs(start, x0[0]):.2f} s" if x0 else "沒有 IR,X,0"
    if raised is None:
        ever = any(g < p for (_, p), (_, g) in zip(gs, gs[1:]))
        res.append((True, f"柵欄在列車完全離開（IR,X,0）後才升起（{x0_txt}）" if ever else "列車離開前柵欄沒有升起"))
    else:
        res.append((False, f"柵欄在列車完全離開前升起（升起 +{_secs(start, raised):.2f} s，{x0_txt}）"))


def check_round(rnd):
    res = []
    _common(rnd, res)
    states = _states(rnd)
    a1 = _first(_tx(rnd, "IR,A,1"))
    if rnd.name != "tof_fault":        # 情境 4 故意停送 TOF
        _tof_gap(rnd, res)
    _gate_held_until_exit(rnd, res)
    if rnd.name == "normal":
        _seq_check(res, states, ["WARNING", "MONITOR", "CROSSING", "IDLE"], "狀態順序")
        _warn_timing(rnd, res, states)
        g90, e1 = _first(_rx(rnd, "GATE,90")), _first(_tx(rnd, "IR,E,1"))
        res.append((g90 is not None and e1 is not None and g90[0] < e1[0], "柵欄放下後列車才進入"))
    elif rnd.name == "trapped":
        _seq_check(res, states, ["WARNING", "MONITOR", "EMERGENCY", "MONITOR", "CROSSING", "IDLE"], "狀態順序")
        _obstacle_checks(rnd, res, a1[0] if a1 else None, need_detect=False)
        # 只看 IR,A,1 之後進入 EMERGENCY 時的 SIG,R（FAILSAFE 時 SIG,R 每秒重送，不能拿來算）
        em = next((t for t, s in states if s == "EMERGENCY" and a1 and t >= a1[0]), None)
        red = _first(_rx(rnd, "SIG,R"), em) if em is not None else None
        if a1 and red:
            dt = _secs(a1[0], red[0])
            res.append((dt <= RED_DEADLINE_S, f"IR,A,1 → SIG,R {dt:.3f} s（上限 {RED_DEADLINE_S} s，餘裕 {RED_DEADLINE_S - dt:+.3f} s）"))
            _red_window_entry(rnd, res, red[0])
        else:
            res.append((False, "沒有收到 IR,A,1 之後進入 EMERGENCY 的 SIG,R" if a1 else "沒有收到 IR,A,1"))
    elif rnd.name == "trapped_manual":
        # 放車時間由操作的人決定：IR,A,1 → SIG,R 超過上限只顯示，不判失敗；此時第一段紅燈中進入屬 R3.6
        _obstacle_checks(rnd, res, a1[0] if a1 else None, need_detect=True)
        em = next((t for t, s in states if s == "EMERGENCY" and a1 and t >= a1[0]), None)
        red = _first(_rx(rnd, "SIG,R"), em) if em is not None else None
        late = False
        if a1 and red:
            dt = _secs(a1[0], red[0])
            late = dt > RED_DEADLINE_S
            res.append((True, f"IR,A,1 → SIG,R {dt:.3f} s（" + (
                f"超過 {RED_DEADLINE_S} s：放車太晚，列車已來不及在停車線前停下）" if late else
                f"上限 {RED_DEADLINE_S} s，餘裕 {RED_DEADLINE_S - dt:+.3f} s）")))
            _red_window_entry(rnd, res, red[0], allow_first=late)
        want = ["WARNING", "MONITOR", "EMERGENCY", "CROSSING", "IDLE"] if late else \
            ["WARNING", "MONITOR", "EMERGENCY", "MONITOR", "CROSSING", "IDLE"]
        _seq_check(res, states, want, "狀態順序")
    elif rnd.name == "emergency_button":
        btn = _first(_rx(rnd, "EVT,BUTTON,"))
        if btn is None:
            res.append((False, "沒有收到 EVT,BUTTON（沒有按按鈕）"))
        else:
            em = next((t for t, s in states if s == "EMERGENCY" and t >= btn[0]), None)
            red = _first(_rx(rnd, "SIG,R"), btn[0])
            ok = em is not None and red is not None and _secs(btn[0], red[0]) <= BUTTON_RED_MAX_S
            res.append((ok, f"EVT,BUTTON 後立即 EMERGENCY 與 SIG,R（{_secs(btn[0], red[0]) * 1000:.0f} ms）" if red else "按下後沒有 SIG,R"))
            if red:
                _red_window_entry(rnd, res, red[0])
        res.append((bool(states) and states[-1][1] == "IDLE", f"最後回到 IDLE（{states[-1][1] if states else '無'}）"))
    elif rnd.name == "tof_fault":
        fault = _first(_rx(rnd, "EVT,FAULT,"))
        if fault is None:
            res.append((False, "沒有收到 EVT,FAULT"))
        else:
            last_tof = [t for t, _ in _tx(rnd, "TOF,") if t < fault[0]]
            dt = _secs(last_tof[-1], fault[0]) if last_tof else -1
            res.append((FAULT_MIN_S <= dt <= FAULT_MAX_S, f"最後一筆 TOF → EVT,FAULT {dt:.3f} s（{FAULT_MIN_S}～{FAULT_MAX_S} s）"))
            after = [s for t, s in states if t >= fault[0]]
            res.append((after[:1] == ["FAILSAFE"] and set(after) == {"FAILSAFE"},
                        f"之後一直是 FAILSAFE（{' → '.join(after) or '無'}）"))
            res.append((_first(_rx(rnd, "SIG,R"), fault[0]) is not None, "號誌紅燈"))
            res.append((_first(_rx(rnd, "GATE,90"), fault[0]) is not None, "柵欄放下到 90°"))
    return res


def check_mqtt(rounds, mqtt):
    """每個 RX EVT 都要有 crossing/event（type、t_ms 相同）。"""
    have = {(m["type"], m["t_ms"]) for m in mqtt}
    evts = [l for r in rounds for _, k, l in r.rows if k == "RX" and re.match(r"^EVT,[A-Z_]+,\d+$", l)]
    missing = []
    for l in evts:
        _, name, t_us = l.split(",")
        if (name, int(t_us) // 1000) not in have:
            missing.append(l)
    n = len(evts) - len(missing)
    return [(not missing and bool(evts), f"MQTT crossing/event 對應 {n}/{len(evts)} 個 EVT"
             + (f"（缺 {missing[0]} 等 {len(missing)} 個）" if missing else ""))]


# ---------------------------------------------------------------- 即時提示

PROMPTS = {
    ("emergency_button", "TX", "IR,A,1"): "列車接近，請按按鈕",
    ("emergency_button", "RX", "STATE,EMERGENCY"): "請按住按鈕 2 秒解除",
    ("tof_fault", "RX", "STATE,FAILSAFE"): "進入 FAILSAFE，請看柵欄與號誌",
}


def prompt_for(scn, kind, line):
    """依目前回合與一行紀錄決定要唸的提示；不需提示時回傳 None。"""
    if kind == "SCN":
        _, name, how = (line.split(",") + ["", ""])[:3]
        if name == "emergency_button" and how == "start":
            return "情境 3 開始，列車接近時會提示按按鈕"
        return None
    if scn == "emergency_button" and kind == "RX" and line.startswith("EVT,BUTTON_LONG,"):
        return "可以放開"
    return PROMPTS.get((scn, kind, line))


class Prompter:
    """--follow 的提示狀態：記住目前的回合與上一個 STATE。
    Pico 每秒重送 STATE，只在狀態改變時提示；新回合開始時重設。"""

    def __init__(self):
        self.scn = None
        self.last_state = None

    def feed(self, kind, line):
        if kind == "RX" and line.startswith("STATE,"):
            if line == self.last_state:
                return None                 # 重送的相同狀態
            self.last_state = line
        msg = prompt_for(self.scn, kind, line)
        if kind == "SCN":
            _, name, how = (line.split(",") + ["", ""])[:3]
            self.scn = name if how == "start" else None
            self.last_state = None
        return msg


def say(text, quiet):
    print(f"🔔 {text}", flush=True)
    if quiet:
        return
    try:
        subprocess.Popen(["say", text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def follow(quiet):
    """等新的 run_*.csv 出現（或用最新的），逐行讀取並唸出提示；Ctrl-C 結束。"""
    start = time.time()
    print("等待模擬器開始寫紀錄（simulator/logs/run_*.csv）…", flush=True)
    path = None
    while path is None:
        new = [p for p in glob.glob(os.path.join(LOG_DIR, "run_*.csv")) if os.path.getmtime(p) >= start - 1]
        path = max(new, key=os.path.getmtime) if new else None
        if path is None:
            time.sleep(0.2)
    print(f"跟著 {path}", flush=True)
    prompter = Prompter()
    with open(path, newline="", encoding="ascii", errors="replace") as f:
        while True:
            line = f.readline()
            if not line:
                time.sleep(0.05)
                continue
            for t, kind, text in parse_run([line]):
                msg = prompter.feed(kind, text)
                if msg:
                    say(msg, quiet)


# ---------------------------------------------------------------- 主程式

def latest(pattern):
    files = glob.glob(os.path.join(LOG_DIR, pattern))
    return max(files, key=os.path.getmtime) if files else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", nargs="?", help="模擬器的 run_*.csv（預設 simulator/logs 最新的）")
    ap.add_argument("--mqtt", help="mqtt_logger 的 mqtt_*.csv")
    ap.add_argument("--follow", action="store_true", help="即時跟著最新的紀錄唸出提示")
    ap.add_argument("--quiet", action="store_true", help="只印出、不唸")
    args = ap.parse_args()
    if args.follow:
        try:
            follow(args.quiet)
        except KeyboardInterrupt:
            pass
        return
    path = args.run or latest("run_*.csv")
    if not path:
        sys.exit("找不到模擬器紀錄 simulator/logs/run_*.csv")
    with open(path, newline="", encoding="ascii", errors="replace") as f:
        rounds = split_rounds(parse_run(f))
    print(f"紀錄：{path}（{len(rounds)} 回合）")
    all_ok = bool(rounds)
    for i, rnd in enumerate(rounds, 1):
        res = check_round(rnd)
        ok = all(o for o, _ in res)
        all_ok &= ok
        print(f"\n{'✅' if ok else '❌'} 第 {i} 回合 {rnd.name}")
        for o, w in res:
            print(f"   {'✅' if o else '❌'} {w}")
    if args.mqtt:
        with open(args.mqtt, newline="", encoding="utf-8", errors="replace") as f:
            res = check_mqtt(rounds, parse_mqtt(f))
        print()
        for o, w in res:
            all_ok &= o
            print(f"{'✅' if o else '❌'} {w}")
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()

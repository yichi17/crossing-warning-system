#!/usr/bin/env python3
"""
serial_scenario.py — 實機情境測試（T11 起使用）

經 USB 序列埠對 Pico 送出 docs/protocol.md 的訊息（暫代模擬器），記錄每一行回傳與時間，
並依轉移表檢查 STATE、GATE、LAMP、SIG、EVT。只用 Python 標準函式庫（不需 pyserial）。

用法：
    python3 tools/serial_scenario.py [情境 ...] [--port /dev/cu.usbmodemXXXX] [--log 檔案] [--quiet]
    情境：ping demo1 demo2 demo3 demo3b demo3c all（預設 all = 全部）

    demo3、demo3b、demo3c 需要人按實體按鈕（T6a：再按一次並按住 2 秒解除）。
    每個動作開始時以 macOS 通知與語音提示（say），長按滿 2 秒時唸「可以放開」；--quiet 關閉提示。
    每個動作最多等 20 秒；動作之間請隔 3 秒以上，看到麵包板反應再做下一個動作。
      demo3 ：按住 3 秒（觸發，不應解除）→ 再按住 3 秒（解除 → IDLE）
      demo3b：短按（觸發）→ 短按（不應解除）→ 按住 3 秒（解除 → MONITOR，列車通過）
      demo3c：號誌轉紅後短按（標記）→ 按住 3 秒（解除 → MONITOR，車仍在時再次受困）

結束碼：全部通過為 0，否則為 1。
"""
import argparse
import glob
import os
import re
import select
import subprocess
import sys
import termios
import time
import tty

PROTOCOL_LINE = re.compile(
    r"^(STATE,(IDLE|WARNING|MONITOR|EMERGENCY|CROSSING|FAILSAFE)"
    r"|GATE,\d{1,3}"
    r"|LAMP,[01],[01]"
    r"|SIG,(R|G|OFF)"
    r"|EVT,[A-Z_]+,\d+"
    r"|PONG,\d+"
    r"|LOG,.*)$"
)


class Link:
    """序列埠連線：送出一行、收下所有完整的行（附收到的時間）。"""

    def __init__(self, port, log_file=None):
        self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        tty.setraw(self.fd)
        attrs = termios.tcgetattr(self.fd)
        attrs[4] = attrs[5] = termios.B115200  # USB CDC 不使用鮑率，設定只為與一般終端機一致
        termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        termios.tcflush(self.fd, termios.TCIFLUSH)
        self.t0 = time.monotonic()
        self.buf = b""
        self.lines = []  # (t, text)
        self.log = open(log_file, "w", encoding="utf-8") if log_file else None

    def now(self):
        return time.monotonic() - self.t0

    def _print(self, text):
        print(text, flush=True)
        if self.log:
            self.log.write(text + "\n")
            self.log.flush()

    def send(self, line):
        os.write(self.fd, (line + "\n").encode("ascii"))
        self._print(f"[{self.now():7.3f}] >>> {line}")

    def pump(self, seconds):
        """讀取 seconds 秒，回傳期間收到的新行。"""
        end = time.monotonic() + seconds
        new = []
        while True:
            remain = end - time.monotonic()
            if remain <= 0:
                break
            r, _, _ = select.select([self.fd], [], [], min(remain, 0.05))
            if not r:
                continue
            try:
                chunk = os.read(self.fd, 4096)
            except BlockingIOError:
                continue
            self.buf += chunk
            while b"\n" in self.buf:
                raw, self.buf = self.buf.split(b"\n", 1)
                text = raw.decode("ascii", errors="replace").rstrip("\r")
                item = (self.now(), text)
                self.lines.append(item)
                new.append(item)
                self._print(f"[{item[0]:7.3f}] <<< {text}")
        return new

    def close(self):
        os.close(self.fd)
        if self.log:
            self.log.close()


class Scenario:
    """一個情境：依序送出訊息並檢查回傳。"""

    def __init__(self, link, name):
        self.link = link
        self.name = name
        self.results = []  # (ok, 說明)
        self.mark = len(link.lines)
        self.mark_t = link.now()

    def check(self, ok, what):
        self.results.append((ok, what))
        self.link._print(f"          {'✅' if ok else '❌'} {what}")
        return ok

    def since_mark(self):
        return self.link.lines[self.mark:]

    def set_mark(self):
        """之後的 expect 只看這個時間點以後收到的行；經過時間也從這裡起算。"""
        self.mark = len(self.link.lines)
        self.mark_t = self.link.now()

    def send(self, line, settle=0.0):
        self.set_mark()
        self.link.send(line)
        if settle:
            self.link.pump(settle)

    def expect(self, text, timeout, what=None):
        """在 mark 之後、timeout 秒內收到完全相同的一行（或符合的 regex）。回傳收到的時間。"""
        pat = re.compile(text) if text.startswith("^") else None
        deadline = time.monotonic() + timeout
        while True:
            for t, line in self.since_mark():
                if (pat and pat.match(line)) or line == text:
                    self.check(True, f"{what or '收到 ' + line}（{t - self.mark_t:.3f} s）")
                    return t
            if time.monotonic() >= deadline:
                self.check(False, what or f"{timeout} s 內沒有收到 {text}")
                return None
            self.link.pump(min(0.1, max(0.0, deadline - time.monotonic())))

    def expect_absent(self, text, what):
        found = [line for _, line in self.since_mark() if line == text or line.startswith(text)]
        return self.check(not found, what)

    def wait_state(self, state, timeout):
        """不送訊息，等目前狀態（含每秒重送）為 state。"""
        self.set_mark()
        return self.expect(f"STATE,{state}", timeout, f"目前狀態為 {state}")

    def passed(self):
        return all(ok for ok, _ in self.results)


# ---------------------------------------------------------------- 檢查工具

def gate_values(lines):
    return [int(l.split(",")[1]) for _, l in lines if re.match(r"^GATE,\d+$", l)]


def check_gate_smooth(sc, lines, start, end, what):
    """R2.3：GATE 由 start 單調移動到 end，每步不超過 3°（忽略每秒重送的重複值）。"""
    vals = gate_values(lines)
    moves = [v for i, v in enumerate(vals) if i == 0 or v != vals[i - 1]]
    if start in moves:
        moves = moves[moves.index(start):]
    ok = bool(moves) and moves[-1] == end
    steps = list(zip(moves, moves[1:]))
    if ok:
        sign = 1 if end > start else -1
        ok = all(0 < (b - a) * sign <= 3 for a, b in steps)
    sc.check(ok, f"{what}：{start}° → {end}° 共 {len(steps)} 步，每步 ≤ 3°、方向一致")


def check_lamp_alternating(sc, lines, what):
    """R1.2：LAMP 在 1,0 與 0,1 之間交替，不會同時亮或同時滅（忽略重送的重複值）。"""
    vals = [l for _, l in lines if l.startswith("LAMP,")]
    changes = [v for i, v in enumerate(vals) if i == 0 or v != vals[i - 1]]
    ok = len(changes) >= 3 and all(v in ("LAMP,1,0", "LAMP,0,1") for v in changes)
    sc.check(ok, f"{what}：{' → '.join(changes[:6])}{' …' if len(changes) > 6 else ''}")


def check_all_lines_valid(sc, lines):
    bad = [l for _, l in lines if not PROTOCOL_LINE.match(l)]
    sc.check(not bad, f"所有回傳都符合協定格式（{len(lines)} 行，格式錯誤 {len(bad)} 行）"
             + (f"：{bad[:3]}" if bad else ""))


def to_idle(sc):
    """確認從 IDLE 開始；不是 IDLE 就中止此情境。"""
    sc.link.pump(0.3)
    return sc.wait_state("IDLE", 2.5) is not None


def pass_train(sc):
    """列車進入與離開：CROSSING → IDLE、柵欄平順升起、號誌綠、警示關（R2.2、R3.5／R3.6）。"""
    sc.send("IR,E,1")
    sc.expect("STATE,CROSSING", 0.5)
    sc.send("IR,E,0")
    begin = len(sc.link.lines)
    sc.send("IR,X,1")
    sc.expect(r"^EVT,IR_EXIT,\d+$", 0.5, "收到 EVT,IR_EXIT")
    sc.expect("STATE,IDLE", 0.5)
    sc.expect("SIG,G", 0.5)
    sc.expect("LAMP,0,0", 1.0)
    sc.expect("GATE,0", 1.5, "柵欄升起到 0°")
    check_gate_smooth(sc, sc.link.lines[begin:], 90, 0, "柵欄升起")
    sc.send("IR,X,0", settle=0.1)


# ---------------------------------------------------------------- 情境

def scenario_ping(link):
    sc = Scenario(link, "ping")
    sc.send("PING,5")
    sc.expect("PONG,5", 1.0)
    return sc


def scenario_demo1(link):
    sc = Scenario(link, "demo1 正常通過")
    if not to_idle(sc):
        return sc
    begin = len(link.lines)
    sc.send("IR,A,1")
    sc.expect(r"^EVT,IR_APPROACH,\d+$", 0.5, "收到 EVT,IR_APPROACH")
    t_warn = sc.expect("STATE,WARNING", 0.5)
    sc.expect("LAMP,1,0", 0.5, "警示燈立即亮起（左）")
    sc.send("IR,A,0")
    sc.set_mark()
    t_mon = sc.expect("STATE,MONITOR", 3.8)
    if t_warn is not None and t_mon is not None:
        sc.check(2.9 <= t_mon - t_warn <= 3.3, f"WARNING → MONITOR 間隔 {t_mon - t_warn:.3f} s（約 3 s，R2.1）")
    sc.expect("GATE,90", 1.0)
    check_lamp_alternating(sc, link.lines[begin:], "警示燈左右交替")
    check_gate_smooth(sc, link.lines[begin:], 0, 90, "柵欄放下")
    sc.expect_absent("STATE,EMERGENCY", "沒有進入 EMERGENCY")
    pass_train(sc)
    sc.set_mark()
    link.pump(1.5)  # 回到 IDLE 後的重送
    check_all_lines_valid(sc, link.lines[begin:])
    return sc


def scenario_demo2(link):
    sc = Scenario(link, "demo2 車輛受困")
    if not to_idle(sc):
        return sc
    begin = len(link.lines)
    sc.send("IR,A,1")
    sc.expect("STATE,WARNING", 0.5)
    sc.send("IR,A,0")
    sc.set_mark()
    sc.expect("STATE,MONITOR", 3.8)
    link.pump(0.8)  # 等柵欄放下
    sc.set_mark()
    for _ in range(3):
        link.send("TOF,900")
        link.pump(0.05)
    link.pump(0.2)
    sc.expect_absent("STATE,EMERGENCY", "淨空讀值不觸發緊急")
    sc.set_mark()
    for _ in range(3):
        link.send("TOF,100")
        link.pump(0.05)
    sc.expect(r"^EVT,OBSTACLE,\d+$", 0.5, "第 3 筆受困讀值後收到 EVT,OBSTACLE（R3.1）")
    sc.expect("STATE,EMERGENCY", 0.5)
    sc.expect("SIG,R", 0.5)
    sc.set_mark()
    for _ in range(3):
        link.send("TOF,900")
        link.pump(0.05)
    sc.expect(r"^EVT,CLEAR,\d+$", 0.5, "第 3 筆淨空讀值後收到 EVT,CLEAR（R3.3）")
    sc.expect("STATE,MONITOR", 0.5)
    sc.expect("SIG,G", 0.5)
    pass_train(sc)
    check_all_lines_valid(sc, link.lines[begin:])
    return sc


# ---------------------------------------------------------------- 提示（macOS 語音與通知）

NOTIFY = True  # --quiet 關閉
_VOICE = None  # 第一次提示時查詢一次可用的中文語音


def notify(text):
    """跳出 macOS 通知、播放提示音並唸出 text；不等語音結束，失敗時略過（不影響測試結果）。"""
    if not NOTIFY:
        return
    try:
        subprocess.run(["osascript", "-e",
                        f'display notification "{text}" with title "Pico 情境測試" sound name "Glass"'],
                       capture_output=True, timeout=3)
        global _VOICE
        if _VOICE is None:
            voices = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=3).stdout
            _VOICE = next((n for n in ("Meijia", "Tingting", "Sinji") if n in voices), "")
        subprocess.Popen(["say"] + (["-v", _VOICE] if _VOICE else []) + [text],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        pass


# ---------------------------------------------------------------- 按鈕（T6a：長按解除，R4.4、R4.5）

BTN = r"^EVT,BUTTON,(\d+)$"
LONG = r"^EVT,BUTTON_LONG,(\d+)$"


def find_line(link, start, pattern):
    for i in range(start, len(link.lines)):
        m = re.match(pattern, link.lines[i][1])
        if m:
            return i, m
    return None, None


def wait_press(sc, since, prompt, what, speak, ack="收到"):
    """從第 since 行起等使用者按下按鈕（最多 20 秒）；mark 移到 EVT,BUTTON 這一行，回傳 (行號, t_us)。
    speak 為唸出的提示；收到按壓時唸 ack（長按的動作傳 None，改由 expect_long 唸「可以放開」）。"""
    sc.link._print(f"          ⏳ {prompt}")
    notify(speak)
    sc.mark, sc.mark_t = since, sc.link.now()
    if sc.expect(BTN, 20.0, what) is None:
        notify("沒有收到按鈕")
        return None
    if ack:
        notify(ack)
    i, m = find_line(sc.link, since, BTN)
    sc.mark, sc.mark_t = i, sc.link.lines[i][0]
    return i, int(m.group(1))


def expect_long(sc, press_us, what):
    """mark 之後 4 秒內收到 EVT,BUTTON_LONG，且與按下的 t_us 相差約 BUTTON_LONG_PRESS_MS；mark 移到該行。"""
    if sc.expect(LONG, 4.0, what) is None:
        return None
    notify("可以放開")
    i, m = find_line(sc.link, sc.mark, LONG)
    dt = (int(m.group(1)) - press_us) / 1e6
    sc.check(1.98 <= dt <= 2.10, f"按下到長按 {dt:.3f} s（約 2 s，R4.4）")
    sc.mark, sc.mark_t = i, sc.link.lines[i][0]
    return i


def expect_no_release(sc, what):
    """mark 之後沒有離開 EMERGENCY。"""
    left = [l for _, l in sc.since_mark() if l.startswith("STATE,") and l != "STATE,EMERGENCY"]
    sc.check(not left, what + (f"：{left[0]}" if left else ""))


def scenario_demo3(link):
    sc = Scenario(link, "demo3 緊急按鈕（IDLE 按下、長按解除）")
    if not to_idle(sc):
        return sc
    begin = len(link.lines)
    r = wait_press(sc, begin, "動作 1：按住按鈕約 3 秒再放開（觸發緊急；這次長按不應解除）", "動作 1：收到 EVT,BUTTON",
                   "動作 1，按住按鈕，聽到可以放開再放開", ack=None)
    if r is None:
        return sc
    pressed, press_us = r
    sc.expect("STATE,EMERGENCY", 0.5)
    sc.expect("SIG,R", 0.5)
    sc.expect("LAMP,1,0", 0.5, "警示燈立即亮起（左）")
    sc.expect("GATE,90", 1.5, "柵欄放下到 90°（R4.1）")
    check_gate_smooth(sc, link.lines[pressed:], 0, 90, "柵欄放下")
    if expect_long(sc, press_us, "動作 1：按住 2 秒後收到 EVT,BUTTON_LONG") is not None:
        link.pump(1.0)
        expect_no_release(sc, "觸發的那次按壓按住超過 2 秒也不解除（R4.4）")
    check_lamp_alternating(sc, link.lines[pressed:], "警示燈左右交替")

    r = wait_press(sc, sc.mark + 1, "動作 2：再按住按鈕約 3 秒（解除）", "動作 2：收到 EVT,BUTTON",
                   "動作 2，再按住按鈕，聽到可以放開再放開", ack=None)
    if r is None:
        return sc
    if expect_long(sc, r[1], "動作 2：按住 2 秒後收到 EVT,BUTTON_LONG") is None:
        return sc
    released = sc.mark
    sc.expect("STATE,IDLE", 0.5, "解除後回到 IDLE（沒有列車，R4.5）")
    sc.expect("SIG,G", 0.5)
    sc.expect("LAMP,0,0", 1.0, "警示關閉")
    sc.expect("GATE,0", 1.5, "柵欄升起到 0°")
    check_gate_smooth(sc, link.lines[released:], 90, 0, "柵欄升起")
    check_all_lines_valid(sc, link.lines[begin:])
    return sc


def scenario_demo3b(link):
    sc = Scenario(link, "demo3b 列車接近中按下按鈕")
    if not to_idle(sc):
        return sc
    begin = len(link.lines)
    sc.send("IR,A,1")
    sc.expect("STATE,WARNING", 0.5)
    sc.send("IR,A,0")
    r = wait_press(sc, begin, "動作 1：警示燈開始閃後，短按一下按鈕", "動作 1：收到 EVT,BUTTON",
                   "動作 1，短按一下按鈕")
    if r is None:
        return sc
    sc.expect("STATE,EMERGENCY", 0.5)
    sc.expect("SIG,R", 0.5)
    sc.expect("GATE,90", 1.5, "柵欄放下到 90°（R4.1）")

    r = wait_press(sc, r[0] + 1, "動作 2：再短按一下（不應解除）", "動作 2：收到 EVT,BUTTON",
                   "動作 2，再短按一下")
    if r is None:
        return sc
    link.pump(3.0)
    sc.expect_absent("EVT,BUTTON_LONG", "短按不產生 EVT,BUTTON_LONG")
    expect_no_release(sc, "短按不解除（R4.4）")

    r = wait_press(sc, r[0] + 1, "動作 3：按住按鈕約 3 秒（解除）", "動作 3：收到 EVT,BUTTON",
                   "動作 3，按住按鈕，聽到可以放開再放開", ack=None)
    if r is None:
        return sc
    if expect_long(sc, r[1], "動作 3：按住 2 秒後收到 EVT,BUTTON_LONG") is None:
        return sc
    sc.expect("STATE,MONITOR", 0.5, "解除後進入 MONITOR（列車接近中，R4.5）")
    sc.expect("SIG,G", 0.5, "號誌轉綠，列車可以前進")
    link.pump(1.2)
    sc.expect_absent("LAMP,0,0", "警示維持開啟")
    gates = set(gate_values(sc.since_mark()))
    sc.check(gates <= {90}, f"柵欄維持放下（{sorted(gates)}）")
    pass_train(sc)
    check_all_lines_valid(sc, link.lines[begin:])
    return sc


def send_tof(link, mm, n=3):
    for _ in range(n):
        link.send(f"TOF,{mm}")
        link.pump(0.05)


def scenario_demo3c(link):
    sc = Scenario(link, "demo3c 受困後按下按鈕、長按解除")
    if not to_idle(sc):
        return sc
    begin = len(link.lines)
    sc.send("IR,A,1")
    sc.expect("STATE,WARNING", 0.5)
    sc.send("IR,A,0")
    sc.set_mark()
    sc.expect("STATE,MONITOR", 3.8)
    link.pump(0.8)
    sc.set_mark()
    send_tof(link, 100)
    sc.expect(r"^EVT,OBSTACLE,\d+$", 0.5, "受困：收到 EVT,OBSTACLE")
    sc.expect("STATE,EMERGENCY", 0.5)
    sc.expect("SIG,R", 0.5)

    r = wait_press(sc, sc.mark, "動作 1：號誌轉紅後，短按一下按鈕（標記為按鈕觸發）", "動作 1：收到 EVT,BUTTON",
                   "動作 1，短按一下按鈕")
    if r is None:
        return sc
    link.pump(1.0)
    sc.set_mark()
    send_tof(link, 900)
    sc.expect(r"^EVT,CLEAR,\d+$", 0.5, "淨空：收到 EVT,CLEAR")
    link.pump(0.3)
    expect_no_release(sc, "按鈕標記後 EV_CLEAR 不解除（R4.3）")
    send_tof(link, 100)  # 車又回來：濾波器停在「已判定受困」，EMERGENCY 中的 EV_OBSTACLE 被忽略
    link.pump(0.3)

    r = wait_press(sc, r[0] + 1, "動作 2：按住按鈕約 3 秒（解除）", "動作 2：收到 EVT,BUTTON",
                   "動作 2，按住按鈕，聽到可以放開再放開", ack=None)
    if r is None:
        return sc
    if expect_long(sc, r[1], "動作 2：按住 2 秒後收到 EVT,BUTTON_LONG") is None:
        return sc
    sc.expect("STATE,MONITOR", 0.5, "解除後進入 MONITOR（列車接近中，R4.5）")
    sc.expect("SIG,G", 0.5)
    link.pump(0.5)
    sc.set_mark()
    send_tof(link, 100)
    sc.expect(r"^EVT,OBSTACLE,\d+$", 0.5, "車仍在：受困偵測重新計數，第 3 筆再次收到 EVT,OBSTACLE")
    sc.expect("STATE,EMERGENCY", 0.5)
    sc.expect("SIG,R", 0.5)
    sc.set_mark()
    send_tof(link, 900)
    sc.expect(r"^EVT,CLEAR,\d+$", 0.5, "車離開：收到 EVT,CLEAR")
    sc.expect("STATE,MONITOR", 0.5, "受困觸發的緊急狀態自動解除（R3.3）")
    sc.expect("SIG,G", 0.5)
    pass_train(sc)
    check_all_lines_valid(sc, link.lines[begin:])
    return sc


SCENARIOS = {"ping": scenario_ping, "demo1": scenario_demo1, "demo2": scenario_demo2,
             "demo3": scenario_demo3, "demo3b": scenario_demo3b, "demo3c": scenario_demo3c}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenarios", nargs="*", default=["all"])
    ap.add_argument("--port")
    ap.add_argument("--log")
    ap.add_argument("--quiet", action="store_true", help="不跳通知、不唸語音提示")
    args = ap.parse_args()
    global NOTIFY
    NOTIFY = not args.quiet

    names = []
    for n in args.scenarios:
        names += list(SCENARIOS) if n == "all" else [n]
    for n in names:
        if n not in SCENARIOS:
            ap.error(f"未知的情境：{n}")

    port = args.port or next(iter(sorted(glob.glob("/dev/cu.usbmodem*"))), None)
    if not port:
        sys.exit("找不到 /dev/cu.usbmodem*：Pico 是否已接上並執行 crossing.uf2？")

    link = Link(port, args.log)
    link._print(f"序列埠 {port}；情境：{' '.join(names)}")
    link.pump(1.5)  # 讀掉開啟前殘留的輸出，並收到一次定期重送
    results = []
    try:
        for n in names:
            link._print(f"\n===== {n}")
            results.append(SCENARIOS[n](link))
    finally:
        link.close()
        if any(n.startswith("demo3") for n in names):
            notify("測試結束")

    print("\n===== 結果")
    for sc in results:
        bad = [w for ok, w in sc.results if not ok]
        print(f"{'✅' if sc.passed() else '❌'} {sc.name}：{len(sc.results) - len(bad)}/{len(sc.results)} 項通過")
        for w in bad:
            print(f"     ❌ {w}")
    sys.exit(0 if all(sc.passed() for sc in results) else 1)


if __name__ == "__main__":
    main()

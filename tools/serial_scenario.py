#!/usr/bin/env python3
"""
serial_scenario.py — 實機情境測試（T11 起使用）

經 USB 序列埠對 Pico 送出 docs/protocol.md 的訊息（暫代模擬器），記錄每一行回傳與時間，
並依轉移表檢查 STATE、GATE、LAMP、SIG、EVT。只用 Python 標準函式庫（不需 pyserial）。

用法：
    python3 tools/serial_scenario.py [情境 ...] [--port /dev/cu.usbmodemXXXX] [--log 檔案] [--quiet] [--reboot] [--net-off | --net-boot-off]
    情境：ping demo1 demo2 demo2b demo3 demo3b demo3c demo4 stuck
          all = ping demo1 demo2 demo2b demo3 demo3b demo3c（預設）；demo4、stuck 需另外指定且必須放在最後

    demo2b（12/20，受困判定的遲滯區間：受困 < 300、解除 >= 320）：不需人操作，約 35 秒。
      雜訊讀值以固定種子產生（σ = 5，與模擬器相同），送出前先確認序列能區分有／沒有遲滯的韌體。
      P1 MONITOR 讀值 300（1 s）→ 不受困          P2 MONITOR 平均 310 的雜訊（5 s）→ 不受困
      P3 讀值 100 → 受困、EMERGENCY               P4 平均 305 的雜訊（10 s）→ 不解除（C 階段手動受困的情況）
      P5 讀值 319（1 s）→ 不解除                   P6 平均 500 的雜訊（10 s）→ 剛好解除 1 次、之後不再受困
      P7 讀值 100 → 受困；320 → 解除               P8 列車通過 → IDLE

    ToF（T12，R5.1）：和模擬器一樣，連線期間每 50 ms 持續送出 TOF（無車時 8190），
    只在 >>> 顯示數值改變。超過 500 ms 沒有讀值 Pico 就進入 FAILSAFE，只能重新開機解除，
    因此腳本結束、停止送 TOF 後 Pico 會停在 FAILSAFE；下次執行請加 --reboot。
    --reboot：開始前執行 picotool reboot -f 重新開機（一般開機，不算 watchdog 重新開機），回到 IDLE。
      demo4：停止送 TOF → 約 0.5 s 後 EVT,FAULT、FAILSAFE；之後的事件全部忽略（R5.1、R5.4）
      stuck：需燒錄 build-stuck/crossing.uf2 並加 --reboot。開機 15 秒後 CrossingTask 停住 →
             LOG,FATAL,heartbeat,crossing → watchdog 重新開機 → FAILSAFE，柵欄維持放下（R5.2、R5.3）；
             停住時唸「請看柵欄」、重新開機時唸「正在重新開機」，方便觀察柵欄沒有先升起

    demo3、demo3b、demo3c 需要人按實體按鈕（T6a：再按一次並按住 2 秒解除）。
    每個動作開始時以 macOS 通知與語音提示（say），長按滿 2 秒時唸「可以放開」；--quiet 關閉提示。
    每個動作最多等 20 秒；動作之間請隔 3 秒以上，看到麵包板反應再做下一個動作。
      demo3 ：按住 3 秒（觸發，不應解除）→ 再按住 3 秒（解除 → IDLE）
      demo3b：短按（觸發）→ 短按（不應解除）→ 按住 3 秒（解除 → MONITOR，列車通過）
      demo3c：號誌轉紅後短按（標記）→ 按住 3 秒（解除 → MONITOR，車仍在時再次受困）

    --net-off（T13，R6.3 斷網測試；需燒錄有 comm_secrets.h 的版本）：
      開始前等 LOG,comm,up（最多 60 s）→ 提示「請關掉手機熱點」，等 LOG,comm,wifi_down／mqtt_down（最多 60 s）
      → 在斷網、CommTask 不斷重試的情況下執行情境 → 提示「請打開手機熱點，並停在個人熱點設定畫面」，
      等 LOG,comm,up（最多 120 s）。iPhone 熱點重新開啟後只在該畫面打開時讓 Pico 找到（見 design.md）。
      全程不應出現 LOG,FATAL 或 boot=watchdog。
    --net-boot-off（T13，開機時沒有網路；需同時加 --reboot）：
      重新開機前提示「請關掉手機熱點」，等筆電的 en0 失去 IP（最多 60 s）→ 重新開機 → 確認 Pico 連不上
      （LOG,comm,wifi_fail／wifi_down，且沒有 comm,up）→ 執行情境 → 提示打開熱點並停在個人熱點設定畫面，
      等 LOG,comm,up（最多 120 s）。全程不應出現 LOG,FATAL 或 boot=watchdog。

結束碼：全部通過為 0，否則為 1。
"""
import argparse
import collections
import glob
import os
import random
import re
import select
import statistics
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


TOF_PERIOD = 0.05   # 與模擬器相同：每 50 ms 一筆
TOF_NO_CAR = 8190   # 無車時的讀值
TOF_NOISE_SIGMA = 5  # 與模擬器相同的雜訊

# 受困判定（必須與 firmware/src/core/config.h 相同；test_serial_scenario.py 會比對）
OBSTACLE_THRESHOLD_MM = 300  # 受困：連續 N 筆 <  此值
OBSTACLE_CLEAR_MM = 320      # 解除：連續 N 筆 >= 此值
OBSTACLE_CONFIRM_N = 3

# demo2b 的雜訊序列：名稱 → (條件, 平均, σ, 筆數, 種子)；種子選定後固定，每次執行送出相同的序列
DEMO2B_SERIES = {
    "P2": ("band_absent", 310, TOF_NOISE_SIGMA, 100, 0),
    "P4": ("band_present", 305, TOF_NOISE_SIGMA, 200, 1375),  # 沒有遲滯的韌體會反覆解除 5 次
    "P6": ("far", 500, TOF_NOISE_SIGMA, 200, 0),
}


def noise_series(mean, sigma, n, seed):
    """與模擬器相同的雜訊模型：高斯、四捨五入、下限 0。使用獨立的亂數產生器，不影響全域 random。"""
    rnd = random.Random(seed)
    return [max(0, round(rnd.gauss(mean, sigma))) for _ in range(n)]


def _has_run(series, pred, k=OBSTACLE_CONFIRM_N):
    """是否有連續 k 筆符合 pred。"""
    run = 0
    for v in series:
        run = run + 1 if pred(v) else 0
        if run >= k:
            return True
    return False


def check_series(series, kind):
    """確認 demo2b 的序列有意義；回傳問題清單（空清單表示符合）。
    band_present：已受困時送出。必須有連續 N 筆 >= 受困門檻、也有連續 N 筆 < 受困門檻
                  （沒有遲滯的韌體一定會反覆解除／受困），且不能有連續 N 筆 >= 解除門檻（正確的韌體也會解除）。
    band_absent： 未受困時送出。不能有連續 N 筆 < 受困門檻。
    far：         全部 >= 解除門檻（第 N 筆一定解除、之後不會再受困）。"""
    th, cl, n = OBSTACLE_THRESHOLD_MM, OBSTACLE_CLEAR_MM, OBSTACLE_CONFIRM_N
    bad = []
    if kind == "band_present":
        if not _has_run(series, lambda v: v >= th):
            bad.append(f"沒有連續 {n} 筆 >= {th}（無法驗證不會反覆解除）")
        if not _has_run(series, lambda v: v < th):
            bad.append(f"沒有連續 {n} 筆 < {th}（無法驗證不會反覆受困）")
        if _has_run(series, lambda v: v >= cl):
            bad.append(f"有連續 {n} 筆 >= {cl}（正確的韌體也會解除）")
    elif kind == "band_absent":
        if _has_run(series, lambda v: v < th):
            bad.append(f"有連續 {n} 筆 < {th}（正確的韌體也會判定受困）")
    elif kind == "far":
        if min(series) < cl:
            bad.append(f"有讀值 < {cl}（最小 {min(series)}）")
    else:
        raise ValueError(f"未知的序列條件：{kind}")
    return bad


class LinkLost(Exception):
    """序列埠中斷（Pico 重新開機或 USB 拔除）。"""


def open_port(port):
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    tty.setraw(fd)
    attrs = termios.tcgetattr(fd)
    attrs[4] = attrs[5] = termios.B115200  # USB CDC 不使用鮑率，設定只為與一般終端機一致
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    termios.tcflush(fd, termios.TCIFLUSH)
    return fd


class Link:
    """序列埠連線：送出一行、收下所有完整的行（附收到的時間），並每 50 ms 持續送出 TOF。"""

    def __init__(self, port, log_file=None):
        self.port = port
        self.fd = open_port(port)
        self.t0 = time.monotonic()
        self.buf = b""
        self.lines = []  # (t, text)
        self.log = open(log_file, "w", encoding="utf-8") if log_file else None
        self.tof_mm = None       # 目前持續送出的讀值；None：不送 TOF
        self.tof_queue = collections.deque()  # set_tof_series 尚未送出的讀值
        self.tof_next = 0.0      # 下一筆的時間（monotonic）
        self.tof_last_sent = None  # 最後一筆送出的時間（now()）

    def set_tof(self, mm):
        """改變持續送出的 TOF 讀值（None 為停止）；新的值立即送出第一筆。會取消尚未送完的序列。"""
        if mm == self.tof_mm and not self.tof_queue:
            return
        self.tof_queue.clear()
        self.tof_mm = mm
        self._print(f"[{self.now():7.3f}] >>> " + (f"TOF,{mm}（之後每 50 ms 持續送出）" if mm is not None
                                                  else "（停止送 TOF）"))
        self.tof_next = time.monotonic()
        self._tick_tof()

    def set_tof_series(self, values, label=""):
        """每 50 ms 依序送出 values，送完後持續送最後一個值（避免 ToF 逾時）；第一筆立即送出。"""
        values = list(values)
        if not values:
            raise ValueError("序列不能是空的")
        self._print(f"[{self.now():7.3f}] >>> TOF 雜訊序列{'（' + label + '）' if label else ''}："
                    f"平均 {statistics.mean(values):.1f}、σ {statistics.pstdev(values):.1f}、"
                    f"範圍 {min(values)}～{max(values)}、共 {len(values)} 筆（之後持續送 {values[-1]}）")
        self.tof_queue = collections.deque(values)
        self.tof_next = time.monotonic()
        self._tick_tof()

    def _tick_tof(self):
        if (self.tof_mm is None and not self.tof_queue) or time.monotonic() < self.tof_next:
            return
        if self.tof_queue:
            self.tof_mm = self.tof_queue.popleft()
        try:
            os.write(self.fd, f"TOF,{self.tof_mm}\n".encode("ascii"))
        except OSError as e:
            raise LinkLost(e)
        self.tof_last_sent = self.now()
        self.tof_next += TOF_PERIOD
        if self.tof_next < time.monotonic():  # 落後超過一個週期：從現在重新排
            self.tof_next = time.monotonic() + TOF_PERIOD

    def reconnect(self, timeout):
        """序列埠中斷後等它重新出現並開啟；回傳是否成功。"""
        try:
            os.close(self.fd)
        except OSError:
            pass
        self.buf = b""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            time.sleep(0.2)
            if not os.path.exists(self.port):
                continue
            try:
                self.fd = open_port(self.port)
            except OSError:
                continue
            self._print(f"[{self.now():7.3f}] ... 序列埠已重新連線")
            return True
        return False

    def now(self):
        return time.monotonic() - self.t0

    def _print(self, text):
        print(text, flush=True)
        if self.log:
            self.log.write(text + "\n")
            self.log.flush()

    def send(self, line):
        try:
            os.write(self.fd, (line + "\n").encode("ascii"))
        except OSError as e:
            raise LinkLost(e)
        self._print(f"[{self.now():7.3f}] >>> {line}")

    def pump(self, seconds):
        """讀取 seconds 秒，回傳期間收到的新行。"""
        end = time.monotonic() + seconds
        new = []
        while True:
            self._tick_tof()
            remain = end - time.monotonic()
            if remain <= 0:
                break
            wait = min(remain, TOF_PERIOD)
            if self.tof_mm is not None:
                wait = min(wait, max(0.0, self.tof_next - time.monotonic()))
            try:
                r, _, _ = select.select([self.fd], [], [], wait)
                if not r:
                    continue
                chunk = os.read(self.fd, 4096)
            except BlockingIOError:
                continue
            except OSError as e:
                raise LinkLost(e)
            if not chunk:  # 裝置消失時 read 回傳 0 位元組
                raise LinkLost("EOF")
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
        try:
            os.close(self.fd)
        except OSError:
            pass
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

    def expect_count(self, pattern, n, what):
        """mark 之後符合 pattern（regex）的行剛好 n 行。"""
        pat = re.compile(pattern)
        c = sum(1 for _, line in self.since_mark() if pat.match(line))
        return self.check(c == n, f"{what}：{c} 次（應為 {n} 次）")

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
    sc.link.set_tof(TOF_NO_CAR)
    sc.link.pump(0.3)
    if sc.wait_state("IDLE", 2.5) is not None:
        return True
    if any(l == "STATE,FAILSAFE" for _, l in sc.link.lines[-40:]):
        sc.link._print("          ⚠️  Pico 停在 FAILSAFE（只能重新開機解除）：請加 --reboot 再執行")
    return False


def pass_train(sc):
    """列車進入與離開：CROSSING → IDLE、柵欄平順升起、號誌綠、警示關（R2.2、R3.5／R3.6）。
    X 光束遮斷（車頭到達出口）時列車仍在平交道上；恢復（車尾通過）才算完全離開（12/19 修改）。"""
    sc.send("IR,E,1")
    sc.expect("STATE,CROSSING", 0.5)
    sc.send("IR,E,0")
    sc.send("IR,X,1", settle=0.5)
    sc.expect_absent("EVT,IR_EXIT", "X 遮斷（車頭到達出口）時沒有 EVT,IR_EXIT")
    sc.expect_absent("STATE,IDLE", "X 遮斷時仍在 CROSSING")
    gates = set(gate_values(sc.since_mark()))
    sc.check(gates <= {90}, f"X 遮斷時柵欄維持放下（{sorted(gates) or '無變化'}）")
    begin = len(sc.link.lines)
    sc.send("IR,X,0")
    sc.expect(r"^EVT,IR_EXIT,\d+$", 0.5, "X 恢復（車尾通過）後收到 EVT,IR_EXIT")
    sc.expect("STATE,IDLE", 0.5)
    sc.expect("SIG,G", 0.5)
    sc.expect("LAMP,0,0", 1.0)
    sc.expect("GATE,0", 1.5, "柵欄升起到 0°")
    check_gate_smooth(sc, sc.link.lines[begin:], 90, 0, "柵欄升起")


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
    send_tof(link, 900)
    link.pump(0.2)
    sc.expect_absent("STATE,EMERGENCY", "淨空讀值不觸發緊急")
    sc.set_mark()
    send_tof(link, 100)
    sc.expect(r"^EVT,OBSTACLE,\d+$", 0.5, "第 3 筆受困讀值後收到 EVT,OBSTACLE（R3.1）")
    sc.expect("STATE,EMERGENCY", 0.5)
    sc.expect("SIG,R", 0.5)
    sc.set_mark()
    send_tof(link, 900)
    sc.expect(r"^EVT,CLEAR,\d+$", 0.5, "第 3 筆淨空讀值後收到 EVT,CLEAR（R3.3）")
    sc.expect("STATE,MONITOR", 0.5)
    sc.expect("SIG,G", 0.5)
    pass_train(sc)
    check_all_lines_valid(sc, link.lines[begin:])
    return sc


# ---------------------------------------------------------------- 提示（macOS 語音與通知）

NOTIFY = True  # --quiet 關閉
_VOICE = ""    # 中文語音；連線前由 find_voice() 查詢（查詢會阻塞，不能在送 TOF 期間進行）


def find_voice():
    global _VOICE
    try:
        voices = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=5).stdout
        _VOICE = next((n for n in ("Meijia", "Tingting", "Sinji") if n in voices), "")
    except (OSError, subprocess.SubprocessError):
        _VOICE = ""


def notify(text):
    """跳出 macOS 通知、播放提示音並唸出 text；不等語音結束，失敗時略過（不影響測試結果）。"""
    if not NOTIFY:
        return
    try:
        # 不等待：阻塞超過 0.5 s 會讓 TOF 中斷而進入 FAILSAFE（R5.1）
        subprocess.Popen(["osascript", "-e",
                          f'display notification "{text}" with title "Pico 情境測試" sound name "Glass"'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.Popen(["say"] + (["-v", _VOICE] if _VOICE else []) + [text],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        pass


# ---------------------------------------------------------------- 斷網測試（T13，R6.3）

COMM_UP = r"^LOG,(comm,up|alive,.*,comm=up,.*)$"
COMM_DOWN = r"^LOG,comm,(wifi_down|mqtt_down)$"


def net_wait_up(link, name, prompt, timeout):
    """等 CommTask 連上 broker；prompt 不為 None 時先提示。從現在起算（不看之前的行）。"""
    sc = Scenario(link, name)
    if prompt:
        sc.link._print(f"          ⏳ {prompt}")
        notify(prompt)
    if sc.expect(COMM_UP, timeout, f"CommTask 連上 MQTT（{timeout:.0f} s 內）") is not None and prompt:
        notify("已重新連線")
    return sc


def net_wait_down(link):
    sc = Scenario(link, "net_off")
    sc.link._print("          ⏳ 請關掉手機熱點")
    notify("請關掉手機熱點")
    if sc.expect(COMM_DOWN, 60.0, "CommTask 偵測到斷線（60 s 內）") is not None:
        notify("已斷線，開始測試")
    return sc


def laptop_wait_offline(timeout=60.0):
    """等筆電的 en0 沒有 IP（熱點已關）。在開始送 TOF 之前呼叫，可以阻塞。"""
    print("          ⏳ 請關掉手機熱點", flush=True)
    notify("請關掉手機熱點")
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        ip = subprocess.run(["ipconfig", "getifaddr", "en0"], capture_output=True, text=True).stdout.strip()
        if not ip:
            print("          ✅ 筆電已離開熱點（en0 沒有 IP）", flush=True)
            notify("熱點已關，開始測試")
            return True
        time.sleep(1.0)
    return False


def net_check_offline(link):
    """開機後 Pico 連不上網路：出現 wifi_fail／wifi_down，且沒有 comm,up。"""
    sc = Scenario(link, "net_boot_off")
    sc.mark, sc.mark_t = 0, link.now()  # 從開啟序列埠起算
    if sc.expect(r"^LOG,comm,(wifi_fail,.*|wifi_down)$", 30.0, "Pico 回報 Wi-Fi 連不上（30 s 內）") is not None:
        sc.expect_absent("LOG,comm,up", "沒有連上 MQTT")
    return sc


def net_check_healthy(link, start):
    """從第 start 行起沒有 FATAL、沒有 watchdog 重新開機（R6.3）。"""
    sc = Scenario(link, "net_health")
    lines = [line for _, line in link.lines[start:]]
    fatal = [l for l in lines if l.startswith("LOG,FATAL")]
    wd = [l for l in lines if "boot=watchdog" in l]
    sc.check(not fatal, f"斷網期間沒有 LOG,FATAL（{fatal[:1] or '無'}）")
    sc.check(not wd, "斷網期間沒有 watchdog 重新開機")
    drops = [int(m.group(1)) for l in lines for m in [re.search(r"event_dropped=(\d+)", l)] if m]
    sc.check(not drops or max(drops) == 0, f"事件佇列沒有丟棄（event_dropped 最大 {max(drops) if drops else '—'}）")
    return sc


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


OBST_EVT = r"^EVT,OBSTACLE,\d+$"
CLEAR_EVT = r"^EVT,CLEAR,\d+$"


def play_series(link, values, label):
    """送完整個序列（每 50 ms 一筆），之後持續送最後一個值。"""
    link.set_tof_series(values, label)
    link.pump(len(values) * TOF_PERIOD + 0.1)


def current_state(lines):
    """最後一行 STATE 的狀態（Pico 每秒重送，最後一行即目前狀態）；沒有 STATE 行時為 None。"""
    for _, line in reversed(lines):
        if line.startswith("STATE,"):
            return line[len("STATE,"):]
    return None


def phase_p5(sc, link):
    """P5：讀值等於解除門檻減 1，1 s 內不解除。
    前提是目前已受困（EMERGENCY）；否則「不解除」沒有意義（12/20 實機：沒有遲滯的韌體在 P4 已解除，
    P5 因而誤判通過），此時記一項失敗並跳過。回傳前提是否成立。"""
    st = current_state(link.lines)
    if not sc.check(st == "EMERGENCY", f"P5 開始時狀態為 EMERGENCY（目前 {st or '未知'}）"):
        return False
    sc.set_mark()
    link.set_tof(OBSTACLE_CLEAR_MM - 1)
    link.pump(1.0)
    sc.expect_count(CLEAR_EVT, 0, f"P5 讀值 {OBSTACLE_CLEAR_MM - 1}（解除門檻減 1，1 s）：不解除")
    return True


def scenario_demo2b(link):
    sc = Scenario(link, "demo2b 受困判定的遲滯區間")
    th, cl = OBSTACLE_THRESHOLD_MM, OBSTACLE_CLEAR_MM
    series = {}
    for name, (kind, mean, sigma, n, seed) in DEMO2B_SERIES.items():
        s = noise_series(mean, sigma, n, seed)
        bad = check_series(s, kind)
        if not sc.check(not bad, f"{name} 讀值序列符合條件（平均 {mean}、σ {sigma}、{n} 筆、{kind}）"
                        + (f"：{'；'.join(bad)}" if bad else "")):
            return sc
        series[name] = s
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
    link.set_tof(th)
    link.pump(1.0)
    sc.expect_count(OBST_EVT, 0, f"P1 未受困、讀值等於受困門檻 {th}（1 s）：不算受困（R3.1「小於」）")

    sc.set_mark()
    play_series(link, series["P2"], "P2")
    sc.expect_count(OBST_EVT, 0, "P2 未受困、讀值在遲滯區間（平均 310，5 s）：不算受困")

    sc.set_mark()
    send_tof(link, 100)
    sc.expect(OBST_EVT, 0.5, "P3 讀值 100：收到 EVT,OBSTACLE")
    sc.expect("STATE,EMERGENCY", 0.5)
    sc.expect("SIG,R", 0.5)
    link.pump(0.2)

    sc.set_mark()
    play_series(link, series["P4"], "P4")
    sc.expect_count(CLEAR_EVT, 0, "P4 已受困、讀值在受困門檻附近跳動（平均 305，10 s）：不解除")
    sc.expect_absent("SIG,G", "P4 號誌維持紅燈")
    states = sorted({line for _, line in sc.since_mark() if line.startswith("STATE,")})
    sc.check(states == ["STATE,EMERGENCY"], f"P4 期間每秒重送的狀態都是 EMERGENCY（{states}）")

    phase_p5(sc, link)

    sc.set_mark()
    link.set_tof_series(series["P6"], "P6")
    sc.expect(CLEAR_EVT, 0.5, "P6 讀值約 500：第 3 筆後收到 EVT,CLEAR（R3.3）")
    sc.expect("STATE,MONITOR", 0.5)
    sc.expect("SIG,G", 0.5)
    link.pump(max(0.0, len(series["P6"]) * TOF_PERIOD + 0.1 - (link.now() - sc.mark_t)))
    sc.expect_count(CLEAR_EVT, 1, "P6 整段（10 s）EVT,CLEAR")
    sc.expect_count(OBST_EVT, 0, "P6 解除後 EVT,OBSTACLE")
    sc.expect_absent("SIG,R", "P6 解除後號誌沒有再轉紅")

    sc.set_mark()
    send_tof(link, 100)
    sc.expect(OBST_EVT, 0.5, "P7 讀值 100：再次受困")
    sc.expect("STATE,EMERGENCY", 0.5)
    sc.set_mark()
    send_tof(link, cl)
    sc.expect(CLEAR_EVT, 0.5, f"P7 讀值等於解除門檻 {cl}：解除（R3.3「大於等於」）")
    sc.expect("STATE,MONITOR", 0.5)

    pass_train(sc)
    lines = link.lines[begin:]
    check_all_lines_valid(sc, lines)
    sc.check(not any(l.startswith("LOG,FATAL") for _, l in lines), "沒有 LOG,FATAL")
    drops = [int(m.group(1)) for _, l in lines for m in [re.search(r"obst_dropped=(\d+)", l)] if m]
    sc.check(bool(drops) and drops[-1] == 0, f"LOG,alive 的 obst_dropped = 0（{drops or '沒有收到 LOG,alive'}）")
    return sc


def send_tof(link, mm):
    """改變持續送出的讀值，並等到送出第 3 筆（OBSTACLE_CONFIRM_N）。"""
    link.set_tof(mm)
    link.pump(2 * TOF_PERIOD + 0.01)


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
    send_tof(link, 100)  # 車又回來並停著：濾波器判定受困，EMERGENCY 中的 EV_OBSTACLE 被忽略
    link.pump(0.3)

    r = wait_press(sc, r[0] + 1, "動作 2：按住按鈕約 3 秒（解除）", "動作 2：收到 EVT,BUTTON",
                   "動作 2，按住按鈕，聽到可以放開再放開", ack=None)
    if r is None:
        return sc
    if expect_long(sc, r[1], "動作 2：按住 2 秒後收到 EVT,BUTTON_LONG") is None:
        return sc
    sc.expect("STATE,MONITOR", 0.5, "解除後進入 MONITOR（列車接近中，R4.5）")
    sc.expect("SIG,G", 0.5)
    # 讀值持續為 100（車仍在）：解除時受困偵測重新計數，第 3 筆再次判定受困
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


# ---------------------------------------------------------------- 故障（T12：R5.1～R5.4）

def scenario_demo4(link):
    sc = Scenario(link, "demo4 ToF 故障（停止送 TOF）")
    if not to_idle(sc):
        return sc
    begin = len(link.lines)
    sc.set_mark()
    link.set_tof(None)
    t_last = link.tof_last_sent
    t_fault = sc.expect(r"^EVT,FAULT,\d+$", 1.5, "停止送 TOF 後收到 EVT,FAULT（R5.1）")
    if t_fault is None:
        return sc
    dt = t_fault - t_last
    sc.check(0.50 <= dt <= 0.70, f"最後一筆 TOF 到 EVT,FAULT {dt:.3f} s（超過 500 ms 才算逾時，SafetyTask 每 100 ms 檢查）")
    sc.expect("STATE,FAILSAFE", 0.5)
    sc.expect("SIG,R", 0.5)
    sc.expect("LAMP,1,0", 0.5, "警示燈立即亮起（左）")
    sc.expect("LOG,fault,tof_timeout", 0.5)
    sc.expect("GATE,90", 1.5, "柵欄放下到 90°（R5.4）")
    check_gate_smooth(sc, link.lines[begin:], 0, 90, "柵欄放下")
    link.pump(1.2)
    check_lamp_alternating(sc, link.lines[begin:], "警示燈左右交替")

    sc.set_mark()
    link.set_tof(TOF_NO_CAR)  # 讀值恢復也不解除
    for line in ("IR,A,1", "IR,A,0", "IR,E,1", "IR,E,0", "IR,X,1", "IR,X,0"):
        link.send(line)
        link.pump(0.1)
    link.pump(1.5)
    left = [l for _, l in sc.since_mark() if l.startswith("STATE,") and l != "STATE,FAILSAFE"]
    sc.check(not left, "TOF 恢復、送出 IR 事件後仍維持 FAILSAFE（R5.4）" + (f"：{left[0]}" if left else ""))
    gates = set(gate_values(sc.since_mark()))
    sc.check(gates <= {90}, f"柵欄維持放下（{sorted(gates)}）")
    sc.expect_absent("SIG,G", "號誌維持紅燈")
    sc.expect_absent("LAMP,0,0", "警示維持開啟")
    check_all_lines_valid(sc, link.lines[begin:])
    return sc


def scenario_stuck(link):
    sc = Scenario(link, "stuck task 卡住 → watchdog 重新開機 → FAILSAFE")
    if not to_idle(sc):
        return sc
    sc.set_mark()
    t_stuck = sc.expect("LOG,test,stuck,crossing", 20.0, "開機 15 秒後 CrossingTask 停住（LOG,test,stuck,crossing）")
    if t_stuck is None:
        link._print("          ⚠️  請確認燒錄的是 build-stuck/crossing.uf2，並加 --reboot")
        return sc
    notify("CrossingTask 停住，約 3 秒後重新開機，請看柵欄")
    sc.expect("LOG,FATAL,heartbeat,crossing", 1.5, "SafetyTask 偵測到 CrossingTask 心跳逾時（R5.2）")
    t_lost = None
    try:
        link.pump(5.0)
    except LinkLost:
        t_lost = link.now()
        notify("正在重新開機")
    if not sc.check(t_lost is not None, "序列埠中斷（Pico 被 watchdog 重新開機）"):
        return sc
    dt = t_lost - t_stuck
    sc.check(1.0 <= dt <= 3.5, f"停住到重新開機 {dt:.3f} s（心跳逾時 1 s ＋ watchdog 2 s 以內）")
    if not sc.check(link.reconnect(10.0), "序列埠重新連線"):
        return sc
    begin = len(link.lines)
    sc.set_mark()
    link.pump(11.0)  # 至少收到一次每 10 秒的 LOG,alive
    sc.expect("STATE,FAILSAFE", 0.1, "重新開機後狀態為 FAILSAFE（R5.3）")
    sc.expect("SIG,R", 0.1, "號誌紅燈")
    gates = gate_values(link.lines[begin:])
    sc.check(bool(gates) and set(gates) == {90}, f"重新開機後柵欄一直在 90°，沒有先升起（{sorted(set(gates))}）")
    check_lamp_alternating(sc, link.lines[begin:], "警示燈左右交替")
    sc.expect(r"^LOG,alive,\d+,boot=watchdog,", 0.1, "LOG 顯示開機原因為 watchdog")
    sc.expect_absent("LOG,test,stuck", "watchdog 重新開機後不再停住")
    check_all_lines_valid(sc, link.lines[begin:])
    return sc


SCENARIOS = {"ping": scenario_ping, "demo1": scenario_demo1, "demo2": scenario_demo2, "demo2b": scenario_demo2b,
             "demo3": scenario_demo3, "demo3b": scenario_demo3b, "demo3c": scenario_demo3c,
             "demo4": scenario_demo4, "stuck": scenario_stuck}
ALL = ["ping", "demo1", "demo2", "demo2b", "demo3", "demo3b", "demo3c"]
LAST_ONLY = ("demo4", "stuck")  # 結束時 Pico 停在 FAILSAFE，之後的情境無法執行


def reboot_pico(port):
    """picotool reboot -f：一般重新開機（watchdog_enable_caused_reboot() 為 false）。

    以序列埠判斷成功與否：消失後再回來即成功。picotool 在 macOS 上偶爾會在 Pico 已重新開機後
    仍不結束（12/17 對照實驗：沒有 watchdog 的 T6a 韌體也是 2/10），因此不等它結束，成功後直接中止。"""
    for attempt in (1, 2):
        print(f"執行 picotool reboot -f（重新開機回到 IDLE，第 {attempt} 次）…", flush=True)
        p = subprocess.Popen(["picotool", "reboot", "-f"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        t0 = time.monotonic()
        gone = back = None
        while time.monotonic() - t0 < (gone + 15.0 if gone is not None else 15.0):
            now = time.monotonic() - t0
            exists = os.path.exists(port)
            if gone is None and not exists:
                gone = now
            elif gone is not None and exists:
                back = now
                break
            if gone is None and p.poll() is not None and p.returncode != 0:
                sys.exit(f"picotool reboot 失敗：{p.stdout.read().strip()}")
            time.sleep(0.02)
        if p.poll() is None:  # Pico 已重新開機（或逾時）：不再等 picotool
            p.kill()
            p.wait()
        if back is not None:
            print(f"  已重新開機：序列埠 {gone:.2f} s 消失、{back:.2f} s 回來", flush=True)
            time.sleep(0.5)  # 讓 macOS 完成序列埠設定
            return
        if gone is not None:
            sys.exit(f"重新開機後 15 秒內 {port} 沒有回來：請拔插 USB 後再執行")
        print("  序列埠一直沒有消失（Pico 沒有重新開機）", flush=True)
        time.sleep(1.0)
    sys.exit("picotool reboot -f 兩次都沒有讓 Pico 重新開機")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenarios", nargs="*", default=["all"])
    ap.add_argument("--port")
    ap.add_argument("--log")
    ap.add_argument("--quiet", action="store_true", help="不跳通知、不唸語音提示")
    ap.add_argument("--reboot", action="store_true", help="開始前以 picotool reboot -f 重新開機（離開 FAILSAFE）")
    ap.add_argument("--net-off", action="store_true", help="T13 斷網測試：等 MQTT 連上 → 提示關熱點 → 執行情境 → 提示開熱點")
    ap.add_argument("--net-boot-off", action="store_true", help="T13 開機時沒有網路：提示關熱點 → 重新開機 → 執行情境 → 提示開熱點")
    args = ap.parse_args()
    if args.net_boot_off and (args.net_off or not args.reboot):
        ap.error("--net-boot-off 需要同時加 --reboot，且不能和 --net-off 一起使用")
    global NOTIFY
    NOTIFY = not args.quiet

    names = []
    for n in args.scenarios:
        names += ALL if n == "all" else [n]
    for n in names:
        if n not in SCENARIOS:
            ap.error(f"未知的情境：{n}")
    for n in LAST_ONLY:
        if n in names and (names.count(n) > 1 or names[-1] != n or (set(LAST_ONLY) - {n}) & set(names)):
            ap.error(f"{n} 結束時 Pico 停在 FAILSAFE：只能放在最後，且 demo4、stuck 不能一起執行")

    port = args.port or next(iter(sorted(glob.glob("/dev/cu.usbmodem*"))), None)
    if not port:
        sys.exit("找不到 /dev/cu.usbmodem*：Pico 是否已接上並執行 crossing.uf2？")
    spoken = args.net_off or args.net_boot_off or any(n.startswith("demo3") or n == "stuck" for n in names)  # 有語音提示的情境
    if NOTIFY and spoken:
        find_voice()  # 會阻塞，必須在開始送 TOF 之前
    if args.net_boot_off and not laptop_wait_offline():
        sys.exit("60 s 內筆電仍在熱點上（en0 有 IP）：請確認手機熱點已關閉")
    if args.reboot:
        reboot_pico(port)

    link = Link(port, args.log)
    link._print(f"序列埠 {port}；情境：{' '.join(names)}")
    results = []
    try:
        link.set_tof(TOF_NO_CAR)
        link.pump(1.5)  # 讀掉開啟前殘留的輸出，並收到一次定期重送
        net_start = 0
        if args.net_off:
            link._print("\n===== net_up（等 MQTT 連上）")
            results.append(net_wait_up(link, "net_up", None, 60.0))
            link._print("\n===== net_off（關掉熱點）")
            net_start = len(link.lines)
            results.append(net_wait_down(link))
        if args.net_boot_off:
            link._print("\n===== net_boot_off（開機時沒有網路）")
            results.append(net_check_offline(link))
        for n in names:
            link._print(f"\n===== {n}")
            try:
                results.append(SCENARIOS[n](link))
            except LinkLost as e:
                sc = Scenario(link, n)
                sc.check(False, f"序列埠中斷（{e}）")
                results.append(sc)
                break
        if args.net_off or args.net_boot_off:
            link._print("\n===== net_restore（打開熱點）")
            results.append(net_wait_up(link, "net_restore", "請打開手機熱點，並停在個人熱點設定畫面", 120.0))
            results.append(net_check_healthy(link, net_start))
    except LinkLost as e:
        sys.exit(f"序列埠中斷（{e}）")
    finally:
        link.close()
        if spoken:
            notify("測試結束")

    print("\n===== 結果")
    for sc in results:
        bad = [w for ok, w in sc.results if not ok]
        print(f"{'✅' if sc.passed() else '❌'} {sc.name}：{len(sc.results) - len(bad)}/{len(sc.results)} 項通過")
        for w in bad:
            print(f"     ❌ {w}")
    print("（已停止送 TOF：約 0.5 s 後 Pico 會進入 FAILSAFE，下次執行請加 --reboot）")
    sys.exit(0 if results and all(sc.passed() for sc in results) else 1)


if __name__ == "__main__":
    main()

"""所有可調參數。其他檔案不得寫死數字。

數值為模擬器假設，需同步寫入 docs/protocol.md 的「模擬器假設」一節。
"""

# ---- 序列埠 / 時序 ----
PICO_VID = 0x2E8A
PICO_PID_STDIO = 0x000A       # pico-sdk stdio_usb；同 VID 的 debugprobe (0x000C) 排在後面
SERIAL_BAUD = 115200          # USB CDC 實際忽略
ALIVE_CHECK_PERIOD_S = 1.0    # 連線中每隔多久確認 COM port 仍在（備援的拔除偵測）
TOF_PERIOD_S = 0.050
PING_PERIOD_S = 1.0
DT_MAX = 0.1
SERIAL_TIMEOUT_S = 0.1
SERIAL_WRITE_TIMEOUT_S = 0.05
RECONNECT_PERIOD_S = 0.5
LINE_BUF_MAX = 256            # bytes；超過仍未見 \n 則清空
DROP_SHOW_N = 8               # 畫面顯示最近幾行 DROP
PING_PENDING_MAX = 16         # 未收到 PONG 的 PING 最多保留幾筆
LOG_DIR = "logs"

# ---- 畫面（只影響顯示，不影響模擬與時序）----
# 以 1920×1080 繪製，視窗依螢幕大小等比例縮放（pygame.SCALED）；F 鍵切換全螢幕（接投影機時用）
SCREEN_W, SCREEN_H = 1920, 1080
FPS = 60
HEADER_H_PX = 84              # 上方標題列高度
SIDEBAR_W_PX = 340            # 左側操作欄寬度
SCENE_BOTTOM_PX = 770         # 場景區下緣；其下為資訊卡
VIEW_ORIGIN_PX = (380, 410)   # 世界座標 (0, 0) 在畫面上的位置；場景區約為 x = -85～3280 mm
FONT_SIZES = {"xs": 18, "sm": 21, "md": 24, "lg": 30, "xl": 36}
TIMELINE_KEEP = 50            # 事件時間軸保留筆數（畫面顯示放得下的最新幾筆）
LINE_H_PX = 26                # 除錯資訊（D 鍵）行高

# ---- 情境 ----
SCN_CAR_DELAY_S = 0.5         # 情境 2：收到 GATE,90 後幾秒放入玩具車
SCN_STOP_HOLD_S = 3.0         # 情境 2：列車停下多久後移除玩具車
SCN_TOF_FAULT_S = 30.0        # 情境 4：tof_silent 持續時間
SCN_TIMEOUT_S = 180.0         # 單回合逾時即中止（abort）
SCN_SETTLE_TIMEOUT_S = 10.0   # 回合之間等待 Pico 回 IDLE 的上限
SCN_GAP_S = 1.0               # 回合之間至少間隔
SCN_REPEAT_MAX = 999

# ---- 幾何 (mm) ----
PX_PER_MM = 0.47              # 只用於繪圖
TRAIN_LENGTH = 600
TRAIN_HALF_W = 60
TRAIN_SPAWN_X = -500          # 車頭起點
TRAIN_DESPAWN_X = 4000        # 車尾超過即消失
CROSSING_X = (2000, 2300)     # 道路 / 平交道 x 範圍
CROSSING_Y = (-100, 100)      # 軌道 y 範圍
STOP_LINE_X = 1800
BEAMS = {"A": 500, "E": 1950, "X": 2350}
TOF_POS = (2150, -150)        # 朝 +y
CAR_SIZE = (120, 80)
CAR_PARK = (2150, 450)        # 按 C 放出玩具車的位置（道路上、平交道外）
GATE_Y_OFFSET = 180           # 柵欄支點距軌道中心（北側 -y、南側 +y）
LAMP_POS = ((1880, -260), (1940, -260))   # 左、右警示燈
LAMP_RADIUS = 25
SIGNAL_POS = (1750, 170)      # 軌道旁號誌（停車線前）
SIGNAL_RADIUS = 30

# ---- 運動 ----
V_CRUISE = 250                # mm/s
A_ACCEL = 100                 # mm/s²
A_BRAKE_MAX = 150             # mm/s²

# ---- ToF ----
TOF_MAX = 8190                # 無目標
TOF_NOISE_SIGMA = 5
TOF_FOV_DEG = 25              # 錐形視野全角（VL53L0X 標稱值）
TOF_RAYS = 9                  # 錐形內射線數（奇數，含正中央）
TOF_OBSTACLE_HINT = 250       # 僅供分析腳本判斷「車已放入」；受困門檻由韌體決定

# ---- 分析 / MQTT ----
ANALYZE_MAX_WAIT_S = 5.0      # 配對「觸發 → 回應」的最長等待，超過視為沒有回應
ANALYZE_RTT_OUTLIER_FACTOR = 3.0   # 估 θ 時捨棄 RTT > 中位數 × 此倍數的樣本
MQTT_TOPIC = "crossing/#"
MQTT_KEEPALIVE_S = 30
MQTT_RECONNECT_MIN_S = 1
MQTT_RECONNECT_MAX_S = 30

# ---- 韌體假設----
FW_T_WARN_PLUS_GATE_S = 5.0   # 韌體 t_warn + t_gate 估計值（實際約 3.6 s）
FW_OBSTACLE_THRESHOLD_MM = 300   # 只供畫面標示受困門檻；實際判定以 firmware/src/core/config.h 為準

# ---- 假 Pico（fake_pico.py）----
FAKE_TICK_S = 0.01            # 假 Pico 讀取逾時 = 內部 tick
FAKE_LAMP_PERIOD_S = 0.5
FAKE_GATE_DELAY_S = 2.0
FAKE_TOF_THRESHOLD = 250
FAKE_TOF_COUNT = 5            # 連續幾筆才轉換
FAKE_TOF_TIMEOUT_S = 0.5      # 超過即 FAILSAFE
FAKE_RESEND_PERIOD_S = 1.0
FAKE_DBG_PERIOD_S = 3.0       # 送一行非協定文字測試 DROP
GATE_DOWN_DEG = 90
GATE_UP_DEG = 0


def check() -> list[str]:
    """啟動檢查：驗算場景參數（docs/protocol.md 4.4）。回傳警告字串，空清單表示全部通過。"""
    warns = []
    warn_time = (CROSSING_X[0] - BEAMS["A"]) / V_CRUISE
    if warn_time <= FW_T_WARN_PLUS_GATE_S:
        warns.append(f"warning time {warn_time:.2f} s <= firmware t_warn+t_gate {FW_T_WARN_PLUS_GATE_S} s")
    brake = V_CRUISE ** 2 / (2 * A_BRAKE_MAX)
    if STOP_LINE_X - brake <= BEAMS["A"]:
        warns.append(f"braking distance {brake:.0f} mm: signal must turn red before x = {STOP_LINE_X - brake:.0f}, "
                     f"but beam A is at {BEAMS['A']}, which is too late")
    step = V_CRUISE * DT_MAX
    if step >= TRAIN_LENGTH:
        warns.append(f"maximum step per frame {step:.0f} mm >= train length {TRAIN_LENGTH} mm, beams may be missed")
    return warns


if __name__ == "__main__":
    w = check()
    print("\n".join(w) if w else "config OK")

# 韌體需求規格

本文件定義平交道安全警示系統韌體的行為。驗收條件採 EARS 寫法（WHEN／WHILE／IF … SHALL …），每一條對應至少一個測試；設計見 [design.md](design.md)。

## 名詞與狀態

| 狀態 | 意義 |
| --- | --- |
| `IDLE` | 閒置：柵欄升起、警示關閉 |
| `WARNING` | 列車接近：警示燈與警鈴啟動，計時中 |
| `MONITOR` | 柵欄已放下，受困偵測開啟 |
| `EMERGENCY` | 緊急：號誌轉紅，要求列車停車 |
| `CROSSING` | 列車通過中，受困偵測關閉 |
| `FAILSAFE` | 故障安全狀態 |

號誌預設為綠燈；只有 `EMERGENCY` 與 `FAILSAFE` 為紅燈。

## R1 列車偵測與警示
- **R1.1** WHEN 狀態為 `IDLE` 且收到 `EV_IR_APPROACH`，系統 SHALL 進入 `WARNING`、啟動警示燈交替閃爍與警鈴，並開始警示計時。
- **R1.2** WHILE 狀態為 `WARNING`、`MONITOR`、`EMERGENCY`、`CROSSING` 或 `FAILSAFE`，系統 SHALL 讓左右兩組警示燈以 `LAMP_PERIOD_MS` 交替閃爍並持續警鈴。
- **R1.3** WHILE 狀態為 `IDLE`，系統 SHALL 關閉警示燈與警鈴。

## R2 自動柵欄控制
- **R2.1** WHEN 狀態為 `WARNING` 且警示計時達到 `WARNING_DELAY_MS`，系統 SHALL 放下柵欄（`GATE_DOWN_DEG`）並進入 `MONITOR`。
- **R2.2** WHEN 狀態為 `CROSSING` 且收到 `EV_IR_EXIT`（X 光束由遮斷變通，車尾通過、列車完全離開），系統 SHALL 升起柵欄（`GATE_UP_DEG`）、關閉警示、號誌轉綠並回到 `IDLE`（號誌在 R3.6 的情況下為紅燈，離開時一律轉綠）。
- **R2.3** 柵欄 SHALL 以平順方式移動（每 `GATE_STEP_MS` 移動 `GATE_STEP_DEG`），不得瞬間跳到目標角度。
- **R2.4** WHEN 狀態為 `WARNING` 且收到 `EV_IR_ENTRY`（列車在 `WARNING_DELAY_MS` 內即抵達），系統 SHALL 立即放下柵欄並進入 `CROSSING`，受困判定維持關閉。

## R3 受困偵測與緊急停車
- **R3.1** WHILE 狀態為 `MONITOR` 或 `EMERGENCY`，系統 SHALL 以每筆 ToF 讀值判斷受困：連續 `OBSTACLE_CONFIRM_N` 筆讀值小於 `OBSTACLE_THRESHOLD_MM` 時產生 `EV_OBSTACLE`。
- **R3.2** WHEN 狀態為 `MONITOR` 且收到 `EV_OBSTACLE`，系統 SHALL 進入 `EMERGENCY`、號誌轉紅並記錄事件。
- **R3.3** WHEN 狀態為 `EMERGENCY`（由受困觸發）且連續 `OBSTACLE_CONFIRM_N` 筆讀值大於等於 `OBSTACLE_CLEAR_MM`，系統 SHALL 產生 `EV_CLEAR`、回到 `MONITOR` 並將號誌轉綠。`OBSTACLE_CLEAR_MM` 高於 `OBSTACLE_THRESHOLD_MM`，兩者之間為遲滯區間：讀值落在區間內時維持目前的判定。
- **R3.4** WHILE 狀態不是 `MONITOR` 或 `EMERGENCY`，系統 SHALL NOT 產生 `EV_OBSTACLE`；ToF 讀值仍用於 R5.1 的逾時偵測。
- **R3.5** WHEN 狀態為 `MONITOR` 且收到 `EV_IR_ENTRY`，系統 SHALL 進入 `CROSSING` 並停止受困判定（避免把通過的列車誤判為受困車輛）。
- **R3.6** WHEN 狀態為 `EMERGENCY` 且收到 `EV_IR_ENTRY`（列車未及停車），系統 SHALL 進入 `CROSSING`、停止受困判定、確保柵欄放下與警示開啟，號誌維持紅燈直到列車離開（R2.2）；按鈕觸發的緊急狀態也隨之結束。

## R4 手動緊急按鈕
- **R4.1** WHEN 實體緊急按鈕被按下（去彈跳後），且狀態不是 `FAILSAFE` 或 `EMERGENCY`，系統 SHALL 進入 `EMERGENCY`、放下柵欄、開啟警示、號誌轉紅並記錄事件（不論從哪個狀態進入，輸出一律相同；避免在 `WARNING` 按下時柵欄停在升起位置）。
- **R4.2** 按鈕觸發的緊急狀態 SHALL NOT 因 `EV_CLEAR`、計時或列車離開（`EV_IR_EXIT`）自動解除；只能以長按解除（R4.4），或因列車進入而結束（R3.6）。
- **R4.3** WHEN 狀態已為 `EMERGENCY` 且按鈕被按下，系統 SHALL 將此緊急狀態標記為按鈕觸發（之後不因 `EV_CLEAR` 解除），狀態與輸出不變。
- **R4.4** WHEN 狀態為按鈕觸發的 `EMERGENCY`，且在觸發（或 R4.3 標記）之後按鈕再被按下並連續按住達 `BUTTON_LONG_PRESS_MS`，系統 SHALL 解除緊急狀態並記錄 `EV_BUTTON_LONG` 事件；觸發（或標記）的那一次按壓不論按住多久都不解除。
- **R4.5** WHEN 依 R4.4 解除，系統 SHALL 依列車位置決定下一狀態，四項輸出全部重新下令、號誌轉綠：沒有列車 → `IDLE`（柵欄升起、警示關、受困判定關）；列車接近中 → `MONITOR`（柵欄放下、警示開、受困判定重新開始計數）；列車在平交道上 → `CROSSING`（柵欄放下、警示開、受困判定關）。列車位置依進入 `EMERGENCY` 前的狀態判定（`IDLE` 為沒有列車；`WARNING`、`MONITOR` 為接近中；`CROSSING` 為在平交道上），並在 `EMERGENCY` 期間依 `EV_IR_APPROACH`（沒有列車 → 接近中）、`EV_IR_EXIT`（→ 沒有列車）更新，更新時不輸出動作。

## R5 Fail-safe 保護
- **R5.1** IF 超過 `TOF_TIMEOUT_MS` 未收到任何 ToF 讀值，系統 SHALL 產生 `EV_FAULT` 並進入 `FAILSAFE`。例外：開機後收到第一筆讀值之前不判定逾時，避免模擬器尚未連上就進入 `FAILSAFE`（代價是模擬器自始至終未連上時不會進入 `FAILSAFE`，見 design.md 2.3）。
- **R5.2** IF 任一受監控的 task 超過 `TASK_HEARTBEAT_TIMEOUT_MS` 未回報心跳，系統 SHALL 停止餵硬體 watchdog，使系統在 `WATCHDOG_TIMEOUT_MS` 內重新啟動。
- **R5.3** WHEN 系統因 watchdog 重新啟動，系統 SHALL 直接進入 `FAILSAFE`。
- **R5.4** WHILE 狀態為 `FAILSAFE`，系統 SHALL 放下柵欄、持續警示、號誌為紅燈，且忽略所有事件；只能以重新開機解除。

## R6 事件紀錄
- **R6.1** WHEN 狀態改變，系統 SHALL 經序列埠送出 `STATE,<name>`，並經 MQTT 發布 `crossing/event`。
- **R6.2** 系統 SHALL 每 1 秒經 MQTT 發布 `crossing/status`。
- **R6.3** IF Wi-Fi 或 MQTT 無法連線，平交道功能（R1～R5）SHALL 不受影響。

## R7 輸出同步
- **R7.1** 所有對柵欄、警示燈、號誌、警鈴的輸出 SHALL 經由輸出層同時送往 `hw_io`（實體）與 `sim_link`（模擬器），使兩者一致。

## R8 量測
- **R8.1** WHEN 狀態機處理一個事件，系統 SHALL 送出 `EVT,<name>,<t_us>`，供計算反應時間。

## 非功能需求
- **N1** `src/core/` 的邏輯 SHALL 為純 C，可在電腦上編譯並以單元測試驗證。
- **N2** ISR 中 SHALL NOT 執行阻塞操作；只能送出事件後返回。
- **N3** CrossingTask SHALL 為最高優先權的應用 task。

## 參數

| 參數 | 值 |
| --- | --- |
| `WARNING_DELAY_MS` | 3000 |
| `LAMP_PERIOD_MS` | 500 |
| `GATE_UP_DEG` / `GATE_DOWN_DEG` | 0 / 90 |
| `GATE_STEP_MS` / `GATE_STEP_DEG` | 20 / 3 |
| `BUTTON_LONG_PRESS_MS` | 2000 |
| `OBSTACLE_THRESHOLD_MM` | 300（依模擬器幾何決定，見 [protocol.md](protocol.md) 4.5） |
| `OBSTACLE_CLEAR_MM` | 320（解除門檻，比受困門檻高 20 mm ≈ 4σ 的遲滯區間） |
| `OBSTACLE_CONFIRM_N` | 3 |
| `TOF_TIMEOUT_MS` | 500 |
| `TASK_HEARTBEAT_TIMEOUT_MS` | 1000 |
| `WATCHDOG_TIMEOUT_MS` | 2000 |
| `SAFETY_PERIOD_MS` | 100（SafetyTask 檢查 ToF 逾時與心跳的週期） |
| `COMM_STATUS_PERIOD_MS` | 1000（`crossing/status` 發布週期，R6.2） |
| `COMM_RETRY_MIN_MS` / `COMM_RETRY_MAX_MS` | 1000 / 30000（Wi-Fi／MQTT 重試等待，每次加倍） |

## 已知限制

- **不偵測紅外線故障**：韌體不判斷光束是否長時間被遮斷或永遠不回報遮斷。
  - A 光束永遠不回報遮斷時（模擬器情境 5），列車通過而柵欄不放下；Demo 不執行此情境。
  - E 光束永遠不回報遮斷時，列車會被 ToF 看到而判定受困、號誌轉紅，偏向安全。
  - 可行的改進：`IDLE` 時收到 `EV_IR_ENTRY` 即判定為紅外線故障並進入 `FAILSAFE`。
- **`FAILSAFE` 不能由模擬器解除**：依 R5.4 只能重新開機解除，對應實際平交道由現場人員檢查後重設；模擬器代表感測器與列車，若能解除就等於讓故障的感測器自己宣告恢復。解除方式：`picotool reboot -f`、拔插 USB，或在 RUN 腳（第 30 腳）與 GND 之間加一顆重設按鈕（目前未接）。
- **事件佇列滿時遺失的事件不會重送**：發生條件與影響見 [design.md](design.md) 3.1。

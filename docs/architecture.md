# 系統架構

本系統採混合模擬：控制邏輯、即時排程與所有輸出都在真實的 Raspberry Pi Pico 2 W 上執行，只有列車、受困車輛與感測器讀值由電腦端模擬器提供。如此量到的延遲是真實硬體的數據，而列車通過、車輛受困與感測器故障等情境可以精準地重複觸發。

## 組成

```mermaid
flowchart LR
  subgraph PC["電腦"]
    SIM["模擬器<br/>列車、車輛、虛擬感測器"]
    BROKER["Mosquitto broker"]
    LOGGER["mqtt_logger.py"]
  end
  subgraph PICO["Pico 2 W（FreeRTOS）"]
    LINK["sim_link<br/>序列埠協定"]
    CORE["狀態機與各 task"]
    OUT["輸出層 out"]
    HW["hw_io<br/>元件驅動"]
    COMM["CommTask"]
  end
  subgraph BOARD["麵包板"]
    ACT["柵欄伺服、警示燈、號誌、警鈴"]
    BTN["緊急按鈕"]
  end
  SIM -- "IR、TOF、PING（USB）" --> LINK
  LINK -- "事件" --> CORE
  BTN -- "GPIO 中斷" --> CORE
  CORE --> OUT
  OUT --> HW --> ACT
  OUT -- "STATE、GATE、LAMP、SIG、EVT（USB）" --> SIM
  CORE --> COMM
  COMM -- "MQTT（Wi-Fi）" --> BROKER --> LOGGER
```

| 部分 | 方式 | 說明 |
| --- | --- | --- |
| Pico 2 W 與 FreeRTOS 韌體 | 實體 | 狀態機、所有 task、watchdog、MQTT |
| 柵欄、警示燈、號誌、警鈴、緊急按鈕 | 實體 | 接線見 [hardware.md](hardware.md) |
| 列車、道路與受困車輛 | 模擬 | Python（pygame）動畫 |
| 紅外線光束 A（接近）、E（進入）、X（離開） | 模擬 | 依列車位置計算是否遮斷 |
| ToF 測距感測器 | 模擬 | 依車輛位置計算距離，每 50 ms 一筆 |

## 設計原則

- **所有判斷都在 Pico 上**：模擬器只送感測器讀值，畫面上的柵欄與燈號只依 Pico 的回傳顯示。受困判定（門檻、連續筆數）由韌體處理，模擬器不直接送「受困」事件。
- **感測器抽象**：狀態機只接收事件，不知道資料來自模擬器或真實感測器；改用真實感測器時只需替換 `sim_link`。
- **判斷邏輯與 RTOS 分離**：狀態機、門檻與計時判斷是純 C 函式（`src/core/`），時間由參數傳入，可在電腦上完整測試。
- **單一輸出路徑**：實體元件與模擬器畫面由同一個輸出層在同一個臨界區內更新，兩者不會不一致。
- **故障時偏向安全**：感測器失聯或 task 卡住時，柵欄放下、號誌紅燈、持續警示，且只能重新開機解除。

## 狀態機

```mermaid
stateDiagram-v2
  [*] --> IDLE: 一般開機
  [*] --> FAILSAFE: watchdog 重新開機
  IDLE --> WARNING: 列車接近（A 遮斷）
  WARNING --> MONITOR: 滿 3 秒，柵欄放下
  WARNING --> CROSSING: 列車提早進入（E 遮斷）
  MONITOR --> CROSSING: 列車進入（E 遮斷）
  MONITOR --> EMERGENCY: 偵測到受困車輛
  EMERGENCY --> MONITOR: 車輛離開，或長按解除（列車接近中）
  EMERGENCY --> CROSSING: 列車進入，或長按解除（列車在平交道上）
  EMERGENCY --> IDLE: 長按解除（沒有列車）
  CROSSING --> IDLE: 列車完全離開（X 恢復）
  IDLE --> EMERGENCY: 緊急按鈕
  WARNING --> EMERGENCY: 緊急按鈕
  MONITOR --> EMERGENCY: 緊急按鈕
  CROSSING --> EMERGENCY: 緊急按鈕
```

除 `FAILSAFE` 外，任何狀態在 ToF 讀值逾時（500 ms）時都會進入 `FAILSAFE`，圖中省略。按鈕觸發的緊急狀態不會自動解除，須再按一次並按住 2 秒。

| 狀態 | 柵欄 | 警示燈與警鈴 | 號誌 |
| --- | --- | --- | --- |
| `IDLE` | 升起 | 關 | 綠 |
| `WARNING` | 升起 | 開 | 綠 |
| `MONITOR` | 放下 | 開 | 綠 |
| `CROSSING` | 放下 | 開 | 綠（由 `EMERGENCY` 因列車進入而來時為紅） |
| `EMERGENCY` | 放下 | 開 | 紅 |
| `FAILSAFE` | 放下 | 開 | 紅 |

完整的轉移表與各項動作見 [design.md](design.md) 2.1。

## FreeRTOS tasks

| Task | 優先權 | 職責 |
| --- | --- | --- |
| CrossingTask | 5 | 執行狀態機，處理所有事件並分派動作 |
| ObstacleTask | 4 | 依 ToF 讀值判定受困與淨空 |
| SerialTask | 4 | 讀取序列埠、定期重送狀態 |
| GateTask | 3 | 平順移動柵欄 |
| AlarmTask | 3 | 警示燈交替閃爍與警鈴 |
| SafetyTask | 2 | 檢查 ToF 逾時與 task 心跳、餵 watchdog |
| CommTask | 1 | Wi-Fi 與 MQTT；失效時不影響平交道功能 |
| HeartbeatTask | 1 | 板載 LED 與執行狀態紀錄 |

```mermaid
flowchart LR
  ISR["按鈕中斷"] --> Q["事件佇列"]
  SERIAL["SerialTask"] --> Q
  SAFETY["SafetyTask"] -- "EV_FAULT" --> Q
  Q --> CROSS["CrossingTask"]
  CROSS -- "ToF 讀值、偵測開關" --> OBST["ObstacleTask"]
  OBST -- "EV_OBSTACLE、EV_CLEAR" --> Q
  CROSS -- "目標角度" --> GATE["GateTask"]
  CROSS -- "警示開關" --> ALARM["AlarmTask"]
  CROSS -- "事件紀錄" --> COMM["CommTask"]
```

## 安全機制

1. **ToF 讀值逾時**：超過 500 ms 沒有讀值，SafetyTask 投遞 `EV_FAULT`，狀態機進入 `FAILSAFE`。
2. **task 心跳與硬體 watchdog**：任一受監控的 task 超過 1 秒沒有回報，SafetyTask 停止餵 watchdog，Pico 在 2 秒內重新開機並直接進入 `FAILSAFE`。
3. **網路隔離**：Wi-Fi、lwIP 與 CommTask 都是最低優先權，且 CrossingTask 送出紀錄時從不等待。

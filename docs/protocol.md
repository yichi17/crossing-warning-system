# 介面協定（protocol.md）

- 狀態：**已定案**（12/9，黃羿齊）；第三節的待決事項另行決定
- 依據：`docs/plan/平交道安全警示系統執行計畫書.md` 第四節「介面一」「介面三」
- 地位：序列埠與 MQTT 格式的唯一依據。定案後若要修改，需三人同意並同步更新本檔
- 標記：「（提議）」為計畫書未寫明、本草案補充的內容；「（待決）」為尚未決定的事項

## 一、序列埠協定（模擬器 ↔ Pico）

連接：模擬器（戴卓彥）↔ Pico 的 `sim_link`（吳柏霖），經 USB 序列埠。

### 共通規則

- 每筆訊息為一行 ASCII 文字，以換行字元 `\n` 結尾，欄位以逗號 `,` 分隔，不含空白。
- 無法辨識或格式錯誤的訊息一律丟棄，不得當機。
- （提議）接收端應容許行尾多一個 `\r`（部分序列埠終端機送出 `\r\n`）。
- （提議）Pico 送出的除錯訊息一律以 `LOG,` 開頭，模擬器收到後直接忽略。
- 狀態類訊息（`STATE`、`GATE`、`LAMP`、`SIG`）除了改變時送出，Pico 也會定期重送目前的值，避免訊息遺失造成動畫與實體不一致。（待決）重送週期，提議 1 秒。

### 模擬器 → Pico

| 訊息 | 發送時機 | 意義 | 範例 |
| --- | --- | --- | --- |
| `IR,<id>,<0/1>` | 光束狀態改變時 | id：`A` 接近、`E` 進入、`X` 離開；`1` = 遮斷、`0` = 恢復 | `IR,A,1` |
| `TOF,<mm>` | 每 50 ms | 模擬的 ToF 距離讀值，單位 mm，十進位整數 | `TOF,850` |
| `PING,<seq>` | 每 1 s | 連線檢查與來回時間量測；seq 為十進位整數 | `PING,12` |

Pico 端的處理（`sim_link`）：

- `IR,<id>,1`（由通變遮斷）轉成 `EV_IR_APPROACH`／`EV_IR_ENTRY`／`EV_IR_EXIT` 事件；`IR,<id>,0` 目前不產生事件。
- `TOF,<mm>` 轉成 `EV_TOF_SAMPLE` 事件（附距離）。
- （提議）`PING,<seq>` 由 `sim_link` 直接回覆 `PONG,<seq>`，不經過狀態機。

### Pico → 模擬器

| 訊息 | 發送時機 | 意義 | 範例 |
| --- | --- | --- | --- |
| `STATE,<name>` | 狀態改變時 | `IDLE`、`WARNING`、`MONITOR`、`EMERGENCY`、`CROSSING`、`FAILSAFE` | `STATE,WARNING` |
| `GATE,<deg>` | 柵欄角度改變時 | `0` = 升起、`90` = 放下；柵欄平順移動，移動期間會連續送出多筆 | `GATE,45` |
| `LAMP,<0/1>,<0/1>` | 警示燈改變時 | 左、右兩組燈是否亮 | `LAMP,1,0` |
| `SIG,<R/G/OFF>` | 號誌改變時 | 軌道旁號誌顏色；模擬器依此讓列車停車 | `SIG,R` |
| `EVT,<name>,<t_us>` | 狀態機處理事件時 | 量測用時間戳；t_us 為 Pico 開機後的微秒數 | `EVT,OBSTACLE,15234567` |
| `PONG,<seq>` | 收到 PING 時 | 回應連線檢查，seq 與收到的 PING 相同 | `PONG,12` |
| `LOG,<文字>` | 任何時候 | （提議）除錯輸出，模擬器忽略 | `LOG,boot` |

- （提議）`EVT` 的 name 為事件名稱去掉 `EV_` 前綴：`IR_APPROACH`、`IR_ENTRY`、`IR_EXIT`、`OBSTACLE`、`CLEAR`、`BUTTON`、`FAULT`、`BUTTON_LONG`（按鈕按住 2 秒，解除按鈕觸發的緊急狀態；12/17 新增）。`EV_TOF_SAMPLE` 每 50 ms 一筆，不送 `EVT`。

### 關鍵規則

動畫上的柵欄、燈號只依 Pico 回傳的 `GATE`、`LAMP`、`SIG` 顯示，模擬器不自己判斷。這樣動畫與麵包板上的實體元件永遠一致，也證明所有判斷都在 Pico 上。

## 二、MQTT 事件格式（Pico → mqtt_logger.py）

連接：Pico 的 CommTask（黃羿齊）→ 筆電上的 Mosquitto → `mqtt_logger.py`（戴卓彥）。Broker 跑在 Demo 用的筆電上；Wi-Fi 使用手機熱點。

| Topic | 發送時機 | 內容 |
| --- | --- | --- |
| `crossing/event` | 事件發生時 | JSON，見下方 |
| `crossing/status` | 每 1 秒（心跳） | （待決）欄位尚未定義 |

`crossing/event` 範例（計畫書原文）：

```json
{"type": "EMERGENCY", "state": "MONITOR", "t_ms": 123456}
```

- `t_ms`：Pico 開機後的毫秒數。
- （待決）`type` 與 `state` 的意義需確認。提議：`type` = 事件名稱（同 `EVT` 的 name），`state` = 處理該事件後的狀態，例如 `{"type": "OBSTACLE", "state": "EMERGENCY", "t_ms": 123456}`。

## 三、待決事項

1. 狀態類訊息的定期重送週期（提議 1 秒）。
2. `crossing/status` 的欄位；`crossing/event` 中 `type`、`state` 的意義。
3. 模擬器的「重設」按鈕是否需要能解除 `FAILSAFE`？若需要，新增 `RESET` 訊息。
4. ~~事件時間戳 `t_us` 是否改為 64 位元~~（已決定：採用吳柏霖的 `events.h`，`t_us` 為 64 位元，`EVT` 的 t_us 以十進位無號整數送出）。
5. 模擬器的「紅外線故障」情境：韌體目前沒有對應的偵測，需決定故障的表現方式（例如光束一直遮斷）與韌體的反應。

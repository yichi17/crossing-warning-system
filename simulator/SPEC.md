# 平交道模擬器（simulator/）實作規格

本文件是 `simulator/` 的實作依據。專案背景：Pico 2 W 跑 FreeRTOS 韌體，柵欄、燈號、警鈴、按鈕是麵包板上的實體元件；列車、受困車輛與感測器讀值由本模擬器產生，經 USB 序列埠送給 Pico。序列埠協定以 `docs/protocol.md` 為唯一依據，本文件第 4 節是其摘要。

**核心原則：動畫上的柵欄、燈號、號誌只依 Pico 回傳的 `GATE`、`LAMP`、`SIG` 顯示，模擬器自己不做任何判斷。**

---

## 1. 環境

- Windows，Python 3.12，虛擬環境 `simulator/.venv`（不 commit）
- `requirements.txt`：`pygame-ce`、`pyserial`、`paho-mqtt`（2.x）、`pytest`
- 所有排程與時間戳一律用 `time.perf_counter()` / `perf_counter_ns()`，不用 `time.time()`

## 2. 檔案結構

```
simulator/
├─ config.py          所有可調參數（第 9 節），其他檔案不得寫死數字
├─ main.py            進入點、pygame 主迴圈、繪圖、UI
├─ world.py           列車、玩具車、物理更新、快照
├─ sensors.py         IrSensors、tof_distance、FaultInjector
├─ link.py            Transport 抽象、SerialTransport、LoopbackTransport、LineReader、parse、Link（TX/RX、重連）
├─ fake_pico.py       假 Pico（替身），供無硬體時測試
├─ scenarios.py       情境腳本與自動重複執行
├─ logger.py          訊息紀錄 CSV
├─ mqtt_logger.py     獨立程式，訂閱 Pico 的 MQTT 事件
├─ tools/
│  ├─ timing_test.py      （已存在）
│  └─ analyze_latency.py  從 CSV 計算反應時間
└─ tests/             pytest 單元測試
```

## 3. 執行緒模型

| 執行緒 | 職責 | 頻率 |
|---|---|---|
| 主執行緒 | pygame 事件、滑鼠拖曳、情境按鈕、物理更新、**IR 邊緣偵測與送出**、繪圖 | 60 FPS |
| TX 執行緒 | 依快照計算 ToF、送 `TOF`；每 1 s 送 `PING` | 50 ms，deadline 排程 |
| RX 執行緒 | 讀序列埠、切行、打時間戳、寫紀錄、解析後放入 `rx_queue`；**負責斷線偵測與重連** | 阻塞式 |

規則：

- 主執行緒每幀清空 `rx_queue`，只有主執行緒修改 `pico_view`（畫面要顯示的 Pico 狀態），不需加鎖。
- 主執行緒每幀物理更新後發布不可變快照：`world.snapshot = (train_rect_tuple, car_rect_tuple_or_None)`。TX 執行緒只讀快照。
- 物理更新的 `dt` 上限為 `DT_MAX`（0.1 s），避免視窗拖動卡頓後列車瞬移而漏判光束。
- TX 使用 deadline 排程：`next_t += T`，sleep 到 `next_t`；若落後超過一個週期，`next_t = now` 重新對齊，**不補送**。
- 時間戳必須在 RX 執行緒收到當下、TX 寫入當下打，不可在主迴圈打。

## 4. 序列埠協定摘要

每筆訊息一行 ASCII，`\n` 結尾，逗號分隔。無法辨識一律丟棄。

模擬器 → Pico：

| 訊息 | 時機 |
|---|---|
| `IR,<A/E/X>,<0/1>` | 光束狀態改變時（1 = 遮斷） |
| `TOF,<mm>` | 每 50 ms |
| `PING,<seq>` | 每 1 s |

Pico → 模擬器：

| 訊息 | 意義 |
|---|---|
| `STATE,<IDLE/WARNING/MONITOR/EMERGENCY/CROSSING/FAILSAFE>` | 狀態 |
| `GATE,<deg>` | 0 = 升起、90 = 放下 |
| `LAMP,<0/1>,<0/1>` | 左、右警示燈 |
| `SIG,<R/G/OFF>` | 軌道旁號誌 |
| `EVT,<name>,<t_us>` | 量測用，Pico 時鐘 |
| `PONG,<seq>` 或 `PONG,<seq>,<t_pico_us>` | 兩種都要接受（後者為提案中的擴充） |

## 5. link.py

### 接收

- 不可直接用 `serial.readline()`（逾時會回傳半行）。用自訂 `LineReader`：`read(in_waiting or 1)` 累積到 buffer，以 `\n` 切出完整行；buffer 超過 256 bytes 未見換行則清空。
- 解碼：`raw.decode("ascii", errors="replace").strip()`（Pico stdio 會送 `\r\n`）。
- 解析用表格 `RX_SPEC = {"STATE":[str], "GATE":[int], ...}`；類型不認識、欄位數不符、轉型失敗皆回傳 `None`。`STATE`、`SIG` 需檢查值在允許清單內。`PONG` 特例允許 1 或 2 個欄位。
- 解析失敗的行**寫入紀錄為 `DROP`**，並在畫面除錯區顯示最近 8 行（Pico 的 printf 除錯訊息會混在其中）。

### 發送

- `send(text)` 以 `tx_lock` 包住「打時間戳 → 寫序列埠 → 寫紀錄」，確保紀錄順序等於線路順序。
- 未連線時不送，紀錄 `TXDROP`。
- 開埠參數：`timeout=0.1, write_timeout=0.05`；`SerialTimeoutException` 紀錄 `TXFAIL` 後繼續，不重送。

### 連線與重連

- 依 USB VID `0x2E8A` 自動尋找 Pico 的 COM port，不寫死 port 名稱；可用命令列參數 `--port` 覆寫。
- RX 執行緒捕捉 `SerialException` 視為斷線：在 `tx_lock` 內設 `connected=False` 並關閉埠，紀錄 `DISCONNECT`，通知主執行緒；每 0.5 s 重試連線，成功後紀錄 `CONNECT`。
- 斷線或重連時，主執行緒將 `pico_view` 全部重設為 `UNKNOWN`（柵欄、燈號、號誌畫成灰色），直到收到新的回報。
- 重連成功後，模擬器重送所有目前被遮斷光束的 `IR,<id>,1`。

### Transport 抽象

```python
class Transport:
    def open(self) -> None: ...
    def close(self) -> None: ...
    def read(self, n: int) -> bytes: ...
    def write(self, data: bytes) -> None: ...
    def in_waiting(self) -> int: ...
```

- `SerialTransport`：包裝 pyserial。
- `LoopbackTransport`：行程內，以兩個 `queue.Queue` / bytes buffer 連接 `FakePico`。
- 以命令列 `--fake` 選擇假 Pico。上層程式不得知道自己接的是哪一種。

## 6. world.py 與 sensors.py

座標單位一律為 mm，繪圖時才乘 `PX_PER_MM`。俯視圖：軌道沿 x 軸、列車單向往 +x 行駛；道路沿 y 軸。

### 列車

- 狀態：`x_head`、`v`、`length`；車身佔 `[x_head - length, x_head]`，y 範圍 `[-TRAIN_HALF_W, TRAIN_HALF_W]`。
- Euler 積分：`x += v*dt`、`v += a*dt`，`v` 夾在 `[0, V_CRUISE]`。
- 號誌行為（依 `pico_view.sig`）：
  - `R`：計算到停車線 `STOP_LINE_X` 的剩餘距離 `d = STOP_LINE_X - x_head`。若 `d > 0` 且 `v²/(2d) <= A_BRAKE_MAX`，以 `a = -v²/(2d)` 減速停在停車線；否則（已停不下）照常行駛。
  - 其他（`G`、`OFF`、`UNKNOWN`）：以 `A_ACCEL` 加速回 `V_CRUISE`。
- 列車車尾超過 `TRAIN_DESPAWN_X` 後消失；情境開始時從 `TRAIN_SPAWN_X` 出現。

### 玩具車

- 矩形，可用滑鼠拖曳到任意位置（含平交道內）；情境腳本也可直接設定其位置。

### 虛擬紅外線（主執行緒）

- `IrSensors.check(train)`：對每道光束判斷 `x_head - length <= b <= x_head`，與上一次比較，回傳有變化的 `[(id, 0/1)]`。
- 每幀物理更新後立即呼叫並送出。
- 輸出須經過 `FaultInjector`（見下）。

### 虛擬 ToF（TX 執行緒）

- 錐形視野：從 `TOF_POS` 射出 `TOF_RAYS` 條射線，以 +y 為中心均分 ±`TOF_FOV_DEG`/2。每條射線與矩形 `(x1, y1, x2, y2)` 求第一個交點（slab 法，t > 0），距離為沿射線的長度；所有射線取最小值，無目標回傳 `TOF_MAX`。
- （原為單一射線，因車輛稍微偏離中線就測不到而改為錐形。）
- 列車與玩具車**都要算進去**（列車經過時讀到低值是正確行為，韌體以 IR + ToF 融合處理）。
- 有目標時加高斯雜訊 `gauss(0, TOF_NOISE_SIGMA)`，四捨五入為整數、下限 0；`TOF_MAX` 不加雜訊。

### FaultInjector

位於「感測器計算」與「link」之間。世界模型不得包含任何故障邏輯。

| 故障 | 行為 |
|---|---|
| `tof_silent` | 不送 `TOF` |
| `tof_stuck` | 持續送進入故障當下的最後一個值 |
| `ir_stuck(id, value)` | 指定光束固定回報 value（變化不送） |

畫面上需同時顯示 ToF 真值與實際送出值，以及目前啟用的故障。

## 7. scenarios.py 與 UI

UI 以按鈕呈現，每個情境可手動執行，也可自動重複 N 次（量測用，N 由 UI 或命令列設定）。每個情境開始與結束在紀錄中寫入 `SCN,<name>,<start/end>`。

| 情境 | 腳本 |
|---|---|
| 1. 正常通過 | 列車從 spawn 出發，自動通過，消失後結束 |
| 2. 車輛受困（自動版） | 收到 `GATE,90` 後 0.5 s 將玩具車放進平交道中央；列車停下（`v == 0`）3 s 後移除玩具車；列車消失後結束。手動版則由使用者拖曳 |
| 3. 緊急按鈕 | 列車出發；模擬器不做額外動作（由現場按實體按鈕） |
| 4. ToF 故障 | 列車車頭過 A 光束後啟用 `tof_silent`；30 s 後或手動解除 |
| 5. 紅外線故障 | 啟用 `ir_stuck("A", 0)`（A 光束失效），列車出發 |

另有「重設」按鈕：清除故障、移除列車與玩具車。

### 畫面（先功能後美觀，先用方塊）

- 1280×720；軌道、道路、平交道區域、停車線、三道光束位置（被遮斷時變色）、ToF 射線
- 列車、玩具車、柵欄（依 `GATE` 角度畫旋轉的線段）、左右警示燈、軌道旁號誌
- `pico_view` 為 `UNKNOWN` 時畫灰色
- 資訊面板：連線狀態與 port、`STATE`、最近 RTT、TX/RX 計數、啟用中的故障、ToF 真值/送出值、最近 8 行 DROP

## 8. 紀錄與分析

### logger.py

- 每次執行建立 `logs/run_YYYYmmdd_HHMMSS.csv`
- 欄位：`t_host_us,kind,line`
- `kind`：`TX`、`RX`、`DROP`、`TXDROP`、`TXFAIL`、`CONNECT`、`DISCONNECT`、`SCN`
- 寫入需執行緒安全；每行 flush（Demo 中途當機也不丟資料）

### tools/analyze_latency.py

讀取 CSV，每個情境回合計算並輸出平均、最小、最大、標準差，另存一份 CSV 供畫圖：

- 警示啟動延遲：`TX IR,A,1` → 下一筆 `RX STATE,WARNING`
- 受困偵測反應：玩具車放入後第一筆 `TX TOF` 值 < `TOF_OBSTACLE_HINT` → 下一筆 `RX STATE,EMERGENCY`
- 連線 RTT：`TX PING,n` → `RX PONG,n`
- 若 PONG 含 Pico 時間戳，估計時鐘偏移 `θ = t_pico - (t_send + t_recv)/2`，並將 `EVT` 換算到主機時間軸

## 9. config.py 預設值

數值為模擬器假設，需同步寫入 `docs/protocol.md` 的「模擬器假設」一節交接給韌體組。

```python
# 序列埠 / 時序
PICO_VID = 0x2E8A
TOF_PERIOD_S = 0.050
PING_PERIOD_S = 1.0
DT_MAX = 0.1

# 幾何 (mm)
PX_PER_MM = 0.28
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

# 運動
V_CRUISE = 250                # mm/s
A_ACCEL = 100                 # mm/s²
A_BRAKE_MAX = 150             # mm/s²

# ToF
TOF_MAX = 8190                # 無目標
TOF_NOISE_SIGMA = 5
TOF_FOV_DEG = 25              # 錐形視野全角
TOF_RAYS = 9                  # 奇數，含正中央
TOF_OBSTACLE_HINT = 250       # 僅供分析腳本判斷「車已放入」；受困門檻由韌體決定
```

驗算（實作時寫成啟動檢查，不符就印警告）：

- 預警時間：`(CROSSING_X[0] - BEAMS["A"]) / V_CRUISE = 1500 / 250 = 6 s`，需大於韌體的 `t_warn + t_gate`（暫估 5 s）
- 煞車距離：`V_CRUISE² / (2·A_BRAKE_MAX) = 208 mm`；號誌須在車頭到達 `STOP_LINE_X - 208 = 1592` 前轉紅，列車才停得下來
- 每幀最大位移：`V_CRUISE · DT_MAX = 25 mm < TRAIN_LENGTH`，光束不會漏判

## 10. fake_pico.py（替身，不是韌體的參考實作）

在 `LoopbackTransport` 另一端執行（獨立執行緒），使用與 link.py 相同的 `LineReader` 與解析方式。極簡狀態機：

- `IDLE` 收到 `IR,A,1` → `WARNING`：每 0.5 s 交替送 `LAMP,1,0` / `LAMP,0,1`；2 s 後送 `GATE,90`
- 連續 5 筆 `TOF < 250` 且不在 `CROSSING` → `EMERGENCY`，送 `SIG,R`；連續 5 筆 ≥ 250 → 回 `WARNING`，送 `SIG,G`
- 收到 `IR,E,1` → `CROSSING`；收到 `IR,X,0`（且曾在 CROSSING）→ `IDLE`，送 `GATE,0`、`LAMP,0,0`
- 超過 500 ms 沒收到 `TOF` → `FAILSAFE`：`GATE,90`、`SIG,R`、燈號持續交替
- `PING,n` → `PONG,n,<自己的 perf_counter 微秒>`
- 每 1 s 重送目前的 `STATE`、`GATE`、`LAMP`、`SIG`（提案中的行為）
- 每個狀態轉移送 `STATE,<name>` 與 `EVT,<name>,<t_us>`
- 偶爾送一行非協定文字（例如 `dbg: tick`），用來測試 DROP 處理

## 11. 實作階段

一次只做一個階段。每階段完成後停下來，列出改動並說明如何驗證，等確認後再進下一階段。

| 階段 | 內容 | 驗收 |
|---|---|---|
| P1 | `config.py`、`logger.py`、`link.py`（LineReader、parse、Transport、Link 的 TX/RX 執行緒）、`fake_pico.py`；無畫面的命令列測試程式 | pytest 通過（LineReader 半行/多行/CRLF/垃圾、parse 三種錯誤、PONG 兩種格式）；跑 30 s 後 CSV 中 TOF 間隔平均 50.0 ms ±0.5、RTT 有值、DROP 有紀錄 |
| P2 | `world.py`、`sensors.py`（IR、ToF、FaultInjector）；最簡畫面：列車、玩具車、光束、ToF 射線 | pytest：IR 邊緣偵測、`dt` 上限下不漏判、ToF 幾何（列車、車、無目標）；畫面上光束遮斷會變色 |
| P3 | 依 `pico_view` 畫柵欄、燈號、號誌；`UNKNOWN` 灰色；滑鼠拖曳玩具車；列車依號誌煞車 | 接假 Pico：情境 1、2 手動版能完整跑完 |
| P4 | `scenarios.py`、UI 按鈕、自動重複 N 次、資訊面板 | 接假 Pico：5 個情境都能跑完；自動受困跑 10 次無人工介入 |
| P5 | `SerialTransport`、VID 自動尋找、斷線重連、重連後重送 IR | 無 Pico 時程式不當機並持續重試；執行中拔插 USB 能自動恢復，紀錄 DISCONNECT/CONNECT |
| P6 | `tools/analyze_latency.py`、`mqtt_logger.py` | 對 P4 產生的 CSV 輸出三項延遲統計；mqtt_logger 能收到 `mosquitto_pub` 手動發布的測試訊息 |

## 12. mqtt_logger.py

- paho-mqtt 2.x：`mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)`，callback 簽名依 2.x
- 訂閱 `crossing/#`，每筆寫入 `logs/mqtt_YYYYmmdd_HHMMSS.csv`：`t_host_us,topic,payload`；payload 若為 JSON 則另拆欄 `type,state,t_ms`
- 命令列參數 `--host`（預設 `localhost`）、`--port`（1883）
- 斷線自動重連
- README 註明 Mosquitto 2.x 預設只聽 localhost，需在 `mosquitto.conf` 加入 `listener 1883 0.0.0.0` 與 `allow_anonymous true`，並在 Windows 防火牆放行 TCP 1883

## 13. 待與組員確認（實作時以預設值進行，不要阻塞）

1. Pico 是否定期重送 `STATE/GATE/LAMP/SIG`（模擬器已能處理有或沒有兩種情況）
2. `PONG` 是否加上 Pico 時間戳（模擬器兩種格式都接受）
3. 無目標時 ToF 值 = 8190
4. 韌體 `t_warn + t_gate` 的實際值（影響 A 光束位置）
5. Pico 是否能接受重複收到相同的 `IR` 狀態
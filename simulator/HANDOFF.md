# 模擬器使用說明（給 B：sim_link、C：韌體）

模擬器負責畫列車與玩具車、計算虛擬紅外線與 ToF，經 USB 序列埠送給 Pico；畫面上的柵欄、燈號、號誌**只顯示 Pico 回傳的內容**。
你們不需要讀模擬器的程式碼，只需要：

1. **[docs/protocol.md](../docs/protocol.md)**：訊息格式與行為規則，`sim_link` 和韌體照這份做。
2. 本文件：怎麼裝、怎麼跑、出問題看哪裡。

## 1. 安裝（第一次，約 2 分鐘）

需要：Windows、[Python 3.12](https://www.python.org/downloads/)（安裝時勾選 py launcher）、可傳資料的 USB 線。

雙擊 **`setup.bat`**。它會建立 `.venv`、安裝套件、跑自我測試，最後顯示 `Setup OK`。

## 2. 執行

| 想做什麼 | 指令（在 `simulator` 資料夾） |
|---|---|
| 接 Pico 開模擬器 | 雙擊 `run.bat`（依 USB VID 自動找 Pico） |
| 指定 COM port | `run.bat --port COM5` |
| 沒有硬體，先看正常長什麼樣 | `run.bat --fake`（接「假 Pico」） |
| 自動跑 4+1 個情境各一回 | `run.bat --run all --exit-when-done` |
| 受困情境自動跑 10 回（量測用） | `run.bat --run 2 --repeat 10 --exit-when-done` |
| 分析最新一次紀錄的反應時間 | `.venv\Scripts\python tools\analyze_latency.py` |
| 只測序列埠、不開畫面（30 s） | `.venv\Scripts\python tools\link_cli.py --duration 30` |
| 收 Pico 的 MQTT 事件 | `.venv\Scripts\python mqtt_logger.py`（Mosquitto 設定見 [README](README.md#mosquitto-設定讓-pico-連得進來)） |

**同一時間只有一個程式能開 COM port。** 開模擬器前先關掉序列埠終端機、Thonny、VS Code Serial Monitor 等。

### 畫面

- 上排按鈕：情境 1 正常通過、2 受困（自動 / 手動）、3 緊急按鈕、4 ToF 故障、5 IR 故障、全部、重設。
- 第二排：每個情境重複次數 N、三個故障開關（`tof_silent`、`tof_stuck`、`ir_stuck(A,0)`）。
- 滑鼠可拖曳玩具車；鍵盤 T 派車、C 放出 / 收回玩具車、R 重設。
- 下方面板：

| 欄位 | 看什麼 |
|---|---|
| 連線 | `OK` + port + RTT。未連線時顯示重試次數與錯誤原因 |
| STATE / GATE / LAMP / SIG | Pico 最後回報的值；`UNKNOWN` 表示還沒收到 |
| TX / RX / DROP | 送出、收到、**無法辨識而丟棄**的行數 |
| 最近 DROP（右欄） | 最近 8 行被丟棄的內容，格式錯誤一眼可見 |
| ToF 真值 / 送出 | 模擬器算出的距離與實際送出的值（故障時不同） |

### 紀錄檔

每次執行都在 `logs\run_日期_時間.csv` 留下每一行收發，格式 `t_host_us,kind,line`：

| kind | 意義 |
|---|---|
| `TX` / `RX` | 送出 / 收到的訊息 |
| `DROP` | 收到但無法辨識的行 |
| `TXDROP` / `TXFAIL` | 未連線沒送出 / 寫入逾時 |
| `CONNECT` / `DISCONNECT` | 連線狀態變化 |
| `SCN` | 情境開始、結束、中止 |

**回報問題時請附上這個 CSV**，比截圖有用得多。

## 3. 給 B：測 `sim_link`

1. **先手動**：用序列埠終端機輸入 protocol.md 第 5 節左欄的訊息，確認韌體收得到、格式錯的行會被丟棄。
2. **接模擬器**：關掉終端機，執行 `run.bat`。
   - 面板「連線」變 `OK` → USB 通了。
   - RTT 有數字 → `PING`/`PONG` 正常。一直是 `—` 表示 `PONG` 沒回或格式錯，看右欄 DROP。
   - 按 T 派車，看 RX 數字有沒有增加、STATE 有沒有變。
3. **無畫面檢查**：`.venv\Scripts\python tools\link_cli.py --duration 30`。
   - `TOF 間隔`、`RTT` 必須 PASS。
   - `DROP`、`狀態序列` 接真 Pico 時只列 `[INFO]` 供參考（腳本與預期序列是為假 Pico 寫的）。

## 4. 給 C：韌體要滿足的條件

情境要跑得過，韌體參數需落在這些範圍（推導見 protocol.md 第 7 節）：

| 條件 | 值 |
|---|---|
| `IR,A,1` 到柵欄放下完成（`t_warn + t_gate`） | **< 6.0 s** |
| 受困時 `IR,A,1` 到送出 `SIG,R` | **< 4.37 s**，否則列車煞不住、照常通過 |
| 受困門檻 | 建議 **≥ 200 mm**（玩具車在道路邊緣時讀值最高約 194） |
| ToF 無目標 | 讀值 8190 |
| 列車經過 ToF 下方 | 讀值約 90–190，此時 E 或 X 至少一道遮斷，**不可判成受困** |

建議處理（protocol.md 7.5）：A 觸發後一直沒等到 E 要有逾時；只看到 `IR,E,1`（A 壞掉）要立刻放柵欄。

**模擬器沒有任何訊息能重設 Pico 的狀態。** 按「重設」只移除模擬器上的列車與玩具車；如果 Pico 停在 WARNING，柵欄會一直放下，直到韌體自己逾時或重開 Pico。

### 量測實驗數據

```
run.bat --run 2 --repeat 10 --exit-when-done
.venv\Scripts\python tools\analyze_latency.py
```

| 項目 | 定義 | 對應計畫書 |
|---|---|---|
| `warn` | `TX IR,A,1` → `RX STATE,WARNING` | 警示啟動延遲 |
| `trap` | 第一筆 `TOF` < 250 → `RX STATE,EMERGENCY` | 受困偵測反應時間 |
| `rtt` | `PING` → `PONG` | 序列埠來回時間 |
| `warn_evt` | `TX IR,A,1` → `EVT,WARNING`（換算到電腦時間） | 扣掉 USB 傳輸後的延遲；`PONG` 需帶 Pico 時間戳 |

**緊急事件搶占延遲**（按實體按鈕 → 反應）發生在 Pico 內部，模擬器看不到按下的時刻，需由韌體自己用 `EVT` 的兩個時間戳相減。

結果印在螢幕上，另存 `logs\run_xxx_latency.csv`（每筆樣本，可畫圖）。

## 5. 常見問題

| 現象 | 原因 / 處理 |
|---|---|
| 連線一直「未連線」 | COM port 被別的程式占用；或 USB 線只能充電；或韌體改了 USB VID → 用 `--port COMx` |
| 連線 OK 但柵欄、燈號一直灰色 | Pico 沒送 `GATE` / `LAMP` / `SIG`，或格式錯 → 看右欄 DROP |
| DROP 一直增加 | Pico 送的格式不對（大小寫、空白、欄位數）；`printf` 除錯訊息也會算在這裡，屬正常 |
| 受困時列車沒停 | `SIG,R` 太晚（超過 `IR,A,1` 後 4.37 s）或沒送 |
| 列車經過時跳 EMERGENCY | 韌體在 `CROSSING` 時仍在判受困，見第 4 節 |
| 按重設後柵欄還是放下 | 正常：Pico 狀態由韌體決定，見第 4 節 |
| 情境顯示「等待 Pico 回 IDLE」 | 每回合開始前會等 Pico 回 IDLE 且柵欄升起，最多 10 s，逾時照樣開始 |
| `mqtt_logger` 收不到 | Mosquitto 只聽 localhost 或防火牆擋 1883，見 README |

## 6. 不要改的東西

`config.py` 的數值與 protocol.md 第 7 節綁在一起（光束位置、速度、ToF 參數）。要改請先找模擬器負責人，兩份一起改。

## 7. 交接時的驗證結果（2026-12-16，假 Pico）

| 項目 | 結果 |
|---|---|
| `setup.bat`（已有 `.venv`） | 安裝完成，自我測試 83 passed |
| `setup.bat`（全新資料夾、找不到 Python） | 正確顯示錯誤訊息並停止 |
| `run.bat --fake --run all --exit-when-done` | 情境 1–5 完成 5、中止 0 |
| `run.bat --fake --run 2 --repeat 10 --exit-when-done` | 完成 10、中止 0；`trap` 平均 200.45 ms（197.2–205.7），`rtt` 平均 0.37 ms |
| `tools\link_cli.py --fake --duration 30` | 全部 PASS：TOF 間隔平均 50.001 ms（41.3–58.9），RTT 平均 0.44 ms |
| `python config.py`（場景參數驗算） | OK |

`trap` 約 200 ms 是假 Pico 的「連續 5 筆 × 50 ms」造成的，不是模擬器延遲；接真 Pico 後的數字才是實驗數據。

**尚未驗證（需要實體硬體，12/13 全系統串聯時一起測）：**

- 接真 Pico 的序列埠通訊
- 實際拔插 USB 後自動重連（只用程式模擬過）
- 用真的 Mosquitto 收 Pico 上傳的 MQTT（只用測試用的極簡 broker 驗證過）

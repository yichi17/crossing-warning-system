# 平交道模擬器

列車、受困車輛與感測器讀值由本模擬器產生，經 USB 序列埠送給 Pico 2 W；畫面上的柵欄、警示燈與號誌**只依 Pico 回傳的 `GATE`、`LAMP`、`SIG` 顯示**，模擬器本身不做任何判斷。

訊息格式以 [docs/protocol.md](../docs/protocol.md) 為準，其中第四節記錄本模擬器的場景幾何與時序，修改 `config.py` 時須同步更新。

![情境 1：列車通過平交道（以假 Pico 執行）](../docs/images/simulator-crossing.png)

## 安裝

需要 Python 3.10 以上（建議 3.12）。

**macOS**（在 `simulator/` 執行）：

```sh
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q
defaults write org.python.python NSAppSleepDisabled -bool YES    # 關閉 Python 的 App Nap，避免背景時停頓
```

**Windows**：雙擊 `setup.bat`，會建立 `.venv`、安裝套件並執行自我測試。

## 執行

以下以 macOS 為例；Windows 將 `.venv/bin/python main.py` 換成 `run.bat`，其他腳本使用 `.venv\Scripts\python`。

| 用途 | 指令 |
| --- | --- |
| 接實體 Pico（依 USB VID 自動尋找） | `.venv/bin/python main.py` |
| 指定序列埠 | `.venv/bin/python main.py --port <序列埠>` |
| 沒有硬體，接假 Pico | `.venv/bin/python main.py --fake` |
| 自動執行受困情境 10 回後結束 | `.venv/bin/python main.py --run 2 --repeat 10 --exit-when-done` |
| 無畫面的連線測試 | `.venv/bin/python tools/link_cli.py --duration 30` |
| 分析最新一次紀錄的反應時間 | `.venv/bin/python tools/analyze_latency.py` |
| 紀錄 MQTT 事件 | `.venv/bin/python mqtt_logger.py --host 127.0.0.1` |

同一時間只有一個程式能開啟序列埠，執行前先關閉其他序列埠終端機。

## 操作

畫面與 `main.py` 的指令說明、訊息皆為英文。

- 左側按鈕：Demo 情境 1–4（情境 2 有自動 auto 與手動拖曳 drag 兩版）與 Reset（重設）。情境 5（紅外線故障）為已知限制，只能以 `--run 5` 執行。
- 滑鼠左鍵拖曳玩具車。
- 快捷鍵：T 派出列車、C 放出或收回玩具車、R 重設、F 全螢幕、D 除錯資訊。
- 下方資訊卡顯示 Pico 狀態、感測器輸入、Pico 輸出與事件時間軸。
- 沒接 Pico 或拔掉 USB 時，程式照常執行並每 0.5 秒重試；插回後自動恢復，並重送目前遮斷中的光束。
- Reset 只移除畫面上的列車與玩具車，不會重設 Pico 的狀態。

## 紀錄檔

每次執行在 `logs/run_YYYYmmdd_HHMMSS.csv` 留下每一行收發，欄位為 `t_host_us,kind,line`：

| kind | 意義 |
| --- | --- |
| `TX`／`RX` | 送出／收到的訊息 |
| `DROP` | 收到但無法辨識的行（含 `LOG,` 除錯訊息） |
| `TXDROP`／`TXFAIL` | 未連線而沒送出／寫入逾時 |
| `CONNECT`／`DISCONNECT` | 連線狀態變化 |
| `SCN` | 情境開始、結束、中止 |

`tools/analyze_latency.py` 由紀錄計算每回合與各情境的平均、最小、最大與標準差，另存 `run_xxx_latency.csv` 與 `run_xxx_events.csv`：

| 項目 | 定義 |
| --- | --- |
| `warn` | `TX IR,A,1` → 下一筆 `RX STATE,WARNING` |
| `trap` | 回合內第一筆 `TX TOF` < 250 → 下一筆 `RX STATE,EMERGENCY` |
| `rtt` | `TX PING,n` → `RX PONG,n` |
| `warn_evt` | `TX IR,A,1` → `EVT,WARNING`；只適用於假 Pico |

只有正常結束的回合計入統計。實體 Pico 的正式量測使用根目錄的 `tools/measure.py`，見[量測報告](../docs/results/measurements.md)。

## MQTT 紀錄

`mqtt_logger.py` 訂閱 `crossing/#`，寫入 `logs/mqtt_YYYYmmdd_HHMMSS.csv`（`t_host_us,topic,payload,type,state,t_ms`）。broker 斷線或尚未啟動時會自動重連。

Mosquitto 2.x 預設只聽 localhost 且不允許匿名連線，須在 `mosquitto.conf` 加入下列設定，Pico 才能從 Wi-Fi 連入：

```text
listener 1883 0.0.0.0
allow_anonymous true
```

此設定不驗證身分，只應在 Demo 用的手機熱點上使用。Windows 另需放行 TCP 1883（系統管理員 PowerShell）：

```powershell
New-NetFirewallRule -DisplayName "Mosquitto 1883" -Direction Inbound -Protocol TCP -LocalPort 1883 -Action Allow
```

## 常見問題

| 現象 | 原因與處理 |
| --- | --- |
| 一直顯示 Offline（未連線） | 序列埠被其他程式占用、USB 線只能充電，或 USB VID 不同（以 `--port` 指定） |
| 已連線但柵欄、燈號是灰色 | 沒有收到 `GATE`、`LAMP`、`SIG`；按 D 查看最近被丟棄的行 |
| 受困時列車沒有停下 | `SIG,R` 晚於 `IR,A,1` 後 4.37 s，列車已停不下來 |
| 按 Reset 後柵欄仍然放下 | 正常：Pico 的狀態由韌體決定。`FAILSAFE` 須重新開機解除 |
| `mqtt_logger.py` 收不到訊息 | Mosquitto 只聽 localhost，或防火牆擋住 1883 |

## 檔案

| 檔案 | 職責 |
| --- | --- |
| `config.py` | 所有可調參數；`python config.py` 執行場景參數驗算 |
| `main.py`、`ui.py` | 進入點、主迴圈與操作；畫面繪製 |
| `world.py`、`sensors.py` | 列車與玩具車的物理；虛擬紅外線、ToF 與故障注入 |
| `scenarios.py` | 情境腳本與自動重複 |
| `link.py`、`link_proc.py` | 序列埠收發、解析與重連；在獨立子行程執行連線 |
| `fake_pico.py` | 假 Pico，供無硬體時開發與測試，不是韌體的參考實作 |
| `logger.py`、`mqtt_logger.py` | 序列埠紀錄；MQTT 事件紀錄（獨立程式） |
| `tools/` | `analyze_latency.py`、`link_cli.py` |
| `tests/` | pytest 單元測試 |

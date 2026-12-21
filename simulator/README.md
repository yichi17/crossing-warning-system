# 平交道模擬器（simulator/）

Pico 2 W 跑韌體，柵欄、燈號、警鈴、按鈕是麵包板上的實體元件；列車、受困車輛與感測器讀值由本模擬器產生，經 USB 序列埠送給 Pico。動畫上的柵欄、燈號、號誌只依 Pico 回傳的 `GATE`、`LAMP`、`SIG` 顯示。

規格見 [SPEC.md](SPEC.md)，序列埠協定以 [docs/protocol.md](../docs/protocol.md) 為準（其中「模擬器假設」一節記錄本模擬器的參數與行為，改 `config.py` 時需同步）。

**只是要使用模擬器（韌體、`sim_link` 組員）：看 [HANDOFF.md](HANDOFF.md)，雙擊 `setup.bat` 安裝、`run.bat` 執行即可。**

## 安裝

雙擊 `setup.bat`，或手動：

```powershell
cd simulator
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pytest -q
```

## 執行模擬器

```powershell
.venv\Scripts\python main.py                 # 依 USB VID 0x2E8A 自動尋找 Pico
.venv\Scripts\python main.py --port COM5     # 指定 port
.venv\Scripts\python main.py --fake          # 沒有硬體：接假 Pico
```

- 以 1920×1080 繪製，視窗依螢幕大小等比例縮放；按 F 切換全螢幕（接投影機時用）
- 左側操作欄：Demo 情境 1–4（2 有自動 / 手動兩版）與「重設」。情境 5、故障注入與重複次數不放在畫面上，需要時用 `--run`、`--repeat`
- 中間為平交道俯視圖；下方資訊卡顯示 Pico 狀態機、感測器輸入與 Pico 輸出、事件時間軸（畫面繪製在 `ui.py`）
- 滑鼠左鍵拖曳玩具車；按鍵 T 派車、C 放出玩具車、R 重設、F 全螢幕、D 顯示／隱藏除錯資訊（連線、TX/RX/DROP、最近 DROP 行）
- 沒接 Pico 或拔掉 USB 時程式照常執行並每 0.5 s 重試；插回後自動恢復，並重送目前遮斷中的光束

自動量測（不需操作）：

```powershell
.venv\Scripts\python main.py --run 2 --repeat 10 --exit-when-done     # 受困情境 10 回
.venv\Scripts\python main.py --run all --exit-when-done               # 情境 1–5 各一回
```

每次執行在 `logs\run_YYYYmmdd_HHMMSS.csv` 留下紀錄（`t_host_us,kind,line`）。

## 分析反應時間

```powershell
.venv\Scripts\python tools\analyze_latency.py                       # 分析最新的 run_*.csv
.venv\Scripts\python tools\analyze_latency.py logs\run_xxx.csv
```

輸出每回合與各情境的平均 / 最小 / 最大 / 標準差：

| 項目 | 定義 |
|---|---|
| `warn` | `TX IR,A,1` → 下一筆 `RX STATE,WARNING` |
| `trap` | 回合內第一筆 `TX TOF` < 250 → 下一筆 `RX STATE,EMERGENCY` |
| `rtt` | `TX PING,n` → `RX PONG,n` |
| `warn_evt` | `TX IR,A,1` → `EVT,WARNING`（換算到主機時間；需 PONG 含 Pico 時間戳） |

另存 `run_xxx_latency.csv`（每筆樣本，供畫圖）與 `run_xxx_events.csv`（EVT 換算到主機時間）。只有 `SCN,...,end` 的回合計入統計；被中止的回合（`abort`）仍列在樣本檔中。

## 序列埠連線測試（無畫面）

```powershell
.venv\Scripts\python tools\link_cli.py --fake --duration 30
.venv\Scripts\python tools\link_cli.py --duration 30          # 接實體 Pico
```

## MQTT 紀錄

```powershell
.venv\Scripts\python mqtt_logger.py                           # localhost:1883
.venv\Scripts\python mqtt_logger.py --host 192.168.1.10 --port 1883
```

訂閱 `crossing/#`，寫入 `logs\mqtt_YYYYmmdd_HHMMSS.csv`（`t_host_us,topic,payload,type,state,t_ms`；payload 為 JSON 時拆出後三欄）。broker 斷線或尚未啟動時會自動重連。

### Mosquitto 設定（讓 Pico 連得進來）

Mosquitto 2.x **預設只聽 localhost、且不允許匿名連線**，Pico 從 Wi-Fi 連不進來。在 `mosquitto.conf`（Windows 預設 `C:\Program Files\mosquitto\mosquitto.conf`）加入：

```
listener 1883 0.0.0.0
allow_anonymous true
```

並在 Windows 防火牆放行 TCP 1883（系統管理員 PowerShell）：

```powershell
New-NetFirewallRule -DisplayName "Mosquitto 1883" -Direction Inbound -Protocol TCP -LocalPort 1883 -Action Allow
```

重新啟動 Mosquitto 服務後，用手動發布測試：

```powershell
& "C:\Program Files\mosquitto\mosquitto_pub.exe" -h localhost -t crossing/test -m '{\"type\":\"evt\",\"state\":\"WARNING\",\"t_ms\":1234}'
```

`mqtt_logger.py` 的視窗應印出該訊息，CSV 中 `type,state,t_ms` 為 `evt,WARNING,1234`。

## 檔案

| 檔案 | 職責 |
|---|---|
| `HANDOFF.md` | 給組員的使用說明（黑盒使用） |
| `setup.bat` / `run.bat` | 一鍵安裝 / 執行（`run.bat` 參數直接傳給 `main.py`） |
| `config.py` | 所有可調參數（其他檔案不寫死數字）；`python config.py` 執行啟動驗算 |
| `main.py` | 進入點、pygame 主迴圈、繪圖、UI |
| `world.py` | 列車、玩具車、物理、快照 |
| `sensors.py` | 虛擬紅外線、ToF、FaultInjector |
| `link.py` | Transport（Serial / Loopback）、LineReader、parse、Link（TX/RX 執行緒、重連） |
| `fake_pico.py` | 假 Pico（測試替身，不是韌體參考實作） |
| `scenarios.py` | 情境腳本與自動重複 |
| `logger.py` | 紀錄 CSV |
| `mqtt_logger.py` | 獨立程式：MQTT 事件紀錄 |
| `tools/analyze_latency.py` | 從紀錄計算反應時間 |
| `tools/link_cli.py` | 無畫面連線測試 |
| `tests/` | pytest（`tests/mini_broker.py` 是測試用極簡 MQTT broker） |

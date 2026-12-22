# Demo 與量測操作流程（macOS）

以下指令都在 repo 根目錄執行。Demo 與量測一律用**正式版** `build/crossing.uf2`（蜂鳴器會響）；開發測試才用靜音版 `build-mute/`。

## 0. 事前準備
- 麵包板外部 5 V 打開，Pico 2 W 以 USB 接上筆電（`ls /dev/cu.usbmodem*` 看得到序列埠）。
- iPhone 個人熱點打開，**並停在「個人熱點」設定畫面**：iPhone 只有在這個畫面打開時才讓 Pico 找到。
- 模擬器環境：`/opt/homebrew/bin/python3.12 -m venv simulator/.venv && simulator/.venv/bin/pip install -r simulator/requirements.txt`（只需一次）。
- 關閉 Python 的 App Nap（只需一次）：`defaults write org.python.python NSAppSleepDisabled -bool YES`。

## 1. 啟動 broker 與 MQTT 紀錄（各開一個終端機視窗）
```sh
/opt/homebrew/opt/mosquitto/sbin/mosquitto -c ~/mosquitto-crossing.conf -v
cd simulator && .venv/bin/python mqtt_logger.py --host 127.0.0.1     # 寫入 simulator/logs/mqtt_*.csv
```

## 2. 燒錄正式版並確認連上 broker
```sh
picotool load -f -x build/crossing.uf2
```
- 約 5～25 秒後，mosquitto 視窗出現 `New client connected … as crossing-pico`。
- 沒有出現：確認 iPhone 停在個人熱點畫面。Pico 會自動重試，不需要重新燒錄。

## 3. Demo（模擬器畫面操作）
另開兩個終端機視窗：
```sh
python3 tools/demo_check.py --follow                 # 語音提示（情境 3 何時按按鈕、何時放開）
cd simulator && .venv/bin/python main.py              # 模擬器視窗
```
接投影機時按 F 切換全螢幕。依序點選左側的情境按鈕，每個情境跑完、列車消失後，再點下一個。畫面上只有情境 1–4：韌體不偵測紅外線故障（requirements.md「已知限制」），情境 5 不放在畫面上。

| 順序 | 情境 | 操作與應看到的結果 |
| --- | --- | --- |
| 1 | 1 Normal crossing（正常通過） | 列車過 A 光束：警示燈交替、蜂鳴器響；約 3 s 後柵欄平順放下；車尾通過 X 光束後柵欄才升起、警示停止 |
| 2 | 2 Trapped car (auto)（受困，自動） | 玩具車自動放進平交道：號誌轉紅，列車停在停車線前；車移開後號誌轉綠、列車通過 |
| （選）| 2 Trapped car (drag)（受困，手動） | **回合一開始、列車出發前**就把玩具車拖到平交道**中央**（ToF 視野只有 25°，偏離中央可能看不到）；轉紅後拖回路邊，號誌只轉綠一次 |
| 3 | 3 Emergency button（緊急按鈕） | 聽到「請按按鈕」時按麵包板上的實體按鈕（GP14）：立即轉紅；聽到「請按住 2 秒解除」時按住，聽到「可以放開」時放開 |
| 4 | 4 ToF sensor fault（ToF 故障） | 模擬器停止送 ToF：約 0.5 s 後進入 FAILSAFE，號誌紅、柵欄放下、蜂鳴器持續響。**一定放在最後** |

- **FAILSAFE 只能重新開機解除**（R5.4）：情境 4 之後，或模擬器關閉超過 0.5 s 後，要先重新開機才能再 Demo。方式：`picotool reboot -f`，或**拔插 Pico 的 USB 線**（Pico 靠 USB 供電，外部 5 V 不用關）。模擬器的 Reset 按鈕不會解除。重新開機後模擬器會自動重新連上序列埠，不用重開；MQTT 約 5～25 秒後恢復。
- 模擬器左下角的快捷鍵：T 派車、C 放／收玩具車、R 重設、F 全螢幕、D 除錯資訊。

## 4. Demo 後檢查紀錄
```sh
python3 tools/demo_check.py --mqtt "$(ls -t simulator/logs/mqtt_*.csv | head -1)"   # 預設檢查最新的 run_*.csv
```
每回合列出 ✅／❌：狀態順序、轉紅時間、紅燈期間列車沒有進入、柵欄平順、列車完全離開後才升起、MQTT 事件對應。

## 5. 延遲量測（各至少 10 筆）
燒錄正式版、連上 broker 後依序執行。每次之間要重新開機，因為模擬器結束後 Pico 會進入 FAILSAFE：
```sh
cd simulator
.venv/bin/python main.py --run 1 --repeat 10 --exit-when-done      # 警示啟動延遲，約 4 分鐘，不需操作
picotool reboot -f    # 等 broker 重新連上
.venv/bin/python main.py --run 2 --repeat 10 --exit-when-done      # 受困偵測反應時間，約 6 分鐘，不需操作
picotool reboot -f
.venv/bin/python main.py --run 3 --repeat 10 --exit-when-done      # 緊急事件搶占延遲，需按按鈕（另開 demo_check.py --follow 提示）
cd ..
python3 tools/measure.py simulator/logs/run_<情境1>.csv simulator/logs/run_<情境2>.csv simulator/logs/run_<情境3>.csv \
    --out docs/results/latency.csv
```
`tools/measure.py` 的量測定義見檔頭說明；所有時間都用電腦端的時間戳，USB 來回時間（PING → PONG）一併列在摘要中。結果見[量測報告](results/measurements.md)。

## 6. 常見問題
| 症狀 | 處理 |
| --- | --- |
| 模擬器顯示 FAILSAFE、什麼都不動 | `picotool reboot -f` 重新開機，或拔插 USB |
| 連不上 broker（`LOG,alive` 顯示 `comm=wifi_down`） | iPhone 打開個人熱點設定畫面並停在該畫面 |
| `picotool reboot -f` 不結束 | 已知的 macOS USB 問題（design.md 4.3）：序列埠消失再出現即代表已重新開機，Ctrl-C 結束 picotool |
| 找不到序列埠、`picotool info` 也找不到 | 重新插拔 USB（建議固定插同一個孔） |

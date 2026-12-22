# crossing — 平交道安全警示系統

混合模擬：Pico 2 W 執行 FreeRTOS 韌體並驅動麵包板上的實體元件；列車、受困車輛與感測器讀值由電腦端模擬器經 USB 序列埠提供。

## 目錄
- `firmware/`：Pico 2 W 韌體，C + Pico SDK + FreeRTOS-Kernel
  - `firmware/src/core/`：純 C 邏輯（狀態機、受困判定、逾時偵測），可在電腦上測試
  - `firmware/src/rtos/`：FreeRTOS tasks、輸出層、safety、MQTT
  - `firmware/src/hal/`：實體元件驅動 `hw_io.c`、模擬器序列埠通訊 `sim_link.c`
  - `firmware/src/hwtest/`：接線測試韌體
  - `firmware/include/`：共用標頭 `events.h`、`hw_io.h`、`sim_link.h`
  - `firmware/test/`：電腦端單元測試
- `simulator/`：電腦端模擬器（Python）
- `tools/`：實機情境測試、紀錄檢查與延遲量測
- 共用介面：`docs/protocol.md`、`firmware/include/events.h`、`firmware/include/hw_io.h`
- 文件：`docs/architecture.md`（架構）、`docs/requirements.md`（需求）、`docs/design.md`（設計）、`docs/hardware.md`（接線）、`docs/demo.md`（Demo 與量測流程）、`docs/results/`（量測結果）

## 指令
- 電腦端單元測試：
  `cmake -S firmware/test -B build-host && cmake --build build-host && ctest --test-dir build-host --output-on-failure`
- 只跑單一測試：`ctest --test-dir build-host -R <測試名稱> --output-on-failure`
- 模擬器測試：`cd simulator && .venv/bin/python -m pytest -q`
- tools 測試：`python3 -m unittest discover -s tools/tests`
- 韌體編譯（需設定 `PICO_SDK_PATH`、`FREERTOS_KERNEL_PATH`）：
  `cmake -S firmware -B build -DPICO_BOARD=pico2_w && cmake --build build`
- 產出的燒錄檔：`build/crossing.uf2`

## 工作規則
- 一次只做一項任務；完成後執行電腦端單元測試與韌體編譯，並附上指令輸出作為證據。
- `firmware/src/core/` 必須是純 C：不得 include `pico/`、`hardware/`、`FreeRTOS.h` 等標頭，時間一律由參數傳入。
- 修改共用介面檔時，同步更新兩端的實作（韌體、模擬器）與 `docs/design.md`，並在回報中列出修改原因與影響範圍。
- 檔案內容、commit 訊息與 PR 都不寫人名；需要說明來源時以模組稱呼（模擬器、硬體 I/O、韌體）。
- 文件與註解只描述目前的行為與理由，不寫日期、任務代號或修改歷程（這些留在 git 歷史）。
- 燒錄、LED、伺服、實際時序等無法在電腦上驗證的項目，列出實機驗證步驟交給我執行，不要宣稱已驗證。
- 送往 USB 序列埠的除錯輸出一律以 `LOG,` 開頭，避免與協定訊息混淆。

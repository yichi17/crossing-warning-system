# crossing — 平交道安全警示系統（嵌入式系統期末專題）

方案 3（混合模擬）：Pico 2 W 執行 FreeRTOS 韌體並驅動麵包板上的實體元件；列車、受困車輛與感測器讀值由電腦端模擬器經 USB 序列埠提供。

## 目錄與負責人
- `firmware/`：Pico 2 W 韌體，C + Pico SDK + FreeRTOS-Kernel
  - `firmware/src/core/`：純 C 邏輯（狀態機、受困判定、逾時偵測），可在電腦上測試 — 黃羿齊
  - `firmware/src/rtos/`：FreeRTOS tasks、輸出層、safety、MQTT — 黃羿齊
  - `firmware/hw_io.c`、`firmware/sim_link.c`／`.h`：吳柏霖交付，由黃羿齊匯入與維護
  - `firmware/test/`：電腦端單元測試
- `simulator/`：電腦端模擬器（Python）— 戴卓彥交付，由黃羿齊匯入與維護
- 共用介面（由黃羿齊定案）：`docs/protocol.md`、`firmware/events.h`、`firmware/hw_io.h`
- 執行計畫書：`docs/plan/平交道安全警示系統執行計畫書.md`（三人的分工與介面以第四節為準；與 `design.md` 衝突時以計畫書為準）
- 我的規格：`docs/specs/firmware/requirements.md`、`design.md`、`tasks.md`

## 指令
- 電腦端單元測試：
  `cmake -S firmware/test -B build-host && cmake --build build-host && ctest --test-dir build-host --output-on-failure`
- 只跑單一測試：`ctest --test-dir build-host -R <測試名稱> --output-on-failure`
- 韌體編譯（需設定 `PICO_SDK_PATH`、`FREERTOS_KERNEL_PATH`）：
  `cmake -S firmware -B build -DPICO_BOARD=pico2_w && cmake --build build`
- 產出的燒錄檔：`build/crossing.uf2`

## 工作規則
- 依 `tasks.md` 一次只做一項任務；完成後執行電腦端單元測試與韌體編譯，並附上指令輸出作為證據。
- `firmware/src/core/` 必須是純 C：不得 include `pico/`、`hardware/`、`FreeRTOS.h` 等標頭，時間一律由參數傳入。
- 修改共用介面檔時，同步更新兩端的實作（韌體、模擬器）與 `design.md`，並在回報中列出修改原因與影響範圍。
- repo 由黃羿齊統一管理（commit、PR、merge）；組員不加入 repo，也不需要與組員溝通或等待確認，所有修改由黃羿齊決定：
  - 組員交付的檔案先原樣匯入並單獨 commit，訊息註明來源與日期（例如「匯入吳柏霖 12/10 交付的 hw_io.c」）。
  - 需要修改組員的程式時可以直接改，但另開 commit，訊息說明改了什麼、為什麼，方便與原始交付對照。
- 燒錄、LED、伺服、實際時序等無法在電腦上驗證的項目，列出實機驗證步驟交給我執行，不要宣稱已驗證。
- 送往 USB 序列埠的除錯輸出一律以 `LOG,` 開頭，避免與協定訊息混淆。

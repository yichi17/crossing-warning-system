# 韌體實作任務（tasks.md）

- 負責人：黃羿齊
- 使用方式：Claude Code 一次只執行一項任務；每項完成後附上驗證指令與輸出，由我確認後勾選、commit，再 `/clear` 開始下一項
- 標記：【電腦】= Claude Code 可自行驗證；【實機】= 需由我燒錄到 Pico 2 W 驗證；【人工】= 需由我處理
- 日期為建議值，對齊計畫書：12/6 兩兩串聯、12/13 全系統串聯、12/20 數據完成

## 階段 0：專案基礎（12/1～12/2）

- [x] **T0 建立 repo 骨架** 【電腦】
  - 內容：依 `design.md` 第 6 節與 `CLAUDE.md` 建立目錄、`.gitignore`（含 `build*/`）、`README.md`
  - 驗證：`git status` 顯示預期檔案；目錄結構與 `design.md` 一致
- [x] **T1 共用介面** 【電腦】
  - 內容：依執行計畫書第四節寫成 `docs/protocol.md`、`firmware/events.h`、`firmware/hw_io.h`；12/9 改採吳柏霖交付的 `events.h`、`hw_io.h`，並匯入 `docs/wiring.md`
  - 驗證：標頭以 `-std=c11 -Wall -Wextra -Wpedantic -Werror` 通過語法檢查、不含 Pico／FreeRTOS 標頭；電腦端單元測試通過
- [x] **T2 電腦端測試環境** 【電腦】
  - 內容：`firmware/test/CMakeLists.txt`（Unity，FetchContent），加入一個必定通過的範例測試
  - 驗證：`CLAUDE.md` 中的電腦端測試指令全部通過

## 階段 1：core 純邏輯（12/3～12/5，皆【電腦】）

- [x] **T3 狀態機骨架**：`fsm_init`、`fsm_state_name`、IDLE → WARNING（R1.1）、`fsm_init(after_watchdog_reset=true)` 進入 FAILSAFE（R5.3）
- [x] **T4 警示計時**：`fsm_tick` 實作 WARNING → MONITOR（R2.1），含「時間未到不轉移」的測試
- [x] **T5 主要轉移**：MONITOR → EMERGENCY／CROSSING、EMERGENCY → MONITOR、CROSSING → IDLE、WARNING → CROSSING（Q5）、EMERGENCY → CROSSING（Q2）（R2.2、R2.4、R3.2、R3.3、R3.5、R3.6）
- [x] **T6 按鈕與故障**：`EV_BUTTON`（R4.1、R4.2、R4.3）、`EV_FAULT` 與 FAILSAFE 忽略所有事件（R5.1、R5.4）；Q1 解除方式見 T6a
- [x] **T7 obstacle_filter**：連續 N 筆判定、只在狀態改變時回報、門檻邊界值（R3.1、R3.3）
- [x] **T8 tof_monitor**：未開始前不逾時、剛好等於與超過逾時的邊界（R5.1）
- 每項驗證：新增的測試先失敗、實作後全部通過；`design.md` 2.1 轉移表的每一列都有對應測試

## 階段 2：韌體上板（12/5～12/9）

- [x] **T9 韌體建置骨架** 【電腦 + 實機】（12/10 完成：電腦編譯與實機驗證皆通過）
  - 內容：`firmware/CMakeLists.txt`、`FreeRTOSConfig.h`、一個讓板載 LED 閃爍的 task（Pico 2 W 的板載 LED 經 CYW43 控制）
  - 驗證：【電腦】韌體編譯成功並產生 `crossing.uf2`；【實機】燒錄後 LED 閃爍
- [x] **T9a 接線測試** 【電腦 + 實機】（12/10 完成：9 項元件與柵欄方向實機確認；按鈕快速按 30／30、長按 10／10）
  - 內容：`firmware/src/hwtest/hwtest_main.c` 與 `crossing_hwtest` 執行檔；只用 `hw_io`、不含 FreeRTOS，自動循環驅動柵欄、警示燈、號誌、警鈴，按鈕隨時可按並記錄觸發次數與間隔
  - 驗證：【電腦】韌體編譯成功並產生 `crossing_hwtest.uf2`；【實機】每個元件依序列埠說明動作、柵欄方向正確、按一次按鈕只觸發一次（快速按與長按各 10 次）
- [x] **T6a Q1 按鈕解除方式** 【電腦 + 實機】（12/17 完成：電腦端測試與韌體編譯通過；實機上靜音版 demo3、demo3b、demo3c 與 ping、demo1、demo2 全部通過，實體柵欄、警示燈、號誌由我確認一致）
  - 內容：Q1 決定為「觸發後再按一次並按住 2 秒解除」（R4.4），依列車位置回到 `IDLE`、`MONITOR` 或 `CROSSING`（R4.5），補進 `design.md` 轉移表；core 新增 `button_hold`；共用介面新增 `hw_button_is_pressed()`（`hw_io.h`）與 `EV_BUTTON_LONG`（`events.h`），協定 EVT 名稱加上 `BUTTON_LONG`；ObstacleTask 每次開啟受困偵測都重新計數；`tools/serial_scenario.py` 新增 demo3b、demo3c 與語音提示
  - 驗證：新增的測試先失敗、實作後全部通過；T6 的已知行為測試改為新的正確轉移；【實機】`serial_scenario.py` 的 demo3、demo3b、demo3c 全部通過
- [x] **T10 輸出層** 【電腦】（12/13 完成：電腦端測試與韌體編譯通過；實機行為於 T11 驗證）
  - 內容：`src/rtos/out.c`／`out.h`，直接使用吳柏霖交付的 `hw_io`、`sim_link`（原訂的替身已不需要）；core 新增 `fsm_event_name()`
  - 驗證：電腦端測試 `test_out`（FreeRTOS mutex 與 `hw_io` 用替身、`sim_link` 用真實版本）檢查實體與序列埠輸出一致、每一行都在 mutex 內送出；韌體編譯成功。主程式尚未呼叫，實機行為於 T11 驗證
- [x] **T11 主要 tasks** 【電腦 + 實機】（12/17 完成：電腦端測試與韌體編譯通過；實機上靜音版 ping、demo1、demo2、demo3 與正式版 demo1 全部通過，實體柵欄、警示燈、號誌、警鈴由我確認一致）
  - 內容：CrossingTask、ObstacleTask、SerialTask、GateTask、AlarmTask，`event_post()`／`event_post_from_isr()`；core 新增 `gate_motion`、`alarm_pattern`；開發用 CMake 選項 `CROSSING_MUTE_BUZZER`（預設關）；實機情境測試 `tools/serial_scenario.py`
  - 驗證：【電腦】`gate_motion`、`alarm_pattern` 測試先失敗再通過；韌體編譯成功。【實機】`tools/serial_scenario.py` 的 `ping`、`demo1`、`demo2`、`demo3` 全部通過（回傳的 `STATE`、`GATE`、`LAMP`、`SIG`、`EVT` 符合轉移表），並由我確認實體柵欄、警示燈、號誌、警鈴與回傳一致
- [x] **與吳柏霖串聯（12/6 前後）** 【人工 + 實機】：換上真正的 `hw_io`，確認實體柵欄、警示燈、號誌、警鈴、按鈕動作正確（12/20 勾選：T11 起所有實機測試都使用吳柏霖交付的 `hw_io.c`、`sim_link.c`；實體柵欄、警示燈、號誌、警鈴與回傳一致由我在 T11、T12、T13 與全系統串聯時確認，按鈕在 demo3～demo3c 與情境 3 正確觸發與長按解除）

## 階段 3：安全與通訊（12/10～12/12）

- [x] **T12 SafetyTask 與 watchdog** 【電腦 + 實機】（12/19 完成：電腦端測試與韌體編譯通過；實機上靜音版 ping、demo1、demo2、demo3、demo4 與 build-stuck 的 stuck 全部通過，實體柵欄、警示燈、號誌由我確認一致，watchdog 重新開機時柵欄沒有先升起）
  - 內容：SafetyTask（`src/rtos/safety.c`）每 100 ms 檢查 ToF 逾時（`tof_monitor`）與 5 個 task 的心跳；core 新增 `task_watch`、`safety_policy`；`main.c` 以 `watchdog_enable_caused_reboot()` 判斷 R5.3；FAILSAFE 開機時柵欄直接輸出放下的角度；測試用 CMake 選項 `CROSSING_TEST_STUCK_TASK`；`tools/serial_scenario.py` 持續送 `TOF`、新增 `--reboot`、`demo4`、`stuck`；SafetyTask 偵測到 `watchdog_reboot()`（`scratch[4]` 被改寫）時停止餵 watchdog，避免擋住 USB 要求的重新開機
  - 驗證：【實機】停止送 `TOF` 後進入 FAILSAFE；故意讓一個 task 卡住後系統重啟並進入 FAILSAFE
- [x] **T13 CommTask（Wi-Fi + MQTT）** 【實機】（12/19 完成：電腦端測試與韌體編譯通過；實機上 Mosquitto 收到的 `crossing/event` 與序列埠 `EVT` 一一對應、`crossing/status` 每 1 s 一則；途中關熱點與開機時沒有網路，demo1、demo2 照常通過、沒有 FATAL，開熱點後自動重連；網路版 demo4、stuck 通過，watchdog 重新開機時柵欄沒有先升起，由我確認）
  - 內容：CommTask（`src/rtos/comm.c`，優先權 1，不受 SafetyTask 監控）經 lwIP MQTT client 發布；core 新增 `mqtt_format`、`comm_backoff`；`out_snapshot()`；Wi-Fi 驅動與 lwIP task 優先權降為 1；FreeRTOS heap 128 KB；帳密放在不 commit 的 `firmware/comm_secrets.h`，沒有時編出停用網路的版本；`docs/protocol.md` 第二節定案；`tools/serial_scenario.py` 新增 `--net-off`、`--net-boot-off`
  - 驗證：筆電上的 Mosquitto 收到 `crossing/event` 與每秒的 `crossing/status`；關掉手機熱點時平交道功能不受影響（R6.3）

## 階段 4：整合與量測（12/13～12/20）

- [x] **全系統串聯（12/13）** 【人工 + 實機】：接上戴卓彥的模擬器，計畫書第七節的 4 個 Demo 情境全部通過（12/20 完成：模擬器子行程版 `ProcessLink`；靜音版與正式版 4 個情境都以 `tools/demo_check.py` 對照 MQTT 通過，情境 2 自動 10 回轉紅餘裕最小 +0.114 s；柵欄改為列車完全離開（`IR,X,0`）後才升起；正式版手動受困時發現受困判定反覆切換，受困門檻改為 300、新增解除門檻 320（遲滯區間），以 `serial_scenario.py demo2b` 實機 39/39 驗證，沒有遲滯的韌體會失敗；實體元件與動畫同步、蜂鳴器由我確認）
  - 操作流程：`docs/demo.md`
- [x] **T14 量測** 【實機】：警示啟動延遲、受困偵測反應時間、緊急事件搶占延遲，各至少 10 筆，存成 CSV（12/20 完成：正式版以模擬器情境 1、2、3 各跑 10 回，`tools/measure.py` 存成 `docs/measurements/t14.csv`；警示啟動延遲 29 筆平均 2.369 ms（最大 4.271）、受困偵測反應時間 10 筆平均 101.698 ms（含連續 3 筆確認；第 3 筆 → 轉紅平均 2.469 ms）、緊急事件搶占延遲 10 筆平均 2.162 ms（最大 4.349）；時間皆含 USB 傳輸，PING → PONG 中位數 1.43 ms）
- [x] **T15 對照規格審查** 【電腦】：請 subagent 依 `requirements.md` 逐條檢查實作與測試，只回報影響正確性的缺漏（12/20 完成：狀態機逐列對照 design.md 2.1 沒有錯誤，邊界值、參數表與 core 的純 C 限制都符合，電腦端測試 13/13 通過。回報 2 項缺漏，由我決定：R5.1 開機後收到第一筆讀值前不判定逾時，照 design.md 的決定在 requirements R5.1 補上例外；事件佇列滿時事件遺失不會重送，不做壓力測試，記錄為 design.md 第 3 節的已知限制（12/20 所有紀錄 `event_dropped`、`obst_dropped` 皆為 0））

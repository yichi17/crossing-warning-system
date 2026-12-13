# 韌體設計（design.md）

- 負責人：黃羿齊
- 對應需求：`requirements.md`（R1～R8、N1～N3）
- 狀態：草案。第 5 節的共用介面已於 12/9 定案（採用吳柏霖交付的標頭）；與計畫書衝突時以計畫書為準

## 1. 分層架構

```text
┌────────────── rtos/（FreeRTOS、需實機）────────────────┐
│ CrossingTask  ObstacleTask  GateTask  AlarmTask         │
│ CommTask      SafetyTask    out.c（輸出層）              │
└───────────────┬──────────────────────┬─────────────────┘
                │ 呼叫                  │ 呼叫
┌───────────────▼──────────┐  ┌───────▼─────────────────┐
│ core/（純 C、電腦可測）    │  │ I/O 層（吳柏霖）         │
│ crossing_fsm             │  │ hw_io    → 實體元件      │
│ obstacle_filter          │  │ sim_link → USB 序列埠    │
│ tof_monitor              │  └─────────────────────────┘
└──────────────────────────┘
```

設計原則：所有「判斷」都放在 `core/`，以純函式實作，輸入事件與目前時間、輸出應執行的動作；`rtos/` 只負責接收事件、呼叫 `core/`、把動作交給輸出層。如此狀態機的所有轉移都能在電腦上測試（N1）。

## 2. core/ 模組設計

### 2.1 crossing_fsm（R1～R5）

```c
#include "events.h"   /* event_t（純型別，不含 FreeRTOS） */
#include "hw_io.h"    /* hw_signal_t（只用標準型別，不含 Pico SDK） */

typedef enum { ST_IDLE, ST_WARNING, ST_MONITOR, ST_EMERGENCY, ST_CROSSING, ST_FAILSAFE } fsm_state_t;

typedef struct {
    fsm_state_t state;
    uint32_t    warn_start_ms;       /* WARNING 開始時間 */
    bool        emergency_by_button; /* R4.2：按鈕觸發不自動解除 */
} fsm_t;

typedef struct {
    bool        state_changed;
    fsm_state_t new_state;
    bool        set_gate;   int gate_deg;
    bool        set_alarm;  bool alarm_on;          /* 警示燈閃爍 + 警鈴 */
    bool        set_signal; hw_signal_t signal;
    bool        set_obstacle_check; bool obstacle_check_on;
} fsm_actions_t;

void fsm_init(fsm_t *f, bool after_watchdog_reset, fsm_actions_t *out);  /* R5.3；out 填入初始狀態的完整輸出 */
void fsm_handle_event(fsm_t *f, const event_t *ev, uint32_t now_ms, fsm_actions_t *out);
void fsm_tick(fsm_t *f, uint32_t now_ms, fsm_actions_t *out);            /* 警示計時（R2.1） */
const char *fsm_state_name(fsm_state_t s);                               /* 給 STATE 訊息；不合法的值回 "UNKNOWN" */
```

- `fsm_actions_t` 中只有設了旗標（`set_*`）的輸出需要改變，其餘維持原樣。`fsm_handle_event`、`fsm_tick` 每次呼叫先把 `out` 清為全 0。
- `fsm_tick` 的計時條件：`(int32_t)(now_ms - warn_start_ms) >= WARNING_DELAY_MS`。R2.1 為「**達到**」，剛好等於即轉移（與 R5.1「超過」的 `tof_monitor` 不同）；以有號數差值處理溢位，`now_ms` 早於 `warn_start_ms` 時不轉移（不提早放下柵欄）。
- `fsm_init` 的 `out` 會設定**所有**輸出與 `state_changed = true`，讓開機時實體元件與模擬器都有明確的初始值，並送出第一則 `STATE`：

| 初始狀態 | 條件 | 柵欄 | 警示 | 號誌 | 受困偵測 |
| --- | --- | --- | --- | --- | --- |
| IDLE | 一般開機 | `GATE_UP_DEG` | 關 | 綠 | 關 |
| FAILSAFE | watchdog 造成的重新開機（R5.3） | `GATE_DOWN_DEG` | 開 | 紅 | 關 |

狀態轉移表（未列出的組合一律忽略）：

| 目前狀態 | 事件／條件 | 下一狀態 | 動作 | 需求 |
| --- | --- | --- | --- | --- |
| IDLE | `EV_IR_APPROACH` | WARNING | 警示開、記錄 `warn_start_ms` | R1.1 |
| WARNING | tick：經過 `WARNING_DELAY_MS` | MONITOR | 柵欄放下、受困偵測開 | R2.1 |
| WARNING | `EV_IR_ENTRY` | CROSSING | 柵欄放下（受困偵測本來就是關的） | R2.4 |
| MONITOR | `EV_OBSTACLE` | EMERGENCY | 號誌紅、`emergency_by_button = false`（受困偵測維持開啟） | R3.2 |
| MONITOR | `EV_IR_ENTRY` | CROSSING | 受困偵測關 | R3.5 |
| EMERGENCY（受困觸發，`emergency_by_button == false`） | `EV_CLEAR` | MONITOR | 號誌綠 | R3.3、R4.2 |
| EMERGENCY | `EV_IR_ENTRY` | CROSSING | 柵欄放下、警示開、受困偵測關；號誌維持紅；`emergency_by_button = false` | R3.6 |
| CROSSING | `EV_IR_EXIT` | IDLE | 柵欄升起、警示關、號誌綠 | R2.2 |
| IDLE、WARNING、MONITOR、CROSSING | `EV_BUTTON` | EMERGENCY | 柵欄放下、警示開、號誌紅、`emergency_by_button = true`；受困偵測不變 | R4.1 |
| EMERGENCY | `EV_BUTTON` | EMERGENCY（不轉移） | 只設 `emergency_by_button = true`，不輸出動作 | R4.3 |
| 非 FAILSAFE | `EV_FAULT` | FAILSAFE | 柵欄放下、警示開、號誌紅、受困偵測關（四項全部重新下令） | R5.1 |
| FAILSAFE | 任何事件（含 `EV_FAULT`、`EV_BUTTON`） | FAILSAFE | 無 | R5.4 |

Q1 決定後補進此表（T6a；Q2、Q5 已於 12/10 決定，見 R3.6、R2.4）。

- **判斷順序**：`fsm_handle_event` 先檢查 FAILSAFE（忽略一切），再處理 `EV_FAULT`、`EV_BUTTON` 這兩個跨狀態的規則，最後才依目前狀態查上表其餘各列。
- **按鈕觸發的輸出一律相同**（R4.1）：從 WARNING 按下時，若只設號誌紅，`fsm_tick` 已不在 WARNING 而不會放下柵欄，列車接近時柵欄停在升起位置；因此不論來源都放下柵欄並開啟警示。受困偵測不變：EMERGENCY 忽略 `EV_OBSTACLE`，按鈕觸發時也不接受 `EV_CLEAR`，開或關都不影響結果。
- **`EV_FAULT` 與 `fsm_init(after_watchdog_reset = true)` 共用 `enter_failsafe()`**，四項輸出全部重新下令，不依賴進入前的輸出狀態。
- **Q1 決定前的已知行為**：按鈕觸發的 EMERGENCY 只能經 `EV_IR_ENTRY`（R3.6）離開，見 requirements.md Q1。

- 進入 CROSSING 的三條路徑（R2.4、R3.5、R3.6）不論從哪裡進來，結果都是「柵欄放下、警示開、受困偵測關」；只對可能尚未成立的輸出下令，重複下令同一值無副作用。
- CROSSING → IDLE 一律設號誌綠：走 R3.6 時號誌在通過期間為紅燈；走一般路徑時本來就是綠燈，重設無副作用。

### 2.2 obstacle_filter（R3.1、R3.3）

```c
typedef enum { OBST_NONE, OBST_DETECTED, OBST_CLEARED } obst_result_t;
typedef struct { uint8_t below_cnt, above_cnt; bool present; } obstacle_filter_t;

void          obstacle_filter_reset(obstacle_filter_t *f);
obst_result_t obstacle_filter_update(obstacle_filter_t *f, uint16_t mm);  /* 只在狀態改變時回傳 DETECTED/CLEARED */
```

### 2.3 tof_monitor（R5.1）

```c
typedef struct { uint32_t last_ms; bool started; } tof_monitor_t;
void tof_monitor_reset(tof_monitor_t *m);                                /* 回到「尚未開始」 */
void tof_monitor_feed(tof_monitor_t *m, uint32_t now_ms);
bool tof_monitor_timed_out(const tof_monitor_t *m, uint32_t now_ms);     /* 超過 TOF_TIMEOUT_MS */
```

- **超過才算逾時**：`(int32_t)(now_ms - last_ms) > TOF_TIMEOUT_MS`，剛好等於不算。
- **以有號數差值比較**：`feed` 由 ObstacleTask 呼叫、`timed_out` 由 SafetyTask 呼叫。若 SafetyTask 先取得 `now_ms`，被較高優先權的 ObstacleTask 搶先 `feed` 了較新的時間，無號數相減會得到極大值而誤判逾時；有號數差值為負時視為未逾時。此寫法也能正確處理 `uint32_t` 毫秒計數約 49.7 天的溢位。
- **不鎖住**：逾時後再收到讀值即恢復未逾時；進入 FAILSAFE 後不可解除（R5.4）由狀態機負責。
- **限制：尚未開始前不逾時**：開機後收到第一筆讀值前一律回 `false`，避免模擬器尚未連上就進入 FAILSAFE。代價是若模擬器自始至終未連上，系統不會進入 FAILSAFE；Demo 時必定先接上模擬器，因此接受此限制。
- 跨 task 共用時的臨界區保護屬 T12（SafetyTask）。

## 3. rtos/ task 設計

| Task | 優先權 | 觸發 | 工作 | 需求 |
| --- | --- | --- | --- | --- |
| CrossingTask | 最高（應用層） | 事件佇列（長度 16，所有事件共用），逾時 20 ms 以執行 `fsm_tick` | `EV_TOF_SAMPLE` 直接轉送給 ObstacleTask，不經狀態機、不送 `EVT`；其他事件呼叫 `crossing_fsm`，把動作交給輸出層，送 `EVT` | R1～R5、R8 |
| ObstacleTask | 高 | CrossingTask 轉送的 ToF 讀值（佇列長度 8） | 每筆讀值：餵 `tof_monitor`；若受困偵測開啟則呼叫 `obstacle_filter`，結果送進事件佇列 | R3、R5.1 |
| GateTask | 中 | 目標角度（task notification） | 每 `GATE_STEP_MS` 朝目標移動 `GATE_STEP_DEG` | R2.3 |
| AlarmTask | 中 | 每 `LAMP_PERIOD_MS` | 警示開啟時左右交替閃爍、警鈴持續 | R1.2、R1.3 |
| SafetyTask | 中 | 每 100 ms | 檢查 ToF 逾時與各 task 心跳；全部正常才 `watchdog_update()` | R5.1、R5.2 |
| CommTask | 最低 | 紀錄佇列 + 每 1 s | Wi-Fi 連線、MQTT 發布；失敗只重試不影響其他 task | R6 |

- **CrossingTask 的迴圈**：等待事件最多 20 ms；收到事件就處理，且**每一圈都呼叫 `fsm_tick`**，不只在等待逾時時呼叫，避免事件密集（如每 50 ms 一筆 `EV_TOF_SAMPLE`）時延後 WARNING → MONITOR 的轉移。
- **共享狀態**：「警示是否開啟」「受困偵測是否開啟」以 `volatile` 旗標加臨界區保護，由 CrossingTask 寫入、其他 task 讀取。
- **輸出層 `out.c`**（R7.1，T10）：韌體中唯一驅動實體元件與寫入 USB 序列埠的地方，介面見 `src/rtos/out.h`。
  - 狀態類：`out_gate(deg)`、`out_lamp(left, right)`、`out_signal(s)` 在**同一個臨界區內**依序呼叫 `hw_*_set` 與 `sim_link_send_*`，使實體與模擬器一致；`out_state(s)` 只送 `STATE`（沒有實體元件）。
  - 警鈴：`out_buzzer(on)` **只驅動實體**。協定沒有警鈴訊息，模擬器以 `LAMP` 是否交替閃爍推知警鈴（R1.2：警示燈與警鈴總是同時開關），因此不修改共用協定（12/13 決定）。
  - 事件與除錯：`out_evt(type, t_us)` 送 `EVT,<name>,<t_us>`（R8.1），名稱由 core 的 `fsm_event_name()` 提供，`EV_TOF_SAMPLE` 不送；`out_log(fmt, …)` 自動加上 `LOG,` 前綴，內文的換行改為空白、超過 120 字元截斷，確保一筆 LOG 只佔一行。
  - 定期重送：輸出層記住 `STATE`、`GATE`、`LAMP`、`SIG` 的目前值，`out_resend_all()` 在同一個臨界區內重送（`STATE` 尚未送過則略過），不再呼叫 `hw_io`。由哪個 task、多久呼叫一次於 T11 決定（protocol.md 提議 1 秒）。
  - **mutex 範圍**：一把非遞迴 mutex 保護全部序列埠讀寫，包括 `out_serial_poll()`（持鎖呼叫 `sim_link_poll()`，其中回覆的 `PONG` 也受保護）。因此 `sim_link` 的事件出口在持鎖時被呼叫，**出口內不可呼叫 `out_*`**，只能把事件送進佇列。
  - **只能在 task 中呼叫，不可在 ISR 中呼叫**（N2）。排程器啟動前（開機時的初始輸出）只有一個執行緒，不上鎖。
  - 開機順序：`out_init()`（建立 mutex、`hw_init()`）→ `sim_link_init(sink)` → 依 `fsm_init()` 的動作輸出初始狀態 → `vTaskStartScheduler()`；由 T11 的 `main.c` 執行。
  - **已知行為（T12 處理）**：`hw_init()` 會先把柵欄轉到升起位置；watchdog 重開機時 `fsm_init()` 隨即要求進入 FAILSAFE 放下柵欄，因此柵欄會短暫升起再放下。T12 決定是否讓 `out_init()` 接收初始角度。
- **序列埠的 RX**：`sim_link_poll()` 不會阻塞，由 RTOS 層的 task 每 1～5 ms 呼叫；`sim_link` 解析後呼叫開機時以 `sim_link_init(sink)` 註冊的回呼，回呼內呼叫 `event_post()`（第 5.2 節）；`TOF` 讀值轉成 `EV_TOF_SAMPLE` 事件（依計畫書，所有事件共用同一個佇列）。
- **佇列負擔**：`EV_TOF_SAMPLE` 每 50 ms 一筆，CrossingTask 收到後立即轉送，不影響緊急事件的處理；T11 實機驗證時確認事件佇列不會滿。

## 4. 建置與測試設計

- **韌體**：`firmware/CMakeLists.txt` 使用 `pico_sdk_import.cmake`（取自 Pico SDK 2.2.0 `external/`）與 `FreeRTOS_Kernel_import.cmake`（取自 raspberrypi/FreeRTOS-Kernel 的 `portable/ThirdParty/GCC/RP2350_ARM_NTZ/`，依 `PICO_BOARD` 自動選用 `RP2350_ARM_NTZ` port）；兩者分別讀取 `PICO_SDK_PATH`、`FREERTOS_KERNEL_PATH`。`PICO_BOARD=pico2_w`；啟用 USB stdio、關閉 UART stdio。
  - FreeRTOS 以**單核**（`configNUMBER_OF_CORES 1`）執行，heap_4、tick 1 ms，設定於 `src/rtos/FreeRTOSConfig.h`；啟用堆疊溢位與記憶體不足 hook（印出 `LOG,FATAL,…` 後 `panic()`）。
  - `src/core/` 編成靜態函式庫 `crossing_core`（與電腦端測試同一批檔案）；`hw_io.c`、`sim_link.c` 與 `src/rtos/` 編進執行檔 `crossing`。
  - 板載 LED 經 CYW43 控制，連結 `pico_cyw43_arch_sys_freertos`；`cyw43_arch_init()` 須在排程器啟動後於 task 內呼叫。T13 加入 MQTT 時改為 `pico_cyw43_arch_lwip_sys_freertos`。
- **接線測試韌體 `crossing_hwtest`**（T9a）：與 `crossing` 同一個 `CMakeLists.txt`，`cmake --build build` 一併產生 `build/crossing_hwtest.uf2`。只連結 `hw_io.c`，不含 FreeRTOS、狀態機與 `sim_link`，把變因限縮在接線與 `hw_io.c`；自動循環驅動每個元件並以 `LOG,HWTEST,…` 說明應看到的結果，按鈕事件記錄累計次數與間隔（中斷只記時間，主迴圈列印）。換元件、搬動麵包板或 Demo 前可重複使用；測完燒回 `crossing.uf2`。
- **電腦端測試**：`firmware/test/CMakeLists.txt` 只編譯 `src/core/*.c` 與 `test/*.c`，使用 Unity 測試框架（以 CMake FetchContent 取得）；以 `ctest` 執行。
  - `test_sim_link`、`test_out` 另外加入 `test/stubs/` 的替身（Pico SDK 的 `printf`／`getchar`、FreeRTOS 的 mutex 與排程器狀態、`hw_io`），替身只加在這兩個測試的 include 路徑，不影響 core 的純 C 檢查。`test_out` 使用吳柏霖交付的真實 `sim_link.c`，檢查實際送出的序列埠字串，並檢查每一行輸出與每次 `hw_io` 呼叫都在持有 mutex 時發生。
- **測試對應**：第 2.1 節轉移表的每一列至少一個測試；`obstacle_filter`、`tof_monitor` 的門檻與邊界各至少一個測試。
- **量測**：`EVT` 訊息附 `time_us_64()` 時間戳；必要時以 GP26／GP27 翻轉電位供邏輯分析儀量測。

## 5. 共用介面（12/9 定案）

依執行計畫書第四節寫成下列共用檔案；**內容以這些檔案為準**，本節只摘要設計考量。

### 5.1 序列埠與 MQTT 協定（`docs/protocol.md`）

照計畫書「介面一」「介面三」，另補充：除錯輸出以 `LOG,` 開頭、`PONG` 由 `sim_link` 直接回覆、`EVT` 的事件名稱；待決事項（含 Q3 的 `RESET`）列在該檔第三節。

### 5.2 `firmware/events.h`

- 採用吳柏霖的版本（12/9 交付）。事件種類照計畫書；`event_t.value` 存 `EV_TOF_SAMPLE` 的距離（mm），其他事件為 0；`event_t.t_us` 為 64 位元（`time_us_64()`），不會溢位。
- 只使用標準 C 型別，不 include FreeRTOS 或 Pico SDK，`core/` 可在電腦上編譯與測試（N1）。
- 事件投遞函式 `event_post()`、`event_post_from_isr()` 不放在共用介面：`sim_link` 以回呼（`sim_event_sink_t`）交出事件，按鈕以 `hw_button_init()` 的回呼通知，因此投遞函式屬 RTOS 層內部介面，宣告在 `firmware/src/rtos/`（T11），由黃羿齊提供。

### 5.3 `firmware/hw_io.h`

採用吳柏霖的版本（12/9 交付）：計畫書的 5 個函式，另加 `hw_init()`（開機時呼叫一次，輸出進入安全初始狀態）。
- `hw_signal_t`（`HW_SIG_OFF`、`HW_SIG_RED`、`HW_SIG_GREEN`）同時供狀態機（`fsm_actions_t`）與 `sim_link_send_signal()` 使用。
- 腳位 `HW_PIN_*`、柵欄角度 `HW_GATE_UP_DEG`／`HW_GATE_DOWN_DEG`、按鈕去彈跳時間定義在此檔，接線見 `docs/wiring.md`。
- `hw_button_init` 的回呼在中斷中執行，只能呼叫 `event_post_from_isr()`（N2）。

### 5.4 sim_link 介面（吳柏霖實作，`firmware/sim_link.h`）

```c
void sim_link_init(sim_event_sink_t sink);   /* 註冊事件出口 */
void sim_link_poll(void);                    /* 不阻塞，週期性呼叫 */
void sim_link_send_state(const char *name);
void sim_link_send_gate(uint8_t deg);
void sim_link_send_lamp(bool left, bool right);
void sim_link_send_signal(hw_signal_t color);
void sim_link_send_evt(const char *name, uint64_t t_us);
```

- 多個 task 呼叫 `sim_link_send_*` 時，由輸出層以 mutex 保護，避免兩行訊息交錯。

## 6. 目錄結構

```text
firmware/
├─ CMakeLists.txt
├─ pico_sdk_import.cmake、FreeRTOS_Kernel_import.cmake   建置匯入檔（T9）
├─ events.h、hw_io.h   共用介面
├─ hw_io.c、sim_link.c/.h   吳柏霖交付，黃羿齊維護
├─ src/
│  ├─ core/            crossing_fsm.c/.h、obstacle_filter.c/.h、tof_monitor.c/.h、config.h
│  ├─ rtos/            main.c、tasks.c、out.c、safety.c、comm.c、FreeRTOSConfig.h
│  └─ hwtest/          hwtest_main.c（接線測試韌體 crossing_hwtest，T9a）
└─ test/
   ├─ CMakeLists.txt
   ├─ test_crossing_fsm.c、test_obstacle_filter.c、test_tof_monitor.c、test_sim_link.c、test_out.c
   └─ stubs/           替身：Pico SDK（pico/、pico_stub.c）、FreeRTOS（freertos/）、hw_io（hw_io_fake.c）
```

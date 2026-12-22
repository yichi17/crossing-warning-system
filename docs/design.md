# 韌體設計

本文件說明韌體各模組的設計與取捨。需求編號（R1～R8、N1～N3）見 [requirements.md](requirements.md)，系統整體架構見 [architecture.md](architecture.md)，序列埠與 MQTT 格式見 [protocol.md](protocol.md)。

## 1. 分層架構

```text
┌────────────── rtos/（FreeRTOS、需實機）────────────────┐
│ CrossingTask  ObstacleTask  GateTask  AlarmTask         │
│ CommTask      SafetyTask    out.c（輸出層）              │
└───────────────┬──────────────────────┬─────────────────┘
                │ 呼叫                  │ 呼叫
┌───────────────▼──────────┐  ┌───────▼─────────────────┐
│ core/（純 C、電腦可測）    │  │ hal/                    │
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

typedef enum { TRAIN_NONE, TRAIN_APPROACHING, TRAIN_ON_CROSSING } train_pos_t; /* R4.5 */

typedef struct {
    fsm_state_t state;
    uint32_t    warn_start_ms;       /* WARNING 開始時間 */
    bool        emergency_by_button; /* R4.2：按鈕觸發不自動解除 */
    bool        release_armed;       /* R4.4：觸發之後又按過按鈕，長按才會解除 */
    train_pos_t train_pos;           /* R4.5：只在 EMERGENCY 中使用，解除時決定去處 */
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
| CROSSING | `EV_IR_EXIT`（X 光束恢復，列車完全離開） | IDLE | 柵欄升起、警示關、號誌綠 | R2.2 |
| IDLE、WARNING、MONITOR、CROSSING | `EV_BUTTON` | EMERGENCY | 柵欄放下、警示開、號誌紅、`emergency_by_button = true`；受困偵測不變 | R4.1 |
| EMERGENCY | `EV_BUTTON` | EMERGENCY（不轉移） | 只設 `emergency_by_button = true`；若原本已是按鈕觸發，設 `release_armed = true`；不輸出動作 | R4.3、R4.4 |
| EMERGENCY | `EV_IR_APPROACH` | EMERGENCY（不轉移） | `train_pos` 為 NONE 時改為 APPROACHING；不輸出動作 | R4.5 |
| EMERGENCY | `EV_IR_EXIT` | EMERGENCY（不轉移） | `train_pos = NONE`；不輸出動作 | R4.2、R4.5 |
| EMERGENCY（`emergency_by_button && release_armed`），`train_pos == NONE` | `EV_BUTTON_LONG` | IDLE | 柵欄升起、警示關、號誌綠、受困偵測關 | R4.4、R4.5 |
| EMERGENCY（同上），`train_pos == APPROACHING` | `EV_BUTTON_LONG` | MONITOR | 柵欄放下、警示開、號誌綠、受困偵測開（重新計數） | R4.4、R4.5 |
| EMERGENCY（同上），`train_pos == ON_CROSSING` | `EV_BUTTON_LONG` | CROSSING | 柵欄放下、警示開、號誌綠、受困偵測關 | R4.4、R4.5 |
| 非 FAILSAFE | `EV_FAULT` | FAILSAFE | 柵欄放下、警示開、號誌紅、受困偵測關（四項全部重新下令） | R5.1 |
| FAILSAFE | 任何事件（含 `EV_FAULT`、`EV_BUTTON`） | FAILSAFE | 無 | R5.4 |

- **判斷順序**：`fsm_handle_event` 先檢查 FAILSAFE（忽略一切），再處理 `EV_FAULT`、`EV_BUTTON` 這兩個跨狀態的規則，最後才依目前狀態查上表其餘各列。
- **按鈕觸發的輸出一律相同**（R4.1）：從 WARNING 按下時，若只設號誌紅，`fsm_tick` 已不在 WARNING 而不會放下柵欄，列車接近時柵欄停在升起位置；因此不論來源都放下柵欄並開啟警示。受困偵測不變：EMERGENCY 忽略 `EV_OBSTACLE`，按鈕觸發時也不接受 `EV_CLEAR`，開或關都不影響結果。
- **`EV_FAULT` 與 `fsm_init(after_watchdog_reset = true)` 共用 `enter_failsafe()`**，四項輸出全部重新下令，不依賴進入前的輸出狀態。
- **按鈕觸發的緊急狀態以長按解除**（R4.4、R4.5）：
  - **就緒旗標 `release_armed`**：觸發（或 R4.3 標記）緊急的那次按壓不論按多久都不解除，否則一按下去、按久一點就自己解除。只有在已是按鈕觸發時再按一次，旗標才設為 true；每次進入 EMERGENCY 都清除。`EV_BUTTON_LONG` 同時要求 `emergency_by_button`，作為第二道保護。
  - **列車位置 `train_pos`**：解除後若一律回到 IDLE，列車接近中解除會讓柵欄在列車到來前升起（之後的 `EV_IR_ENTRY` 在 IDLE 被忽略）；若一律回到 MONITOR，沒有列車時柵欄會一直放下。因此進入 EMERGENCY 時依來源狀態記錄列車位置，期間依 `EV_IR_APPROACH`／`EV_IR_EXIT` 更新。
  - 解除時號誌一律轉綠：解除代表人已確認危險排除；四項輸出全部重新下令。
  - 回到 MONITOR 時重新開啟受困偵測，ObstacleTask 每次收到「開」都重設 `obstacle_filter`（第 3 節）；若車仍在，`OBSTACLE_CONFIRM_N` 筆後再次進入 EMERGENCY。

- 進入 CROSSING 的三條路徑（R2.4、R3.5、R3.6）不論從哪裡進來，結果都是「柵欄放下、警示開、受困偵測關」；只對可能尚未成立的輸出下令，重複下令同一值無副作用。
- **安裝前提：E 光束必須在 ToF 視野之前**（R3.5）：
  - 受困判定在收到 `EV_IR_ENTRY` 時關閉。列車車頭必須先遮斷 E 光束，之後才進入 ToF 的視野，否則 ToF 在判定關閉前看到列車，會把通過的列車判定為受困。
  - 間距至少要讓 `EV_IR_ENTRY` 在 ToF 看到列車前處理完：保守取列車速度 × 一個 ToF 讀值週期（50 ms）加上處理時間，以巡航速度 250 mm/s 約 15 mm。
  - 模擬器配置（`docs/protocol.md` 4.2）：E 光束 x = 1950，ToF 在車頭到 x = 2105 時才看到列車，間距約 155 mm（巡航速度下約 0.62 s）。延遲量測中情境 1 的 10 回，送出 `IR,E,1` 後 611～919 ms 才出現第一筆 < 300 的讀值，當時狀態都已是 CROSSING；情境 1、2 共 20 回沒有把列車判定為受困。
  - 實體安裝（若改用真正的感測器）時須照此前提擺放；E 光束故障而未回報遮斷時，列車會被判定為受困、號誌轉紅，偏向安全（requirements.md「已知限制」）。
- CROSSING → IDLE 一律設號誌綠：走 R3.6 時號誌在通過期間為紅燈；走一般路徑時本來就是綠燈，重設無副作用。

### 2.2 obstacle_filter（R3.1、R3.3）

```c
typedef enum { OBST_NONE, OBST_DETECTED, OBST_CLEARED } obst_result_t;
typedef struct { uint8_t below_cnt, above_cnt; bool present; } obstacle_filter_t;

void          obstacle_filter_reset(obstacle_filter_t *f);
obst_result_t obstacle_filter_update(obstacle_filter_t *f, uint16_t mm);  /* 只在狀態改變時回傳 DETECTED/CLEARED */
```

- 未受困時連續 `OBSTACLE_CONFIRM_N`（3）筆 `mm < OBSTACLE_THRESHOLD_MM`（300）→ `DETECTED`；已受困時連續 3 筆 `mm >= OBSTACLE_CLEAR_MM`（320）→ `CLEARED`。不符合條件的讀值（包括 300～319）把連續計數歸零，判定維持原狀。`config.h` 以 `_Static_assert` 確保解除門檻高於受困門檻。
- **遲滯區間**：受困與解除使用不同的門檻。
  - **原因**：只用單一門檻時，車停在門檻附近，讀值會隨雜訊（σ = 5 mm）在門檻上下跳動，受困判定反覆解除與成立，號誌紅綠來回切換；列車會在綠燈時起步、越過停車線，再於紅燈時進入平交道。實機曾在單一門檻下 0.55 s 內切換 2 次。
  - **門檻的依據**：會被列車撞到的車，ToF 讀值最高為 277 mm，受困門檻取 300 沒有漏判（掃描結果見 [protocol.md](protocol.md) 4.5）。解除門檻再高 20 mm（4σ）；一旦判定受困，要把車再移遠 2 cm 以上才解除，偏向安全。
  - **驗證**：電腦端 `test_obstacle_filter` 涵蓋解除邊界、遲滯區間兩側與門檻附近的雜訊；實機以 `serial_scenario.py demo2b` 驗證（第 4 節）。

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
- **跨 task 共用**：`feed`（ObstacleTask）與 `timed_out`（SafetyTask）都在 `taskENTER_CRITICAL()` 內呼叫，`last_ms` 與 `started` 一起讀寫。

### 2.4 task_watch（R5.2）

```c
#define TASK_WATCH_MAX 8
typedef struct { volatile uint32_t last_ms[TASK_WATCH_MAX]; uint8_t n; } task_watch_t;
void task_watch_init(task_watch_t *w, uint8_t n, uint32_t now_ms);        /* 所有心跳時間設為 now_ms */
void task_watch_checkin(task_watch_t *w, uint8_t id, uint32_t now_ms);    /* 超出範圍的編號忽略 */
int  task_watch_first_stale(const task_watch_t *w, uint32_t now_ms);      /* 逾時的最小編號；都正常回傳 -1 */
```

- **超過才算逾時**：`(int32_t)(now_ms - last_ms[i]) > TASK_HEARTBEAT_TIMEOUT_MS`；與 `tof_monitor` 同樣以有號數差值處理溢位與「task 搶先回報較新的時間」。
- **開機寬限**：`init` 把所有心跳時間設為開機時間，排程器啟動前建立、尚未執行的 task 不會立即被判定逾時。
- **不需要鎖**：每個 task 只寫自己那一格（32 位元寫入為原子操作），SafetyTask 只讀。

### 2.5 safety_policy（R5.1、R5.2）

```c
typedef struct { bool fault_pending, fault_posted, feeding_stopped, reboot_requested; } safety_policy_t;
typedef struct { bool post_fault, feed_watchdog, stop_now; } safety_decision_t;
void              safety_policy_reset(safety_policy_t *p);
safety_decision_t safety_policy_step(safety_policy_t *p, bool tof_timed_out, int stale_task,
                                     bool reboot_requested);
void              safety_policy_fault_posted(safety_policy_t *p);   /* EV_FAULT 投遞成功後呼叫 */
```

| 情況 | 投遞 `EV_FAULT` | 餵 watchdog | 理由 |
| --- | --- | --- | --- |
| 一切正常 | 否 | 是 | |
| ToF 逾時（R5.1） | 是，成功前每圈重試（即使 ToF 已恢復），成功後不再投遞 | **是** | 系統仍可信，由狀態機進入 FAILSAFE，不重新開機 |
| 任一 task 心跳逾時（R5.2） | 否（除非 ToF 也逾時） | **否，永久停止**（task 恢復也不再餵） | 程式已不可信，交給 watchdog 重新開機，開機後進入 FAILSAFE（R5.3） |
| 已要求重新開機（`picotool reboot -f` 等呼叫 `watchdog_reboot()`） | 不受影響 | **否，永久停止**；不送 `stop_now` | SDK 以 100 ms 的 watchdog 倒數重新開機後立即返回；繼續每 100 ms 餵會把倒數重設，Pico 不一定會重開 |

`stop_now` 只在停止的那一圈為 true，供 SafetyTask 送出一次 `LOG,FATAL,heartbeat,<task>`。

### 2.6 mqtt_format、comm_backoff（R6）

```c
bool mqtt_format_event(char *buf, size_t len, event_type_t type, fsm_state_t state, uint64_t t_us);
bool mqtt_format_timer(char *buf, size_t len, fsm_state_t state, uint64_t t_us);
bool mqtt_format_boot(char *buf, size_t len, fsm_state_t state, uint64_t t_us, bool booted_by_watchdog);
bool mqtt_format_status(char *buf, size_t len, const mqtt_status_t *s);
void     comm_backoff_reset(comm_backoff_t *b);
uint32_t comm_backoff_next(comm_backoff_t *b);   /* 1 s、2 s、4 s…，最多 COMM_RETRY_MAX_MS（30 s） */
```

- `mqtt_format_*` 產生 `docs/protocol.md` 第二節的 JSON，名稱沿用 `fsm_event_name()`、`fsm_state_name()`，與序列埠 `EVT`、`STATE` 一致。放不下時回傳 `false` 且 `buf` 為空字串，CommTask 不會送出截斷的 JSON。`t_ms` 以 64 位元輸出，不會在 49.7 天後溢位。
- `comm_backoff` 先比較再加倍，長時間重試也不會溢位成 0；連上後 `reset`。
- 兩者都是純 C，以 `test_mqtt_format`、`test_comm_backoff` 逐字、逐值測試；CommTask 只負責呼叫。

## 3. rtos/ task 設計

| Task | 優先權 | 觸發 | 工作 | 需求 |
| --- | --- | --- | --- | --- |
| CrossingTask | 5（應用層最高） | 事件佇列（長度 16，所有事件共用），逾時 20 ms 以執行 `fsm_tick` | `EV_TOF_SAMPLE` 直接轉送給 ObstacleTask，不經狀態機、不送 `EVT`；其他事件呼叫 `crossing_fsm`，送 `EVT`，再以 `apply_actions()` 分派動作；每一圈輪詢按鈕，長按時產生 `EV_BUTTON_LONG` | R1～R5、R8 |
| ObstacleTask | 4 | ObstacleTask 佇列（長度 8）：ToF 讀值與受困偵測開／關 | 每筆讀值呼叫 `safety_tof_feed()`（不論受困偵測是否開啟）；受困偵測開啟時呼叫 `obstacle_filter`，結果送進事件佇列 | R3、R5.1 |
| SerialTask | 4 | 每 2 ms | `out_serial_poll()` 讀序列埠；每 1 s `out_resend_all()` 定期重送 | protocol.md |
| GateTask | 3 | 目標角度（task notification，覆寫） | 每 `GATE_STEP_MS` 以 `gate_next_deg()` 朝目標移動 `GATE_STEP_DEG`，每步 `out_gate()`；移動中目標改變立即反向 | R2.3 |
| AlarmTask | 3 | 警示開／關（task notification）＋ 每 `LAMP_PERIOD_MS` | 依 `alarm_pattern()` 左右交替、警鈴持續；開啟時立即輸出，不等週期 | R1.2、R1.3 |
| SafetyTask | 2 | 每 `SAFETY_PERIOD_MS`（100 ms） | 啟動時 `watchdog_enable(WATCHDOG_TIMEOUT_MS)`；每圈檢查 ToF 逾時與 5 個 task 的心跳，依 `safety_policy` 投遞 `EV_FAULT`、餵或停止餵 watchdog | R5.1、R5.2 |
| CommTask | 1 | CommTask 佇列（長度 16）＋ 每 `COMM_STATUS_PERIOD_MS`（1 s） | Wi-Fi 連線、MQTT 發布 `crossing/event` 與 `crossing/status`；失敗依 `comm_backoff` 重試，不影響其他 task | R6 |
| HeartbeatTask | 1 | 每 0.5 s | 初始化 CYW43 後通知 CommTask；板載 LED 閃爍；每 10 s `LOG,alive,<秒>,boot=<normal/watchdog>,buzzer_muted=<0/1>,event_dropped=<n>,obst_dropped=<n>,comm=<狀態>,comm_dropped=<n>` | — |
| CYW43 驅動、lwIP tcpip | 1 | SDK 建立 | Wi-Fi 晶片驅動與 TCP/IP；優先權由 `CYW43_TASK_PRIORITY`（CMake）與 `TCPIP_THREAD_PRIO`（`lwipopts.h`）從 SDK 預設的 4 降為 1 | R6.3 |

優先權為 `tskIDLE_PRIORITY + n`（`configMAX_PRIORITIES` 為 8）。每個 task 的堆疊為 1024 words（`out_log` 使用 `vsnprintf`）。

### 3.1 CrossingTask 與事件流

- **迴圈**：等待事件最多 20 ms；收到事件就處理，且**每一圈都呼叫 `fsm_tick`**，不只在等待逾時時呼叫，避免事件密集（如每 50 ms 一筆 `EV_TOF_SAMPLE`）時延後 WARNING → MONITOR 的轉移。
- **動作分派 `apply_actions()`**：`STATE` 與號誌直接呼叫輸出層（號誌最先，EMERGENCY 時最緊急）；柵欄目標角度與警示開／關以 task notification（`eSetValueWithOverwrite`）通知 GateTask、AlarmTask；受困偵測開／關以訊息送進 ObstacleTask 佇列。
- **受困偵測開關走 ObstacleTask 的佇列**：開關訊息與 ToF 讀值都由 CrossingTask 依序送進同一個佇列，ObstacleTask 看到的先後順序與狀態機轉移完全一致，不會把開關前的讀值算進新的一輪。每次收到「開」都重設 `obstacle_filter`，已開啟時也重設：按鈕解除後回到 MONITOR 時，濾波器不會停在「已判定受困」而在車仍在時顯示綠燈。
- **長按偵測**（R4.4）：每一圈（最長 20 ms）呼叫 `hw_button_is_pressed()`，交給 core 的 `button_hold`；連續按住滿 `BUTTON_LONG_PRESS_MS` 時產生 `EV_BUTTON_LONG`（`t_us` 為達到的時間），與其他事件同樣經狀態機、送 `EVT`、分派動作。按下的 `EV_BUTTON` 由中斷投遞，一定比 2 秒後的長按先處理。`hw_button_is_pressed()` 只讀取變數、不驅動元件，因此不經輸出層的 mutex。
- **時間戳**：`EVT` 的 `t_us` 為事件產生的時間（`sim_link` 解析時、按鈕中斷時）；`EV_OBSTACLE`／`EV_CLEAR` 沿用確認的那一筆 ToF 讀值的時間，供計算反應時間。
- **事件投遞**（`event_queue.c`）：`event_post()`、`event_post_from_isr()` 一律不等待，佇列滿時丟棄並計數，由 HeartbeatTask 的 LOG 回報。按鈕回呼在中斷中執行，只呼叫 `event_post_from_isr()`；`configMAX_SYSCALL_INTERRUPT_PRIORITY` 為 16，SDK 預設中斷優先權 0x80 低於此值，可合法使用 FromISR API。按鈕在 CrossingTask 啟動後才以 `hw_button_init()` 註冊，避免排程器啟動前的中斷要求切換 task。
- **已知限制：事件佇列滿時，以變化觸發的事件遺失後不會再產生**。
  - `event_post()` 送不進事件佇列時只計數；ObstacleTask 不檢查投遞結果，`obstacle_filter` 已改變判定，之後不會重送 `EV_OBSTACLE`／`EV_CLEAR`；`sim_link` 的 IR 事件只在光束變化時送一次；受困偵測開關訊息送不進 ObstacleTask 佇列時等 20 ms 後放棄（計入 `obst_dropped`）。
  - 可能的結果：`EV_OBSTACLE` 遺失時停在 MONITOR、號誌綠燈；`EV_IR_APPROACH` 遺失時停在 IDLE，列車通過時柵欄升起；`EV_IR_EXIT` 遺失時停在 CROSSING、柵欄一直放下。
  - 發生條件：SerialTask 持有序列埠 mutex 解析輸入時，CrossingTask 處理非 ToF 事件需要同一把 mutex 而等待，同一次讀到的後續行累積在佇列中；要一次累積超過 16 行（USB 積壓約 0.8 s 以上）才會滿。
  - 現況：所有實機紀錄的 `event_dropped`、`obst_dropped` 都是 0，未曾發生；沒有另做壓力測試。HeartbeatTask 持續回報這兩個計數，Demo 與量測後可由紀錄確認。

### 3.2 輸出層 `out.c`（R7.1）

韌體中唯一驅動實體元件與寫入 USB 序列埠的地方，介面見 `out.h`。

- **狀態類**：`out_gate(deg)`、`out_lamp(left, right)`、`out_signal(s)` 在**同一個臨界區內**依序呼叫 `hw_*_set` 與 `sim_link_send_*`，使實體與模擬器一致；`out_state(s)` 只送 `STATE`（沒有實體元件）。
- **警鈴**：`out_buzzer(on)` **只驅動實體**。協定沒有警鈴訊息，模擬器以 `LAMP` 是否交替閃爍推知警鈴（R1.2：警示燈與警鈴總是同時開關）。
- **事件與除錯**：`out_evt(type, t_us)` 送 `EVT,<name>,<t_us>`（R8.1），名稱由 core 的 `fsm_event_name()` 提供，`EV_TOF_SAMPLE` 不送；`out_log(fmt, …)` 自動加上 `LOG,` 前綴，內文的換行改為空白、超過 120 字元截斷，確保一筆 LOG 只佔一行。
- **定期重送**：輸出層記住 `STATE`、`GATE`、`LAMP`、`SIG` 的目前值，SerialTask 每 1 秒呼叫 `out_resend_all()`，在同一個臨界區內重送（`STATE` 尚未送過則略過），不再呼叫 `hw_io`。
- **mutex 範圍**：一把非遞迴 mutex 保護全部序列埠讀寫，包括 `out_serial_poll()`（持鎖呼叫 `sim_link_poll()`，其中回覆的 `PONG` 也受保護）。因此 `sim_link` 的事件出口在持鎖時被呼叫，**出口內不可呼叫 `out_*`**，只能把事件送進佇列。
- **只能在 task 中呼叫，不可在 ISR 中呼叫**（N2）。排程器啟動前（開機時的初始輸出）只有一個執行緒，不上鎖。

### 3.3 SafetyTask 與 watchdog（`safety.c`，R5.1～R5.3）

- **心跳**：CrossingTask、ObstacleTask、SerialTask、GateTask、AlarmTask 每一圈呼叫 `safety_checkin()`；沒有工作時最多等 `SAFETY_CHECKIN_MS`（100 ms）就醒來回報。HeartbeatTask（開機時初始化 CYW43 可能較久）與 CommTask（R6.3：Wi-Fi 失效不可影響平交道）不監控。
- **優先權 2**：低於所有受監控的 task。task 卡住（阻塞不回報）時由心跳偵測；較高優先權的 task 佔住 CPU 時 SafetyTask 跑不到、不會餵 watchdog，同樣會重新開機。
- **watchdog 在 SafetyTask 開始執行時才啟用**，排程器啟動前的初始化不受限；啟用後 `panic()`（堆疊溢位、記憶體不足等）也會因無人餵而重新開機並進入 FAILSAFE。
- **偵測「已要求重新開機」**：`watchdog_enable()` 後記下 `watchdog_hw->scratch[4]`（SDK 寫入的固定值）；`watchdog_reboot()` 會改寫它，SafetyTask 每圈比較，不同即視為已要求重新開機。
- 每圈先餵 watchdog 再送 LOG（`out_log` 可能等待序列埠 mutex）。ToF 逾時投遞成功時送 `LOG,fault,tof_timeout`；心跳逾時時送 `LOG,FATAL,heartbeat,<task>` 後不再餵。
- **時間預算**：ToF 停止到 `EVT,FAULT` 約 500～600 ms（逾時 500 ms ＋ 檢查週期 100 ms）；task 卡住到重新開機約 3 s（心跳逾時 1 s ＋ 檢查週期 ＋ watchdog 2 s）。
- **已知風險**：若電腦開著序列埠卻不讀取，USB stdio 寫入會等待逾時，持有序列埠 mutex 的 task 可能超過 1 s 沒有回報而觸發重新開機。模擬器持續讀取，正常使用時不會發生。

### 3.4 CommTask（`comm.c`，R6.1～R6.3）

- **R6.3 的隔離**：CommTask、Wi-Fi 驅動 task、lwIP tcpip task 優先權都是 1，低於所有平交道 task 與 SafetyTask。網路忙碌或等待逾時只會延後 CommTask 自己與 HeartbeatTask。SDK 預設 Wi-Fi 驅動 task 為 `tskIDLE_PRIORITY + 4`，會高於 GateTask、AlarmTask 與 SafetyTask，因此必須調低。
- **事件來源**：CrossingTask 在 `handle_event()` 之後呼叫 `comm_post_event(type, 處理後的狀態, t_us)`；`fsm_tick()` 造成狀態改變時呼叫 `comm_post_timer()`。兩者只把 16 位元組的訊息放進 CommTask 佇列，**等待時間 0**，佇列滿時丟棄並計數，絕不阻塞 CrossingTask。
- **狀態快照**：`crossing/status` 的 `state`、`gate`、`signal` 由 `out_snapshot()` 在序列埠 mutex 內複製輸出層記住的目前值；`alarm` 為 CrossingTask 最後一次要求的警示開關（`tasks_alarm_on()`），不用燈號推算（左右交替閃爍時兩燈可能同時暗）。
- **連線流程**：等 HeartbeatTask 完成 `cyw43_arch_init()` → `cyw43_arch_enable_sta_mode()` → 每圈先確認 Wi-Fi（`cyw43_tcpip_link_status`），斷線則 `cyw43_arch_wifi_connect_timeout_ms(10 s)`；再確認 MQTT，斷線則 `mqtt_client_connect()` 並最多等 5 s 的連線回呼。任何一步失敗就依 `comm_backoff` 等 1、2、4…30 s 再試，連上後歸零。開機後第一次連上 broker 發布 `BOOT`。
- **未連線時的訊息直接丟棄**（計入 `dropped`），不累積、不補送：序列埠的 `EVT`／`STATE` 才是完整紀錄，MQTT 只是遠端監看。
- **lwIP 呼叫一律在 `cyw43_arch_lwip_begin()`／`end()` 之間**；QoS 0、不保留、keepalive 10 s、client id `crossing-pico`。連線狀態改變時送 `LOG,comm,<starting|wifi_down|mqtt_down|up>`，失敗送 `LOG,comm,wifi_fail,rc=<n>`／`LOG,comm,mqtt_fail,err=<n>`，取得 IP 時送 `LOG,comm,wifi_ip,<ip>`。
- **帳密不進版本控制**：Wi-Fi SSID、密碼與 broker IP 放在 `firmware/comm_secrets.h`（列在 `.gitignore`，範本 `comm_secrets.example.h`）。CMake 找不到此檔時不定義 `CROSSING_COMM_ENABLED`，編出不含網路功能的版本（`LOG,alive` 顯示 `comm=disabled`）。
- **記憶體**：FreeRTOS heap 為 128 KB（lwIP、CYW43、CommTask）；`lwipopts.h` 只開 TCP、UDP、DHCP、DNS 與 raw API。

### 3.5 開機順序（`main.c`）

`watchdog_enable_caused_reboot()` → `stdio_init_all()` → `out_init()`（建立 mutex、`hw_init()`）→ `tasks_start(booted_by_watchdog)`（`fsm_init`、送出初始輸出、建立佇列與 tasks、`sim_link_init(event_post)`）→ `safety_start()` → `comm_start(booted_by_watchdog)` → HeartbeatTask → `vTaskStartScheduler()`。

- 開機時 USB 序列埠尚未被電腦辨識，初始輸出會遺失，由每秒的定期重送補上；開機原因由 HeartbeatTask 每 10 秒的 LOG 回報。
- **R5.3 的判斷**：`watchdog_enable_caused_reboot()` 只在「啟用 watchdog 後逾時」造成的重新開機為 true。上電、`picotool load -x -f` 與 `picotool reboot -f`（經 USB reset 介面呼叫 `watchdog_reboot()`，會清除判斷用的 scratch 暫存器）都是一般開機，回到 IDLE。
- **watchdog 重新開機時的柵欄**：`hw_init()` 會先輸出升起的角度；`tasks_start()` 緊接著（排程器啟動前、相隔數微秒）直接輸出 `fsm_init()` 決定的初始角度，GateTask 也從這個角度開始，因此 FAILSAFE 開機時柵欄不會先升起再放下。代價：若重新開機前柵欄是升起的，會直接跳到放下，不平順移動（R2.3 的例外，安全優先）。
- **建立失敗**：Pico SDK 預設以 Release 編譯，`assert` 被關閉，`configASSERT` 不會檢查；佇列與 task 建立失敗一律明確 `panic("LOG,FATAL,…")`（記憶體不足另由 `vApplicationMallocFailedHook` panic）。

## 4. 建置與測試設計

### 4.1 韌體建置

- `firmware/CMakeLists.txt` 使用 `pico_sdk_import.cmake`（取自 Pico SDK 2.2.0 `external/`）與 `FreeRTOS_Kernel_import.cmake`（取自 raspberrypi/FreeRTOS-Kernel 的 `portable/ThirdParty/GCC/RP2350_ARM_NTZ/`）；兩者分別讀取 `PICO_SDK_PATH`、`FREERTOS_KERNEL_PATH`。`PICO_BOARD=pico2_w`；啟用 USB stdio、關閉 UART stdio。
- FreeRTOS 以**單核**（`configNUMBER_OF_CORES 1`）執行，heap_4、tick 1 ms；啟用堆疊溢位與記憶體不足 hook（印出 `LOG,FATAL,…` 後 `panic()`）。
- `src/core/` 編成靜態函式庫 `crossing_core`，與電腦端測試使用同一批檔案；`src/hal/` 與 `src/rtos/` 編進執行檔 `crossing`。
- 板載 LED 與 Wi-Fi 經 CYW43 控制，連結 `pico_cyw43_arch_lwip_sys_freertos` 與 `pico_lwip_mqtt`；`cyw43_arch_init()` 須在排程器啟動後於 task 內呼叫。

| CMake 選項 | 預設 | 用途 |
| --- | --- | --- |
| `CROSSING_MUTE_BUZZER` | `OFF` | 開發時關閉警鈴；`LOG,alive` 顯示 `buzzer_muted=1`。Demo 與量測一律用預設的正式版本 |
| `CROSSING_TEST_STUCK_TASK` | `OFF` | 一般開機 15 秒後讓 CrossingTask 永遠阻塞，驗證心跳逾時 → 重新開機 → FAILSAFE；watchdog 重新開機後不再停住。只用於獨立的建置目錄 `build-stuck/` |
| `CROSSING_COMM_SECRETS` | `firmware/comm_secrets.h` | 指定 Wi-Fi／broker 設定檔；可指向範本以檢查啟用網路的版本能否編譯 |

**接線測試韌體 `crossing_hwtest`**：與 `crossing` 一併產生。只連結 `hw_io.c`，不含 FreeRTOS、狀態機與 `sim_link`，把變因限縮在接線與 `hw_io.c`；自動循環驅動每個元件並以 `LOG,HWTEST,…` 說明應看到的結果，按鈕事件記錄累計次數與間隔。

### 4.2 電腦端單元測試

- `firmware/test/CMakeLists.txt` 使用 Unity（以 CMake FetchContent 取得），以 `ctest` 執行。core 的測試在 include 路徑中刻意不含 Pico SDK 與 FreeRTOS，誤用這些標頭會直接編譯失敗。
- `test_sim_link`、`test_out` 另外加入 `test/stubs/` 的替身（Pico SDK 的 `printf`／`getchar`、FreeRTOS 的 mutex 與排程器狀態、`hw_io`）。`test_out` 使用真實的 `sim_link.c`，檢查實際送出的序列埠字串，並檢查每一行輸出與每次 `hw_io` 呼叫都在持有 mutex 時發生。
- 第 2.1 節轉移表的每一列至少一個測試；`obstacle_filter`、`tof_monitor`、`task_watch` 的門檻與邊界各至少一個測試。tasks 只負責計時與呼叫。

### 4.3 實機情境測試（`tools/serial_scenario.py`）

經 USB 序列埠暫代模擬器送出協定訊息，記錄每一行回傳與時間，並檢查轉移表、柵欄平順移動（每步 ≤ 3°）、警示燈交替、WARNING → MONITOR 約 3 秒，以及所有回傳都符合協定格式（沒有交錯）。只用 Python 標準函式庫。

| 情境 | 內容 | 需要人操作 |
| --- | --- | --- |
| `ping`、`demo1`、`demo2` | 連線、正常通過、車輛受困 | 否 |
| `demo2b` | 受困判定的遲滯區間：讀值固定在邊界與在門檻附近跳動時的判定 | 否 |
| `demo3`、`demo3b`、`demo3c` | 按鈕觸發與長按解除（無列車、列車接近中、受困中） | 是 |
| `demo4` | 停止送 `TOF` → FAILSAFE，之後的事件全部忽略 | 否 |
| `stuck` | 搭配 `build-stuck/`：task 卡住 → 重新開機 → FAILSAFE，柵欄維持放下 | 否 |

- 和模擬器一樣每 50 ms 持續送出 `TOF`。腳本結束後 Pico 會因 ToF 逾時進入 FAILSAFE，下次執行以 `--reboot` 先重新開機。
- `demo2b` 的雜訊以固定種子產生；`tools/` 的單元測試以和韌體相同邏輯的參考模型確認序列能區分有／沒有遲滯的韌體，並比對腳本與 `config.h` 的門檻。
- `--net-off`、`--net-boot-off` 測試執行中斷網與開機時沒有網路（R6.3），檢查全程沒有 `LOG,FATAL`、沒有 watchdog 重新開機，且 `event_dropped=0`。
- **已知問題：`picotool reboot -f` 偶爾不結束**：在 macOS 上約有 2/10 的機率，Pico 已重新開機（序列埠約 0.15 s 消失、0.9 s 回來），picotool 卻不結束。沒有 watchdog 的韌體對照 10 次結果相同，判定為 picotool／macOS 的 USB 層問題。`--reboot` 因此以「序列埠消失再回來」判斷成功，成功後中止 picotool。

### 4.4 全系統紀錄檢查（`tools/demo_check.py`）

模擬器開著序列埠時無法再用 `serial_scenario.py`，改讀模擬器即時寫入的 `simulator/logs/run_*.csv`（`t_host_us,kind,line`，回合以 `SCN,<name>,start/end/abort` 包住）。

| 檢查對象 | 條件 |
| --- | --- |
| 所有回合 | 正常結束、柵欄每步 ≤ 3°、警示燈交替、沒有 `LOG` 以外的 `DROP`；列車接近到完全離開之間柵欄不升起（R2.2）；`TOF` 最大間隔 < 0.5 s（ToF 故障回合除外） |
| 正常通過 | 狀態順序、WARNING → MONITOR 2.9～3.2 s、柵欄放下後列車才進入 |
| 車輛受困 | `IR,A,1` → `SIG,R` ≤ 4.37 s；每一段紅燈期間列車都沒有進入；`EVT,OBSTACLE` 最多 1 次。手動放車超過 4.37 s 時只註明，不判失敗 |
| 緊急按鈕 | `EVT,BUTTON` 後 100 ms 內 `SIG,R` |
| ToF 故障 | 最後一筆 `TOF` → `EVT,FAULT` 0.50～0.70 s，之後一直 FAILSAFE |
| `--mqtt` | 每個 `EVT` 都有相同 `type` 與 `t_ms` 的 `crossing/event` |

`--follow` 即時跟著最新的紀錄唸出操作提示（情境 3 的按鈕時機）。

### 4.5 模擬器的序列埠連線

模擬器在獨立的子行程執行序列埠連線（`simulator/link_proc.py` 的 `ProcessLink`）。

- **原因**：同一行程中，傳送 `TOF` 的執行緒與 pygame 主迴圈共用 GIL。視窗被啟用時 `pygame.event.get` 會佔住 0.27～0.38 s，`TOF` 間隔可能超過 500 ms，使 Pico 判定 ToF 逾時而進入 FAILSAFE。
- **做法**：`main.py` 先完成 pygame 初始化、建立視窗與載入字型，再開始連線。主迴圈每幀把 ToF（含雜訊與故障注入）寫入共享值，子行程每 50 ms 送出最新值；主迴圈卡住時重送上一個值。紀錄的 TX 時間戳在主行程呼叫當下取得，RX 時間戳在子行程取得。子行程監看主行程，主行程被強制結束時自行結束並釋放序列埠。原本的執行緒版保留為 `--threaded-link`，只供比較。

| 情況 | `TOF` 最大間隔 |
| --- | --- |
| 執行緒版，實機情境 2 | 0.904 s（Pico 進入 FAILSAFE） |
| 執行緒版，假 Pico，視窗啟用 | 0.407 s |
| 子行程版，假 Pico，視窗啟用並在主迴圈強制佔住 GIL 1 s | 0.107 s |
| 子行程版，實機情境 2 十回 | 每回 0.056～0.173 s，10/10 通過 |

子行程版只在 macOS 上驗證過，尚未在 Windows 實測。

## 5. 共用介面

韌體與模擬器、韌體各層之間只透過下列檔案連接；**內容以這些檔案為準**，本節只摘要設計考量。

### 5.1 序列埠與 MQTT 協定（`docs/protocol.md`）

除錯輸出以 `LOG,` 開頭、`PONG` 由 `sim_link` 直接回覆、`EVT` 使用事件名稱。第四節記錄模擬器的行為、場景幾何、時序與 ToF 讀值，是韌體參數的依據。

### 5.2 `events.h`

- `event_t.value` 存 `EV_TOF_SAMPLE` 的距離（mm），其他事件為 0；`event_t.t_us` 為 64 位元（`time_us_64()`），不會溢位。
- 只使用標準 C 型別，不 include FreeRTOS 或 Pico SDK，`core/` 可在電腦上編譯與測試（N1）。
- `EV_BUTTON_LONG` 由 CrossingTask 輪詢產生，`sim_link` 不會產生。
- 事件投遞函式 `event_post()`、`event_post_from_isr()` 不放在共用介面：`sim_link` 以回呼（`sim_event_sink_t`）交出事件，按鈕以 `hw_button_init()` 的回呼通知，投遞函式屬 RTOS 層內部介面，宣告在 `src/rtos/event_queue.h`。

### 5.3 `hw_io.h`

- `hw_init()` 開機時呼叫一次，輸出進入安全初始狀態。
- `hw_signal_t`（`HW_SIG_OFF`、`HW_SIG_RED`、`HW_SIG_GREEN`）同時供狀態機（`fsm_actions_t`）與 `sim_link_send_signal()` 使用。
- 腳位 `HW_PIN_*`、柵欄角度 `HW_GATE_UP_DEG`／`HW_GATE_DOWN_DEG`、按鈕去彈跳時間定義在此檔，接線見 [hardware.md](hardware.md)。
- `hw_button_init` 的回呼在中斷中執行，只能呼叫 `event_post_from_isr()`（N2）。
- `hw_button_is_pressed()` 回傳去彈跳後是否按著（`hw_button_init()` 前為 false），供長按偵測輪詢；只讀取變數，可在 task 中呼叫。

### 5.4 `sim_link.h`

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
- **IR 事件的觸發時機**：`A`、`E` 在光束由通變遮斷時產生 `EV_IR_APPROACH`／`EV_IR_ENTRY`；`X` 在由遮斷變通時才產生 `EV_IR_EXIT`，代表車尾通過、列車完全離開。若在 X 遮斷（車頭到達出口）時就觸發，柵欄會在車尾仍在平交道上時升起，約早 1.8 s。
- 沒有先遮斷就收到 `IR,X,0`（開機、重新連線）不產生事件；重新連線時重送的 `IR,X,1` 不改變光束狀態，也不會重複觸發。X 光束持續遮斷（感測器故障）時柵欄不會升起，屬偏安全的失效方向。

## 6. 目錄結構

```text
firmware/
├─ CMakeLists.txt
├─ pico_sdk_import.cmake、FreeRTOS_Kernel_import.cmake   建置匯入檔
├─ comm_secrets.example.h     Wi-Fi／broker 設定範本
├─ include/                   共用標頭：events.h、hw_io.h、sim_link.h
├─ src/
│  ├─ core/                   純 C 邏輯與參數（config.h）
│  ├─ hal/                    實體元件驅動 hw_io.c、模擬器序列埠通訊 sim_link.c
│  ├─ rtos/                   main、tasks、輸出層、safety、comm、FreeRTOS 與 lwIP 設定
│  └─ hwtest/                 接線測試韌體 crossing_hwtest
└─ test/                      電腦端單元測試與替身（stubs/）
```

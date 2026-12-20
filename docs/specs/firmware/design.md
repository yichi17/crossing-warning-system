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

Q1 已於 12/17 決定並補進此表（T6a，R4.4、R4.5）；Q2、Q5 已於 12/10 決定，見 R3.6、R2.4。

- **判斷順序**：`fsm_handle_event` 先檢查 FAILSAFE（忽略一切），再處理 `EV_FAULT`、`EV_BUTTON` 這兩個跨狀態的規則，最後才依目前狀態查上表其餘各列。
- **按鈕觸發的輸出一律相同**（R4.1）：從 WARNING 按下時，若只設號誌紅，`fsm_tick` 已不在 WARNING 而不會放下柵欄，列車接近時柵欄停在升起位置；因此不論來源都放下柵欄並開啟警示。受困偵測不變：EMERGENCY 忽略 `EV_OBSTACLE`，按鈕觸發時也不接受 `EV_CLEAR`，開或關都不影響結果。
- **`EV_FAULT` 與 `fsm_init(after_watchdog_reset = true)` 共用 `enter_failsafe()`**，四項輸出全部重新下令，不依賴進入前的輸出狀態。
- **按鈕觸發的緊急狀態以長按解除**（T6a）：
  - **就緒旗標 `release_armed`**：觸發（或 R4.3 標記）緊急的那次按壓不論按多久都不解除，否則一按下去、按久一點就自己解除。只有在已是按鈕觸發時再按一次，旗標才設為 true；每次進入 EMERGENCY 都清除。`EV_BUTTON_LONG` 同時要求 `emergency_by_button`，作為第二道保護。
  - **列車位置 `train_pos`**：解除後若一律回到 IDLE，列車接近中解除會讓柵欄在列車到來前升起（之後的 `EV_IR_ENTRY` 在 IDLE 被忽略）；若一律回到 MONITOR，沒有列車時柵欄會一直放下。因此進入 EMERGENCY 時依來源狀態記錄列車位置，期間依 `EV_IR_APPROACH`／`EV_IR_EXIT` 更新。
  - 解除時號誌一律轉綠：解除代表人已確認危險排除；四項輸出全部重新下令。
  - 回到 MONITOR 時重新開啟受困偵測，ObstacleTask 每次收到「開」都重設 `obstacle_filter`（第 3 節）；若車仍在，`OBSTACLE_CONFIRM_N` 筆後再次進入 EMERGENCY。

- 進入 CROSSING 的三條路徑（R2.4、R3.5、R3.6）不論從哪裡進來，結果都是「柵欄放下、警示開、受困偵測關」；只對可能尚未成立的輸出下令，重複下令同一值無副作用。
- **安裝前提：E 光束必須在 ToF 視野之前**（R3.5，12/21 補上）：
  - 受困判定在收到 `EV_IR_ENTRY` 時關閉。列車車頭必須先遮斷 E 光束，之後才進入 ToF 的視野，否則 ToF 在判定關閉前看到列車，會把通過的列車判定為受困。
  - 間距至少要讓 `EV_IR_ENTRY` 在 ToF 看到列車前處理完：保守取列車速度 × 一個 ToF 讀值週期（50 ms）加上處理時間，以巡航速度 250 mm/s 約 15 mm。
  - 模擬器配置（`docs/protocol.md` 4.2）：E 光束 x = 1950，ToF 在車頭到 x = 2105 時才看到列車，間距約 155 mm（巡航速度下約 0.62 s）。12/20 T14 情境 1 的 10 回，送出 `IR,E,1` 後 611～919 ms 才出現第一筆 < 300 的讀值，當時狀態都已是 CROSSING；情境 1、2 共 20 回沒有把列車判定為受困。
  - 實體安裝（若改用真正的感測器）時須照此前提擺放；E 光束故障而未回報遮斷時，列車會被判定為受困、號誌轉紅，偏向安全（requirements.md Q4）。
- CROSSING → IDLE 一律設號誌綠：走 R3.6 時號誌在通過期間為紅燈；走一般路徑時本來就是綠燈，重設無副作用。

### 2.2 obstacle_filter（R3.1、R3.3）

```c
typedef enum { OBST_NONE, OBST_DETECTED, OBST_CLEARED } obst_result_t;
typedef struct { uint8_t below_cnt, above_cnt; bool present; } obstacle_filter_t;

void          obstacle_filter_reset(obstacle_filter_t *f);
obst_result_t obstacle_filter_update(obstacle_filter_t *f, uint16_t mm);  /* 只在狀態改變時回傳 DETECTED/CLEARED */
```

- 未受困時連續 `OBSTACLE_CONFIRM_N`（3）筆 `mm < OBSTACLE_THRESHOLD_MM`（300）→ `DETECTED`；已受困時連續 3 筆 `mm >= OBSTACLE_CLEAR_MM`（320）→ `CLEARED`。不符合條件的讀值（包括 300～319）把連續計數歸零，判定維持原狀。`config.h` 以 `_Static_assert` 確保解除門檻高於受困門檻。
- **遲滯區間（12/20 修改）**：
  - **原因**：原本受困與解除共用一個門檻（佔位值 500）。12/20 實機串聯手動受困時，玩具車拖回路邊停在讀值約 500 處，讀值隨雜訊（σ = 5 mm）在 484～509 跳動，受困判定在 0.55 s 內解除、受困各 2 次（整回合 `EVT,OBSTACLE` 3 次），號誌紅綠來回閃；列車在綠燈時起步、越過停車線，最後在紅燈時進入平交道。
  - **依據**：受困門檻改為 300、解除門檻 320，掃描結果見 `docs/protocol.md` 4.5（會被列車撞到的玩具車讀值最高 277，300 沒有漏判；500 讓離軌道近 30 cm 的車也算受困）。只改門檻不夠：車停在讀值約 300 處仍會反覆切換，因此加入遲滯區間；一旦判定受困，要把車再移遠 2 cm 以上才解除，偏向安全。
  - **影響範圍**：只改 `config.h` 與 `obstacle_filter.c`（`.h` 說明）。狀態機、`events.h`、序列埠協定、MQTT 都不變；車在平交道中央（約 110）或完全移開（8190）時行為與原本相同，自動情境 2 的轉紅時間不受影響（實機 3 回 4.215～4.296 s）。模擬器 `--fake` 模式的假 Pico 有自己的門檻（`FAKE_TOF_THRESHOLD = 250`），只用於沒有 Pico 時的開發，不修改。`tools/serial_scenario.py` 原本只送 100／900，不受影響。
  - **驗證**：電腦端 `test_obstacle_filter` 12 → 18 項（解除邊界 319／320、遲滯區間兩側、門檻附近雜訊 400 筆不反覆切換），故意改壞 7 種全部抓到；實機以 `serial_scenario.py demo2b` 驗證（第 4 節），正確的韌體 39/39，暫時改成沒有遲滯的韌體在 P4 解除 5 次而失敗。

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
- **跨 task 共用**（T12）：`feed`（ObstacleTask）與 `timed_out`（SafetyTask）都在 `taskENTER_CRITICAL()` 內呼叫，`last_ms` 與 `started` 一起讀寫。

### 2.4 task_watch（R5.2，T12）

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

### 2.5 safety_policy（R5.1、R5.2，T12）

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
| 已要求重新開機（`picotool reboot -f` 等呼叫 `watchdog_reboot()`） | 不受影響 | **否，永久停止**；不送 `stop_now` | SDK 以 100 ms 的 watchdog 倒數重新開機後立即返回；繼續每 100 ms 餵會把倒數重設，Pico 不一定會重開（12/17 實機發現） |

`stop_now` 只在停止的那一圈為 true，供 SafetyTask 送出一次 `LOG,FATAL,heartbeat,<task>`。

### 2.6 mqtt_format、comm_backoff（R6，T13）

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
| CrossingTask | 最高（應用層，5） | 事件佇列（長度 16，所有事件共用），逾時 20 ms 以執行 `fsm_tick` | `EV_TOF_SAMPLE` 直接轉送給 ObstacleTask，不經狀態機、不送 `EVT`；其他事件呼叫 `crossing_fsm`，送 `EVT`，再以 `apply_actions()` 分派動作；每一圈輪詢按鈕，長按時產生 `EV_BUTTON_LONG` | R1～R5、R8 |
| ObstacleTask | 高（4） | ObstacleTask 佇列（長度 8）：ToF 讀值與受困偵測開／關 | 每筆讀值呼叫 `safety_tof_feed()`（不論受困偵測是否開啟）；受困偵測開啟時呼叫 `obstacle_filter`，結果送進事件佇列 | R3、R5.1 |
| SerialTask | 高（4） | 每 2 ms | `out_serial_poll()` 讀序列埠；每 1 s `out_resend_all()` 定期重送 | protocol.md |
| GateTask | 中（3） | 目標角度（task notification，覆寫） | 每 `GATE_STEP_MS` 以 `gate_next_deg()` 朝目標移動 `GATE_STEP_DEG`，每步 `out_gate()`；移動中目標改變立即反向 | R2.3 |
| AlarmTask | 中（3） | 警示開／關（task notification）＋ 每 `LAMP_PERIOD_MS` | 依 `alarm_pattern()` 左右交替、警鈴持續；開啟時立即輸出，不等週期 | R1.2、R1.3 |
| SafetyTask | 2 | 每 `SAFETY_PERIOD_MS`（100 ms） | 啟動時 `watchdog_enable(WATCHDOG_TIMEOUT_MS)`；每圈檢查 ToF 逾時與 5 個 task 的心跳，依 `safety_policy` 投遞 `EV_FAULT`、餵或停止餵 watchdog | R5.1、R5.2 |
| CommTask | 1 | CommTask 佇列（長度 16）＋ 每 `COMM_STATUS_PERIOD_MS`（1 s） | Wi-Fi 連線、MQTT 發布 `crossing/event` 與 `crossing/status`；失敗依 `comm_backoff` 重試，不影響其他 task | R6 |
| HeartbeatTask | 1 | 每 0.5 s | 初始化 CYW43 後通知 CommTask；板載 LED 閃爍；每 10 s `LOG,alive,<秒>,boot=<normal/watchdog>,buzzer_muted=<0/1>,event_dropped=<n>,obst_dropped=<n>,comm=<狀態>,comm_dropped=<n>` | — |
| CYW43 驅動、lwIP tcpip | 1 | SDK 建立 | Wi-Fi 晶片驅動與 TCP/IP；優先權由 `CYW43_TASK_PRIORITY`（CMake）與 `TCPIP_THREAD_PRIO`（`lwipopts.h`）從 SDK 預設的 4 降為 1 | R6.3 |

優先權欄的數字為實作值（`tskIDLE_PRIORITY + n`，`configMAX_PRIORITIES` 為 8）；SafetyTask 於 T12 加入，CommTask 於 T13 加入。每個 task 的堆疊為 1024 words（`out_log` 使用 `vsnprintf`）。

- **SafetyTask 與 watchdog**（T12，`src/rtos/safety.c`，R5.1～R5.3）：
  - **心跳**：CrossingTask、ObstacleTask、SerialTask、GateTask、AlarmTask 每一圈呼叫 `safety_checkin()`。原本會無限期等待的 GateTask（柵欄靜止）、AlarmTask（警示關閉）、ObstacleTask（沒有讀值）改為最多等 `SAFETY_CHECKIN_MS`（100 ms）就醒來回報。HeartbeatTask（開機時初始化 CYW43 可能較久）與 T13 的 CommTask（R6.3：Wi-Fi 失效不可影響平交道）不監控。
  - **優先權 2**：低於所有受監控的 task。task 卡住（阻塞不回報）時由心跳偵測；較高優先權的 task 佔住 CPU 時 SafetyTask 跑不到、不會餵 watchdog，同樣會重新開機。
  - **watchdog 在 SafetyTask 開始執行時才啟用**，排程器啟動前的初始化不受限；啟用後 `panic()`（堆疊溢位、記憶體不足等）也會因無人餵而重新開機並進入 FAILSAFE。
  - **偵測「已要求重新開機」**：`watchdog_enable()` 後記下 `watchdog_hw->scratch[4]`（SDK 寫入的固定值）；`watchdog_reboot()` 會改寫它，SafetyTask 每圈比較，不同即視為已要求重新開機。
  - 每圈先餵 watchdog 再送 LOG（`out_log` 可能等待序列埠 mutex）。ToF 逾時投遞成功時送 `LOG,fault,tof_timeout`；心跳逾時時送 `LOG,FATAL,heartbeat,<task>` 後不再餵。
  - **時間預算**：ToF 停止到 `EVT,FAULT` 約 500～600 ms（逾時 500 ms ＋ 檢查週期 100 ms）；task 卡住到重新開機約 3 s（心跳逾時 1 s ＋ 檢查週期 ＋ watchdog 2 s）。
  - **已知風險**：若電腦開著序列埠卻不讀取，USB stdio 寫入會等待逾時，持有序列埠 mutex 的 task 可能超過 1 s 沒有回報而觸發重新開機。Demo 時模擬器持續讀取，不會發生。
- **測試用卡住選項**：CMake 選項 `CROSSING_TEST_STUCK_TASK`（預設 `OFF`，設定時 CMake 印出警告）。開啟時一般開機 15 秒後 CrossingTask 送出 `LOG,test,stuck,crossing` 並永遠阻塞，驗證心跳逾時 → 重新開機 → FAILSAFE；watchdog 重新開機後不再停住，避免一直重開。只用於獨立的建置目錄 `build-stuck/`。

- **CommTask**（T13，`src/rtos/comm.c`，R6.1～R6.3）：
  - **R6.3 的隔離**：CommTask、Wi-Fi 驅動 task、lwIP tcpip task 優先權都是 1，低於所有平交道 task 與 SafetyTask（2）。網路忙碌或等待逾時只會延後 CommTask 自己與 HeartbeatTask；CommTask 不受 SafetyTask 監控。SDK 預設 Wi-Fi 驅動 task 為 `tskIDLE_PRIORITY + 4`，會高於 GateTask、AlarmTask 與 SafetyTask，因此必須調低。
  - **事件來源**：CrossingTask 在 `handle_event()` 之後呼叫 `comm_post_event(type, 處理後的狀態, t_us)`；`fsm_tick()` 造成狀態改變時呼叫 `comm_post_timer()`。兩者只把 16 位元組的訊息放進 CommTask 佇列，**等待時間 0**，佇列滿時丟棄並計數，絕不阻塞 CrossingTask。
  - **狀態快照**：`crossing/status` 的 `state`、`gate`、`signal` 由 `out_snapshot()` 在序列埠 mutex 內複製輸出層記住的目前值（與定期重送的值相同）；`alarm` 為 CrossingTask 最後一次要求的警示開關（`tasks_alarm_on()`），不用燈號推算（左右交替閃爍時兩燈可能同時暗）。
  - **連線流程**：等 HeartbeatTask 完成 `cyw43_arch_init()` → `cyw43_arch_enable_sta_mode()` → 每圈先確認 Wi-Fi（`cyw43_tcpip_link_status`），斷線則 `cyw43_arch_wifi_connect_timeout_ms(10 s)`；再確認 MQTT，斷線則 `mqtt_client_connect()` 並最多等 5 s 的連線回呼。任何一步失敗就依 `comm_backoff` 等 1、2、4…30 s 再試，連上後歸零。開機後第一次連上 broker 發布 `BOOT`。
  - **未連線時的訊息直接丟棄**（計入 `dropped`），不累積、不補送：序列埠的 `EVT`／`STATE` 才是完整紀錄，MQTT 只是遠端監看（計畫書風險表：MQTT 失效時事件紀錄改由序列埠的 `EVT`）。
  - **lwIP 呼叫一律在 `cyw43_arch_lwip_begin()`／`end()` 之間**；QoS 0、不保留、keepalive 10 s、client id `crossing-pico`。連線狀態改變時送 `LOG,comm,<starting|wifi_down|mqtt_down|up>`，失敗送 `LOG,comm,wifi_fail,rc=<n>`／`LOG,comm,mqtt_fail,err=<n>`，取得 IP 時送 `LOG,comm,wifi_ip,<ip>`。
  - **帳密不進 repo**：Wi-Fi SSID、密碼與 broker IP 放在 `firmware/comm_secrets.h`（列在 `.gitignore`，範本 `comm_secrets.example.h`）。CMake 找不到此檔時定義不出 `CROSSING_COMM_ENABLED`，編出不含網路功能的版本（`comm_*` 都不做事，`LOG,alive` 顯示 `comm=disabled`），組員不需要帳密也能編譯。broker IP 是筆電在熱點上的位址，換熱點時要更新並重新編譯。
  - **記憶體**：FreeRTOS heap 由 64 KB 調為 128 KB（lwIP、CYW43、CommTask）；`lwipopts.h` 只開 TCP、UDP、DHCP、DNS 與 raw API。
  - **斷網測試**（12/19 實機）：`serial_scenario.py --net-off` 在情境途中關掉手機熱點，6 s 後 `LOG,comm,wifi_down`；斷網中 demo1、demo2 各 18/18，沒有 FATAL、沒有 watchdog 重新開機、`event_dropped=0`，斷網期間的 10 則訊息計入 `dropped`（R6.3）。
  - **已知問題：iPhone 熱點重新開啟後 Pico 找不到**：重新開啟個人熱點後，iOS 只在「設定 → 個人熱點」畫面打開時讓非同一 Apple ID 的裝置找到熱點（同 Apple ID 的筆電不受影響）。12/19 實測：熱點打開後 2 分多鐘每次連線都逾時（`rc=-2`）；打開該畫面約 9 s 後 CommTask 自動重連，不需重新開機。SDK 在找不到熱點時也回傳逾時，無法與其他原因區分。**Demo 時熱點斷過就打開該畫面等 Pico 連回**；MQTT 沒連上不影響平交道功能，事件紀錄以序列埠為準。

- **CrossingTask 的迴圈**：等待事件最多 20 ms；收到事件就處理，且**每一圈都呼叫 `fsm_tick`**，不只在等待逾時時呼叫，避免事件密集（如每 50 ms 一筆 `EV_TOF_SAMPLE`）時延後 WARNING → MONITOR 的轉移。
- **動作分派 `apply_actions()`**（CrossingTask 內）：`STATE` 與號誌直接呼叫輸出層（號誌最先，EMERGENCY 時最緊急）；柵欄目標角度與警示開／關以 task notification（`eSetValueWithOverwrite`）通知 GateTask、AlarmTask；受困偵測開／關以訊息送進 ObstacleTask 佇列。
- **受困偵測開關走 ObstacleTask 的佇列**（12/13 修改，取代原本的 `volatile` 旗標）：開關訊息與 ToF 讀值都由 CrossingTask 依序送進同一個佇列，ObstacleTask 看到的先後順序與狀態機轉移完全一致，不會把開關前的讀值算進新的一輪。每次收到「開」都重設 `obstacle_filter`（T6a 起，已開啟時也重設）：按鈕解除後回到 MONITOR 時，濾波器不會停在「已判定受困」而在車仍在時顯示綠燈。
- **長按偵測**（T6a，R4.4）：CrossingTask 每一圈（最長 20 ms）呼叫 `hw_button_is_pressed()`，交給 core 的 `button_hold`；連續按住滿 `BUTTON_LONG_PRESS_MS` 時產生 `EV_BUTTON_LONG`（`t_us` 為達到的時間），與其他事件同樣經狀態機、送 `EVT`、分派動作。按下的 `EV_BUTTON` 由中斷投遞，一定比 2 秒後的長按先處理。`hw_button_is_pressed()` 只讀取 `hw_io.c` 的變數、不驅動元件，因此不經輸出層的 mutex。
- **時間戳**：`EVT` 的 `t_us` 為事件產生的時間（`sim_link` 解析時、按鈕中斷時）；`EV_OBSTACLE`／`EV_CLEAR` 沿用確認的那一筆 ToF 讀值的時間，供 T14 計算反應時間。
- **事件投遞**（`src/rtos/event_queue.c`）：`event_post()`、`event_post_from_isr()` 一律不等待，佇列滿時丟棄並計數，由 HeartbeatTask 的 LOG 回報。按鈕回呼在中斷中執行，只呼叫 `event_post_from_isr()`；`configMAX_SYSCALL_INTERRUPT_PRIORITY` 為 16，SDK 預設中斷優先權 0x80 低於此值，可合法使用 FromISR API。按鈕在 CrossingTask 啟動後才以 `hw_button_init()` 註冊，避免排程器啟動前的中斷要求切換 task。
- **已知限制：事件佇列滿時，以變化觸發的事件遺失後不會再產生**（12/20 T15 審查發現，決定不修改，記錄於此）：
  - `event_post()` 送不進事件佇列（長度 16）時只計數；ObstacleTask 不檢查投遞結果，`obstacle_filter` 已改變判定，之後不會重送 `EV_OBSTACLE`／`EV_CLEAR`；`sim_link` 的 IR 事件只在光束變化時送一次；受困偵測開關訊息送不進 ObstacleTask 佇列時等 20 ms 後放棄（計入 `obst_dropped`）。
  - 可能的結果：`EV_OBSTACLE` 遺失時停在 MONITOR、號誌綠燈；`EV_IR_APPROACH` 遺失時停在 IDLE，列車通過時柵欄升起；`EV_IR_EXIT` 遺失時停在 CROSSING、柵欄一直放下。
  - 發生條件：SerialTask 持有序列埠 mutex 解析輸入時，CrossingTask 處理非 ToF 事件需要同一把 mutex 而等待，同一次讀到的後續行累積在佇列中；要一次累積超過 16 行（USB 積壓約 0.8 s 以上）才會滿。
  - 現況：12/20 所有實機紀錄（含 T14 量測，`LOG,alive` 共 179 筆以上）的 `event_dropped`、`obst_dropped` 都是 0，未曾發生；不另做壓力測試。HeartbeatTask 持續回報這兩個計數，Demo 與量測後以紀錄確認。
- **開機順序**（`main.c`）：`watchdog_enable_caused_reboot()` → `stdio_init_all()` → `out_init()` → `tasks_start(booted_by_watchdog)`（`fsm_init`、送出初始輸出、建立佇列與 tasks、`sim_link_init(event_post)`）→ `safety_start()` → `comm_start(booted_by_watchdog)` → HeartbeatTask → `vTaskStartScheduler()`。開機時 USB 序列埠尚未被電腦辨識，初始輸出會遺失，由每秒的定期重送補上；開機原因因此改由 HeartbeatTask 每 10 秒的 LOG 回報。
  - **R5.3 的判斷**：`watchdog_enable_caused_reboot()` 只在「啟用 watchdog 後逾時」造成的重新開機為 true。上電、`picotool load -x -f` 與 `picotool reboot -f`（經 USB reset 介面呼叫 `watchdog_reboot()`，會清除判斷用的 scratch 暫存器）都是一般開機，回到 IDLE。
- **建立失敗**：Pico SDK 預設以 Release 編譯，`assert` 被關閉，`configASSERT` 不會檢查；佇列與 task 建立失敗一律明確 `panic("LOG,FATAL,…")`（記憶體不足另由 `vApplicationMallocFailedHook` panic）。
- **輸出層 `out.c`**（R7.1，T10）：韌體中唯一驅動實體元件與寫入 USB 序列埠的地方，介面見 `src/rtos/out.h`。
  - 狀態類：`out_gate(deg)`、`out_lamp(left, right)`、`out_signal(s)` 在**同一個臨界區內**依序呼叫 `hw_*_set` 與 `sim_link_send_*`，使實體與模擬器一致；`out_state(s)` 只送 `STATE`（沒有實體元件）。
  - 警鈴：`out_buzzer(on)` **只驅動實體**。協定沒有警鈴訊息，模擬器以 `LAMP` 是否交替閃爍推知警鈴（R1.2：警示燈與警鈴總是同時開關），因此不修改共用協定（12/13 決定）。
  - 事件與除錯：`out_evt(type, t_us)` 送 `EVT,<name>,<t_us>`（R8.1），名稱由 core 的 `fsm_event_name()` 提供，`EV_TOF_SAMPLE` 不送；`out_log(fmt, …)` 自動加上 `LOG,` 前綴，內文的換行改為空白、超過 120 字元截斷，確保一筆 LOG 只佔一行。
  - 定期重送：輸出層記住 `STATE`、`GATE`、`LAMP`、`SIG` 的目前值，`out_resend_all()` 在同一個臨界區內重送（`STATE` 尚未送過則略過），不再呼叫 `hw_io`。由哪個 task、多久呼叫一次於 T11 決定（protocol.md 提議 1 秒）。
  - **mutex 範圍**：一把非遞迴 mutex 保護全部序列埠讀寫，包括 `out_serial_poll()`（持鎖呼叫 `sim_link_poll()`，其中回覆的 `PONG` 也受保護）。因此 `sim_link` 的事件出口在持鎖時被呼叫，**出口內不可呼叫 `out_*`**，只能把事件送進佇列。
  - **只能在 task 中呼叫，不可在 ISR 中呼叫**（N2）。排程器啟動前（開機時的初始輸出）只有一個執行緒，不上鎖。
  - 開機順序：`out_init()`（建立 mutex、`hw_init()`）→ `sim_link_init(sink)` → 依 `fsm_init()` 的動作輸出初始狀態 → `vTaskStartScheduler()`；由 T11 的 `main.c` 執行。
  - **watchdog 重新開機時的柵欄**（T12 已處理）：`hw_init()` 會先輸出升起的角度；`tasks_start()` 緊接著（排程器啟動前、相隔數微秒）直接輸出 `fsm_init()` 決定的初始角度，GateTask 也從這個角度開始，因此 FAILSAFE 開機時柵欄不會先升起再放下，也不需修改吳柏霖交付的 `hw_init()`。代價：若重新開機前柵欄是升起的，會直接跳到放下，不平順移動（R2.3 的例外，安全優先）。
- **序列埠的 RX**：`sim_link_poll()` 不會阻塞，由 RTOS 層的 task 每 1～5 ms 呼叫；`sim_link` 解析後呼叫開機時以 `sim_link_init(sink)` 註冊的回呼，回呼內呼叫 `event_post()`（第 5.2 節）；`TOF` 讀值轉成 `EV_TOF_SAMPLE` 事件（依計畫書，所有事件共用同一個佇列）。
- **佇列負擔**：`EV_TOF_SAMPLE` 每 50 ms 一筆，CrossingTask 收到後立即轉送，不影響緊急事件的處理；T11 實機驗證時以 HeartbeatTask LOG 的 `event_dropped`、`obst_dropped` 確認佇列不會滿。

## 4. 建置與測試設計

- **韌體**：`firmware/CMakeLists.txt` 使用 `pico_sdk_import.cmake`（取自 Pico SDK 2.2.0 `external/`）與 `FreeRTOS_Kernel_import.cmake`（取自 raspberrypi/FreeRTOS-Kernel 的 `portable/ThirdParty/GCC/RP2350_ARM_NTZ/`，依 `PICO_BOARD` 自動選用 `RP2350_ARM_NTZ` port）；兩者分別讀取 `PICO_SDK_PATH`、`FREERTOS_KERNEL_PATH`。`PICO_BOARD=pico2_w`；啟用 USB stdio、關閉 UART stdio。
  - FreeRTOS 以**單核**（`configNUMBER_OF_CORES 1`）執行，heap_4、tick 1 ms，設定於 `src/rtos/FreeRTOSConfig.h`；啟用堆疊溢位與記憶體不足 hook（印出 `LOG,FATAL,…` 後 `panic()`）。
  - `src/core/` 編成靜態函式庫 `crossing_core`（與電腦端測試同一批檔案）；`hw_io.c`、`sim_link.c` 與 `src/rtos/` 編進執行檔 `crossing`。
  - 板載 LED 與 Wi-Fi 經 CYW43 控制，T13 起連結 `pico_cyw43_arch_lwip_sys_freertos` 與 `pico_lwip_mqtt`（lwIP 設定在 `src/rtos/lwipopts.h`）；`cyw43_arch_init()` 須在排程器啟動後於 task 內呼叫（HeartbeatTask）。
  - `firmware/comm_secrets.h` 存在時才啟用 CommTask；檢查啟用版本能否編譯時可用 `-DCROSSING_COMM_SECRETS=<範本路徑>` 指定範本（假帳密，只檢查編譯）。
- **接線測試韌體 `crossing_hwtest`**（T9a）：與 `crossing` 同一個 `CMakeLists.txt`，`cmake --build build` 一併產生 `build/crossing_hwtest.uf2`。只連結 `hw_io.c`，不含 FreeRTOS、狀態機與 `sim_link`，把變因限縮在接線與 `hw_io.c`；自動循環驅動每個元件並以 `LOG,HWTEST,…` 說明應看到的結果，按鈕事件記錄累計次數與間隔（中斷只記時間，主迴圈列印）。換元件、搬動麵包板或 Demo 前可重複使用；測完燒回 `crossing.uf2`。
- **電腦端測試**：`firmware/test/CMakeLists.txt` 只編譯 `src/core/*.c` 與 `test/*.c`，使用 Unity 測試框架（以 CMake FetchContent 取得）；以 `ctest` 執行。
  - `test_sim_link`、`test_out` 另外加入 `test/stubs/` 的替身（Pico SDK 的 `printf`／`getchar`、FreeRTOS 的 mutex 與排程器狀態、`hw_io`），替身只加在這兩個測試的 include 路徑，不影響 core 的純 C 檢查。`test_out` 使用吳柏霖交付的真實 `sim_link.c`，檢查實際送出的序列埠字串，並檢查每一行輸出與每次 `hw_io` 呼叫都在持有 mutex 時發生。
- **測試對應**：第 2.1 節轉移表的每一列至少一個測試；`obstacle_filter`、`tof_monitor`、`task_watch` 的門檻與邊界各至少一個測試；`gate_motion`（R2.3）、`alarm_pattern`（R1.2、R1.3）、`button_hold`（R4.4）、`safety_policy`（R5.1、R5.2）、`mqtt_format`、`comm_backoff`（R6）以純 C 測試，tasks 只負責計時與呼叫。
- **開發用靜音**：CMake 選項 `CROSSING_MUTE_BUZZER`（預設 `OFF`）。開啟時 `out_buzzer()` 一律關閉警鈴，設定時 CMake 會印出警告；HeartbeatTask 的 LOG 會顯示 `buzzer_muted=1`。Demo 與 T14 量測一律用預設的正式版本。
- **實機情境測試 `tools/serial_scenario.py`**（T11）：只用 Python 標準函式庫，經 USB 序列埠暫代模擬器送出協定訊息，記錄每一行回傳與時間，並檢查轉移表、柵欄平順移動（每步 ≤ 3°）、警示燈交替、WARNING → MONITOR 約 3 秒、所有回傳都符合協定格式（沒有交錯）。情境：`ping`、`demo1`（正常通過）、`demo2`（車輛受困）、`demo3`（IDLE 按下按鈕再長按解除）、`demo3b`（列車接近中按下、長按解除後列車通過）、`demo3c`（受困觸發後長按解除，車仍在時再次判定受困）；`demo3`～`demo3c` 需人按實體按鈕。
  - **T12 起**：和模擬器一樣每 50 ms 持續送出 `TOF`（無車 8190），受困情境改為切換數值；腳本結束停止送出後 Pico 會進入 FAILSAFE，因此新增 `--reboot`（開始前 `picotool reboot -f`）。新增 `demo4`（停止送 `TOF` → FAILSAFE，之後的事件全部忽略）與 `stuck`（搭配 `build-stuck/`：task 卡住 → 重新開機 → FAILSAFE，柵欄維持放下），兩者結束時停在 FAILSAFE，只能放在最後。語音與通知提示改為不等待，避免中斷 `TOF`。
  - **已知問題：`picotool reboot -f` 偶爾不結束**（12/17～12/18 實機調查）：在 macOS 上約 2/10 的機率，Pico 已重新開機（序列埠約 0.15 s 消失、0.9 s 回來），picotool 卻不結束。沒有 watchdog 的 T6a 韌體對照 10 次同樣 2/10，Pico 每次都有重新開機，因此判定與韌體無關，屬 picotool／macOS 的 USB 層問題，不再追查。`--reboot` 因此不等 picotool 結束，改以「序列埠消失再回來」判斷成功，成功後中止 picotool；序列埠 15 秒內沒有回來才算失敗並提示拔插 USB。另外曾有一次插在另一個 USB 孔（bus 0）時，重新開機後 USB 沒有被重新辨識（程式仍在執行），拔插後改用 bus 1 未再發生。
  - **12/20 起：`demo2b`**（受困判定的遲滯區間，不需人操作，約 35 秒，加入 `all`）：從 MONITOR 開始依序送 P1 讀值 300（不受困）、P2 平均 310 的雜訊 5 s（不受困）、P3 讀值 100（受困）、P4 平均 305 的雜訊 10 s（不解除）、P5 讀值 319（不解除；開始前先確認狀態為 EMERGENCY，否則記一項失敗並跳過）、P6 平均 500 的雜訊 10 s（剛好解除 1 次、之後不再受困）、P7 讀值 100 再 320（受困後解除）、P8 列車通過；最後檢查沒有 `LOG,FATAL`、`obst_dropped = 0`。
    - 雜訊以固定種子產生（與模擬器相同：高斯 σ = 5、四捨五入、下限 0），每次送出相同的序列；送出前先確認序列有意義（P4 有連續 3 筆在受困門檻兩側、沒有連續 3 筆 >= 320）。P4 的種子使沒有遲滯的韌體反覆解除 5 次，P6 使舊門檻 500 的韌體受困 7 次。
    - 改用手動拖曳驗證不可行：畫面比例 0.28 px/mm，295～315 只有約 5.6 個像素，滑鼠無法穩定停住 5 秒（12/20 實機兩次嘗試都沒有停在區間內）。
    - 腳本的門檻常數與 `config.h` 由 `tools/test_serial_scenario.py`（29 項，`python3 -m unittest tools/test_serial_scenario.py`）比對；同一檔以和韌體相同邏輯的參考模型確認序列能區分有／沒有遲滯，並測試 `Link.set_tof_series`、`Scenario.expect_count` 與 P5 的前提。
    - 實機（12/20）：正確的靜音版 39/39；暫時把解除條件改成 `>= 300` 編譯的 `build-mut/`，P4 解除 5 次、號誌紅綠來回閃而失敗，與參考模型相同。
  - **T13 起**：`--net-off`（等 MQTT 連上 → 語音提示關熱點 → 等 `LOG,comm,wifi_down`／`mqtt_down` → 斷網中執行情境 → 提示打開熱點並停在個人熱點設定畫面 → 等 `LOG,comm,up`）與 `--net-boot-off`（提示關熱點、等筆電 en0 沒有 IP → `--reboot` → 確認 `wifi_fail` → 執行情境 → 同樣提示打開熱點並等重連）；兩者最後都檢查全程沒有 `LOG,FATAL`、`boot=watchdog`，且 `event_dropped=0`（R6.3）。
- **全系統串聯 `tools/demo_check.py`**（12/19）：模擬器（`simulator/`）開著序列埠時無法再用 `serial_scenario.py`，改讀模擬器每行即時寫入的 `simulator/logs/run_*.csv`（`t_host_us,kind,line`，回合以 `SCN,<name>,start/end/abort` 包住）。只用標準函式庫，測試為 `tools/test_demo_check.py`（`python3 -m unittest tools/test_demo_check.py`）。
  - 檢查模式：依回合檢查計畫書第七節 4 個情境——正常通過（狀態順序、WARNING → MONITOR 2.9～3.2 s、柵欄放下後列車才進入）、受困（`IR,A,1` → `SIG,R` ≤ 4.37 s，紅燈期間沒有 `TX IR,E,1`）、緊急按鈕（`EVT,BUTTON` 後 100 ms 內 `SIG,R`）、ToF 故障（最後一筆 `TOF` → `EVT,FAULT` 0.50～0.70 s、之後一直 FAILSAFE）；共通檢查回合正常結束、柵欄每步 ≤ 3°、警示燈交替、沒有 `LOG` 以外的 `DROP`。`--mqtt` 另外對照 `mqtt_logger.py` 的 CSV，每個 `EVT` 都要有相同 `type` 與 `t_ms` 的 `crossing/event`。
  - 12/19 加入：模擬器送 `TOF` 的最大間隔 < 0.5 s（`tof_fault` 回合除外）；列車接近（`TX IR,A,1`）到完全離開（其後的 `TX IR,X,0`）之間柵欄不升起（R2.2）。
  - 12/20 加入：
    - **紅燈期間列車沒有進入改為檢查每一段紅燈**（`_red_windows`：`SIG,R` 到下一個 `SIG,G`／`SIG,OFF`，重送的 `SIG,R` 不切段）。原本只看第一段，C 階段手動受困時列車在第 3 段紅燈進入沒有被抓到。
    - **受困判定沒有反覆切換**：受困回合（自動與手動）`EVT,OBSTACLE` 最多 1 次。
    - **手動受困（`trapped_manual`）**：原本只有共通檢查。新增有偵測到受困、`IR,A,1` → `SIG,R` 時間、每一段紅燈期間沒有進入、狀態順序。放車時間由操作的人決定：超過 4.37 s 只註明「放車太晚」不判失敗，此時第一段紅燈中進入屬 R3.6，狀態順序為 WARNING → MONITOR → EMERGENCY → CROSSING → IDLE；及時放車則為 WARNING → MONITOR → EMERGENCY → MONITOR → CROSSING → IDLE。
    - 以 12/20 實際紀錄重新檢查：C 階段手動回合判失敗（`EVT,OBSTACLE` 3 次、第 3 段紅燈進入），改門檻後放車太晚的回合與重跑的回合判通過。測試 44 → 56 項。
  - `--follow`：即時跟著最新的紀錄唸出提示（情境 3：列車過 A 光束時「請按按鈕」、進入 EMERGENCY 時「請按住 2 秒解除」、長按成立時「可以放開」）。
  - macOS 上的模擬器：`/opt/homebrew/bin/python3.12 -m venv simulator/.venv` 後安裝 `simulator/requirements.txt`；字型已加入 macOS 的黑體（12/19 修改）。
- **模擬器的序列埠連線改在子行程執行**（12/19，修改戴卓彥的 `simulator/`，新增 `simulator/link_proc.py`）：
  - **問題**：12/19 實機串聯情境 2 時，模擬器送 `TOF` 的間隔多次超過 500 ms（連線後第 2.9 s 停 0.78 s、執行中最大 0.904 s），Pico 依 R5.1 判定 ToF 逾時進入 FAILSAFE，之後每回合都逾時中止（9 分鐘只跑 3 回）。
  - **診斷**：原本的 `Link` 以執行緒送 `TOF`／`PING`，和 pygame 主迴圈共用 GIL。替主執行緒的呼叫計時後，`TOF` 停頓與 pygame 呼叫精確對上：視窗被啟用（切到最前面、滑鼠點擊）時 `pygame.event.get` 0.27～0.38 s，平常 `draw` 偶爾 0.1～0.17 s；GC 沒有超過 80 ms 的紀錄。啟動時另有 pygame 初始化、建立視窗、載入字型約 0.37 s。假 Pico 對照：不開視窗、視窗在最前面、視窗在背景三種情況的最大間隔分別為 0.367、0.491、0.521 s。
  - **修改**：
    - `main.py` 先完成 pygame 初始化、建立視窗、載入字型，再開始連線。
    - `ProcessLink`（`link_proc.py`）在 spawn 子行程執行原本的 `Link`（TX／RX／重連／寫紀錄），子行程有自己的 GIL；介面與 `Link` 相同，`scenarios.py` 不需修改。主迴圈每幀以 `publish_tof()` 把 ToF（含雜訊與故障注入）寫入共享值，子行程每 50 ms 送出最新值；主迴圈卡住時子行程重送上一個值（core 沒有「連續相同讀值即故障」的判定）。`send()`、SCN 紀錄經佇列交給子行程，紀錄的時間戳在主行程呼叫當下取得；RX 時間戳改在子行程取得，不再被 GIL 延遲。子行程監看主行程，主行程被強制結束時自行結束並釋放序列埠。
    - 原本的執行緒版保留為 `ThreadedLink`（`main.py --threaded-link`），只供比較。
    - `demo_check.py` 新增「模擬器送 `TOF` 的最大間隔 < 0.5 s」，並在讀檔後依時間戳排序（子行程寫入的行序可能比時間戳晚幾毫秒）。
    - 執行環境：macOS 以 `defaults write org.python.python NSAppSleepDisabled -bool YES` 關閉 Python 的 App Nap（還原：`defaults delete org.python.python NSAppSleepDisabled`）。
  - **量測**：
    | 情況 | `TOF` 最大間隔 |
    | --- | --- |
    | 修改前，實機情境 2 | 0.904 s（Pico 進入 FAILSAFE） |
    | 修改前，假 Pico，視窗啟用 | 0.407 s |
    | 修改後，假 Pico，視窗啟用並在主迴圈強制佔住 GIL 1 s | 0.107 s |
    | 修改後，實機情境 2 十回 | 每回 0.056～0.173 s，10/10 通過 |
  - **測試**：`simulator/tests/test_link_proc.py`（P1 介面、P2 假 Pico 端對端、P3 `TOF` 取自共享值、P4 主行程佔住 GIL 1 s 時 `TOF` 間隔 < 0.15 s、P4c 對照組：執行緒版 > 0.5 s、P5 紀錄時間戳、P6 停止、P7 主行程被強制結束時子行程自行結束、P8 子行程意外結束時回報、P9 以 pty 測真正的 `SerialTransport`，Windows 跳過）、`tests/test_startup_order.py`。尚未在 Windows 實測（戴卓彥的環境），建議以 `--fake` 跑一次。
- **量測**：`EVT` 訊息附 `time_us_64()` 時間戳；必要時以 GP26／GP27 翻轉電位供邏輯分析儀量測。

## 5. 共用介面（12/9 定案）

依執行計畫書第四節寫成下列共用檔案；**內容以這些檔案為準**，本節只摘要設計考量。

### 5.1 序列埠與 MQTT 協定（`docs/protocol.md`）

照計畫書「介面一」「介面三」，另補充：除錯輸出以 `LOG,` 開頭、`PONG` 由 `sim_link` 直接回覆、`EVT` 的事件名稱；第三節的待決事項已全部決定（12/21：重送週期 1 秒；不新增 `RESET`；紅外線故障列為已知限制）。第四節為模擬器假設（12/17 由戴卓彥交付的 `simulator/` 整理）：ToF 範圍 0–8190（8190 = 無目標）、場景幾何與時序，以及情境 1–5 與韌體目前的對應；只補充、不改第一、二節的格式。

### 5.2 `firmware/events.h`

- 採用吳柏霖的版本（12/9 交付）。事件種類照計畫書；`event_t.value` 存 `EV_TOF_SAMPLE` 的距離（mm），其他事件為 0；`event_t.t_us` 為 64 位元（`time_us_64()`），不會溢位。
- 只使用標準 C 型別，不 include FreeRTOS 或 Pico SDK，`core/` 可在電腦上編譯與測試（N1）。
- `EV_BUTTON_LONG`（T6a，12/17 新增，加在列舉最後，既有事件的數值不變）：由 CrossingTask 輪詢產生，`sim_link` 不會產生。
- 事件投遞函式 `event_post()`、`event_post_from_isr()` 不放在共用介面：`sim_link` 以回呼（`sim_event_sink_t`）交出事件，按鈕以 `hw_button_init()` 的回呼通知，因此投遞函式屬 RTOS 層內部介面，宣告在 `firmware/src/rtos/`（T11），由黃羿齊提供。

### 5.3 `firmware/hw_io.h`

採用吳柏霖的版本（12/9 交付）：計畫書的 5 個函式，另加 `hw_init()`（開機時呼叫一次，輸出進入安全初始狀態）。
- `hw_signal_t`（`HW_SIG_OFF`、`HW_SIG_RED`、`HW_SIG_GREEN`）同時供狀態機（`fsm_actions_t`）與 `sim_link_send_signal()` 使用。
- 腳位 `HW_PIN_*`、柵欄角度 `HW_GATE_UP_DEG`／`HW_GATE_DOWN_DEG`、按鈕去彈跳時間定義在此檔，接線見 `docs/wiring.md`。
- `hw_button_init` 的回呼在中斷中執行，只能呼叫 `event_post_from_isr()`（N2）。
- `hw_button_is_pressed()`（T6a，12/17 新增）：回傳去彈跳後是否按著（`hw_button_init()` 前為 false），供長按偵測輪詢；只讀取變數，可在 task 中呼叫。修改吳柏霖的 `hw_io.c` 另開 commit。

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
- **IR 事件的觸發時機**（12/19 修改 `sim_link.c` 的 `handle_ir()`，另開 commit）：`A`、`E` 在光束由通變遮斷時產生 `EV_IR_APPROACH`／`EV_IR_ENTRY`；`X` 改為由遮斷變通（車尾通過）時才產生 `EV_IR_EXIT`。沒有先遮斷就收到 `IR,X,0`（開機、重新連線）不產生事件；重新連線時模擬器重送的 `IR,X,1` 不改變光束狀態，也不會重複觸發。
  - **原因**：12/19 全系統串聯時，`IR,X,1`（車頭到達出口）就觸發 R2.2，柵欄在 `IR,X,0`（車尾通過）前約 1.8 s 已完全升起（情境 1：升起 +11.64 s、`IR,X,0` +14.03 s；情境 2 十回皆同）。計畫書原寫「三道光束都在由通變遮斷時產生」，`fake_pico.py` 則以 `IR,X,0` 判定離開，兩邊不一致。
  - **影響範圍**：程式只改 `sim_link.c`；`events.h` 只更新 `EV_IR_EXIT` 的註解（列舉值不變）。狀態機、`EVT,IR_EXIT` 與 MQTT 格式不變（只是時間點變晚）；模擬器原本就會送 `IR,X,0`，不需修改。R4.5 的 `train_pos` 在 `EV_IR_EXIT` 時改為「沒有列車」，語意變成「列車完全離開」。X 光束持續遮斷（感測器故障）時柵欄不會升起，屬偏安全的失效方向。同步修改計畫書第四節、`docs/protocol.md`（第一節的 Pico 端處理與 4.4 時序表）、R2.2；`tools/serial_scenario.py` 的 `pass_train` 改為 `IR,X,1` 後檢查仍在 CROSSING、`IR,X,0` 後才期望離開；`tools/demo_check.py` 新增「列車完全離開前柵欄不升起」。
  - **驗證**：`test_sim_link` 新增 6 個測試（X 遮斷不產生、恢復時產生且時間為恢復那一行、沒有遮斷就恢復不產生、重複遮斷只產生一次、兩列車兩次、E 不受影響）。

## 6. 目錄結構

```text
firmware/
├─ CMakeLists.txt
├─ pico_sdk_import.cmake、FreeRTOS_Kernel_import.cmake   建置匯入檔（T9）
├─ events.h、hw_io.h   共用介面
├─ hw_io.c、sim_link.c/.h   吳柏霖交付，黃羿齊維護
├─ comm_secrets.example.h   Wi-Fi／broker 設定範本；實際的 comm_secrets.h 不 commit（T13）
├─ src/
│  ├─ core/            crossing_fsm.c/.h、obstacle_filter.c/.h、tof_monitor.c/.h、gate_motion.c/.h、alarm_pattern.c/.h、button_hold.c/.h、task_watch.c/.h、safety_policy.c/.h、mqtt_format.c/.h、comm_backoff.c/.h、config.h
│  ├─ rtos/            main.c、tasks.c/.h、event_queue.c/.h、out.c/.h、safety.c/.h、comm.c/.h、FreeRTOSConfig.h、lwipopts.h
│  └─ hwtest/          hwtest_main.c（接線測試韌體 crossing_hwtest，T9a）
└─ test/
   ├─ CMakeLists.txt
   ├─ test_crossing_fsm.c、test_obstacle_filter.c、test_tof_monitor.c、test_gate_motion.c、test_alarm_pattern.c、test_button_hold.c、test_task_watch.c、test_safety_policy.c、test_mqtt_format.c、test_comm_backoff.c、test_sim_link.c、test_out.c
   └─ stubs/           替身：Pico SDK（pico/、pico_stub.c）、FreeRTOS（freertos/）、hw_io（hw_io_fake.c）
```

專案根目錄另有 `tools/serial_scenario.py`（實機情境測試）、`tools/demo_check.py`（全系統串聯紀錄檢查）與兩者的測試 `tools/test_serial_scenario.py`、`tools/test_demo_check.py`，見第 4 節。

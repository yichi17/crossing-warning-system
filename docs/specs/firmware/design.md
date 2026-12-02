# 韌體設計（design.md）

- 負責人：黃羿齊
- 對應需求：`requirements.md`（R1～R8、N1～N3）
- 狀態：草案。第 5 節的介面為**提議版本**，須與吳柏霖、戴卓彥確認後，才移到共用檔案

## 1. 分層架構

```text
┌────────────── rtos/（FreeRTOS、需實機）────────────────┐
│ CrossingTask  ObstacleTask  GateTask  AlarmTask         │
│ CommTask      SafetyTask    out.c（輸出層）              │
└───────────────┬──────────────────────┬─────────────────┘
                │ 呼叫                  │ 呼叫
┌───────────────▼──────────┐  ┌───────▼─────────────────┐
│ core/（純 C、電腦可測）    │  │ io/（吳柏霖）            │
│ crossing_fsm             │  │ hw_io    → 實體元件      │
│ obstacle_filter          │  │ sim_link → USB 序列埠    │
│ tof_monitor              │  └─────────────────────────┘
└──────────────────────────┘
```

設計原則：所有「判斷」都放在 `core/`，以純函式實作，輸入事件與目前時間、輸出應執行的動作；`rtos/` 只負責接收事件、呼叫 `core/`、把動作交給輸出層。如此狀態機的所有轉移都能在電腦上測試（N1）。

## 2. core/ 模組設計

### 2.1 crossing_fsm（R1～R5）

```c
#include "events.h"   /* event_t、signal_t（純型別，不含 FreeRTOS） */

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
    bool        set_signal; signal_t signal;
    bool        set_obstacle_check; bool obstacle_check_on;
} fsm_actions_t;

void fsm_init(fsm_t *f, bool after_watchdog_reset);                       /* R5.3 */
void fsm_handle_event(fsm_t *f, const event_t *ev, uint32_t now_ms, fsm_actions_t *out);
void fsm_tick(fsm_t *f, uint32_t now_ms, fsm_actions_t *out);            /* 警示計時（R2.1） */
const char *fsm_state_name(fsm_state_t s);                               /* 給 STATE 訊息 */
```

狀態轉移表（未列出的組合一律忽略）：

| 目前狀態 | 事件／條件 | 下一狀態 | 動作 | 需求 |
| --- | --- | --- | --- | --- |
| IDLE | `EV_IR_APPROACH` | WARNING | 警示開、記錄 `warn_start_ms` | R1.1 |
| WARNING | tick：經過 `WARNING_DELAY_MS` | MONITOR | 柵欄放下、受困偵測開 | R2.1 |
| MONITOR | `EV_OBSTACLE` | EMERGENCY | 號誌紅 | R3.2 |
| MONITOR | `EV_IR_ENTRY` | CROSSING | 受困偵測關 | R3.5 |
| EMERGENCY（受困觸發） | `EV_CLEAR` | MONITOR | 號誌綠 | R3.3 |
| CROSSING | `EV_IR_EXIT` | IDLE | 柵欄升起、警示關 | R2.2 |
| 非 FAILSAFE | `EV_BUTTON` | EMERGENCY | 號誌紅、`emergency_by_button = true` | R4.1 |
| 任何狀態 | `EV_FAULT` | FAILSAFE | 柵欄放下、警示開、號誌紅、受困偵測關 | R5.1 |
| FAILSAFE | 任何事件 | FAILSAFE | 無 | R5.4 |

Q1、Q2 決定後補進此表。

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
void tof_monitor_feed(tof_monitor_t *m, uint32_t now_ms);
bool tof_monitor_timed_out(const tof_monitor_t *m, uint32_t now_ms);     /* 超過 TOF_TIMEOUT_MS */
```

## 3. rtos/ task 設計

| Task | 優先權 | 觸發 | 工作 | 需求 |
| --- | --- | --- | --- | --- |
| CrossingTask | 最高（應用層） | 事件佇列（長度 16），逾時 20 ms 以執行 `fsm_tick` | 呼叫 `crossing_fsm`，把動作交給輸出層，送 `EVT` | R1～R5、R8 |
| ObstacleTask | 高 | ToF 佇列（長度 8） | 每筆讀值：餵 `tof_monitor`；若受困偵測開啟則呼叫 `obstacle_filter`，結果送進事件佇列 | R3、R5.1 |
| GateTask | 中 | 目標角度（task notification） | 每 `GATE_STEP_MS` 朝目標移動 `GATE_STEP_DEG` | R2.3 |
| AlarmTask | 中 | 每 `LAMP_PERIOD_MS` | 警示開啟時左右交替閃爍、警鈴持續 | R1.2、R1.3 |
| SafetyTask | 中 | 每 100 ms | 檢查 ToF 逾時與各 task 心跳；全部正常才 `watchdog_update()` | R5.1、R5.2 |
| CommTask | 最低 | 紀錄佇列 + 每 1 s | Wi-Fi 連線、MQTT 發布；失敗只重試不影響其他 task | R6 |

- **共享狀態**：「警示是否開啟」「受困偵測是否開啟」以 `volatile` 旗標加臨界區保護，由 CrossingTask 寫入、其他 task 讀取。
- **輸出層 `out.c`**（R7.1）：`out_gate()`、`out_alarm()`、`out_signal()`、`out_state()` 等，每個函式同時呼叫 `hw_io_*` 與 `sim_link_send_*`。
- **序列埠的 RX**：由吳柏霖的 `sim_link` 自行建立接收 task，解析後呼叫第 5.2 節的 `event_post()`、`tof_sample_post()`。

## 4. 建置與測試設計

- **韌體**：`firmware/CMakeLists.txt` 使用 `pico_sdk_import.cmake` 與 FreeRTOS-Kernel 的 RP2350 port（社群支援 port，實際匯入路徑在 T9 建置時確認）；`PICO_BOARD=pico2_w`；啟用 USB stdio、關閉 UART stdio。
- **電腦端測試**：`firmware/test/CMakeLists.txt` 只編譯 `src/core/*.c` 與 `test/*.c`，使用 Unity 測試框架（以 CMake FetchContent 取得）；以 `ctest` 執行。
- **測試對應**：第 2.1 節轉移表的每一列至少一個測試；`obstacle_filter`、`tof_monitor` 的門檻與邊界各至少一個測試。
- **量測**：`EVT` 訊息附 `time_us_64()` 時間戳；必要時以 GP26／GP27 翻轉電位供邏輯分析儀量測。

## 5. 共用介面提議（待三人確認）

### 5.1 序列埠協定（`docs/protocol.md`）

依計畫書第四節草案，另提議兩點：
- 除錯輸出一律以 `LOG,` 開頭，模擬器應忽略。
- （視 Q3）新增 `RESET` 訊息。

### 5.2 `firmware/include/events.h` 與 `event_bus.h`

拆成兩個標頭：`events.h` 只有純型別，`core/` 可以引用；`event_bus.h` 含 FreeRTOS 型別，只給 `rtos/` 與 `io/` 使用。

```c
/* events.h：純型別 */
typedef enum {
    EV_IR_APPROACH, EV_IR_ENTRY, EV_IR_EXIT,
    EV_OBSTACLE, EV_CLEAR, EV_BUTTON, EV_FAULT
} event_type_t;

typedef enum { SIG_GREEN, SIG_RED } signal_t;

typedef struct { event_type_t type; uint32_t t_us; } event_t;
```

```c
/* event_bus.h：投遞事件（實作在 rtos/，由黃羿齊提供） */
#include "FreeRTOS.h"
#include "events.h"

bool event_post(const event_t *ev);                                   /* task 中呼叫 */
bool event_post_from_isr(const event_t *ev, BaseType_t *woken);       /* ISR 中呼叫 */
bool tof_sample_post(uint16_t mm);                                    /* sim_link 收到 TOF 時呼叫 */
```

### 5.3 `firmware/include/hw_io.h`

```c
void hw_io_init(void);
void hw_gate_set(int deg);
void hw_lamp_set(bool left_on, bool right_on);
void hw_signal_set(signal_t s);
void hw_buzzer_set(bool on);
void hw_button_init(void (*on_press_isr)(void));   /* 去彈跳後於 ISR 中回呼 */
```

### 5.4 sim_link 送出介面（吳柏霖實作）

```c
void sim_link_send_state(const char *name);
void sim_link_send_gate(int deg);
void sim_link_send_lamp(bool left_on, bool right_on);
void sim_link_send_signal(signal_t s);
void sim_link_send_evt(const char *name, uint32_t t_us);
```

## 6. 目錄結構

```text
firmware/
├─ CMakeLists.txt
├─ include/            共用介面（events.h、event_bus.h、hw_io.h）
├─ src/
│  ├─ core/            crossing_fsm.c/.h、obstacle_filter.c/.h、tof_monitor.c/.h、config.h
│  ├─ rtos/            main.c、tasks.c、out.c、safety.c、comm.c、FreeRTOSConfig.h
│  └─ io/              hw_io.c、sim_link.c（吳柏霖）
└─ test/
   ├─ CMakeLists.txt
   └─ test_crossing_fsm.c、test_obstacle_filter.c、test_tof_monitor.c
```

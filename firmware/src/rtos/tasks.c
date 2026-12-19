/* tasks.c — 平交道的主要 tasks（T11），說明見 tasks.h 與 design.md 第 3 節 */
#include "tasks.h"

#include "FreeRTOS.h"
#include "pico/stdlib.h"
#include "queue.h"
#include "task.h"

#include "alarm_pattern.h"
#include "button_hold.h"
#include "comm.h"
#include "config.h"
#include "crossing_fsm.h"
#include "event_queue.h"
#include "gate_motion.h"
#include "hw_io.h"
#include "obstacle_filter.h"
#include "out.h"
#include "safety.h"
#include "sim_link.h"

/* ---- 優先權（N3：CrossingTask 為最高的應用 task） ---- */
#define PRIO_CROSSING (tskIDLE_PRIORITY + 5)
#define PRIO_OBSTACLE (tskIDLE_PRIORITY + 4)
#define PRIO_SERIAL   (tskIDLE_PRIORITY + 4)
#define PRIO_GATE     (tskIDLE_PRIORITY + 3)
#define PRIO_ALARM    (tskIDLE_PRIORITY + 3)

#define TASK_STACK_WORDS 1024 /* out_log 使用 vsnprintf，堆疊需要較大 */

#define FSM_TICK_MS      20   /* CrossingTask 等待事件的最長時間（design.md 第 3 節） */
#define SERIAL_POLL_MS   2    /* sim_link_poll 週期（design.md：每 1～5 ms） */
#define RESEND_PERIOD_MS 1000 /* 狀態類訊息定期重送（protocol.md 提議 1 秒） */
#define OBST_QUEUE_LEN   8

#ifdef CROSSING_TEST_STUCK_TASK
#define STUCK_AFTER_MS 15000 /* 測試用：一般開機 15 秒後 CrossingTask 停住（T12 實機驗證 R5.2） */
#endif

/* ObstacleTask 的佇列：ToF 讀值與受困偵測開關走同一個佇列，先後順序與 CrossingTask 送出時一致 */
typedef enum { OBST_MSG_SAMPLE, OBST_MSG_CHECK_ON, OBST_MSG_CHECK_OFF } obst_msg_kind_t;
typedef struct {
    obst_msg_kind_t kind;
    uint32_t        mm;   /* OBST_MSG_SAMPLE 的距離 */
    uint64_t        t_us; /* OBST_MSG_SAMPLE 的讀值時間，沿用為 EV_OBSTACLE／EV_CLEAR 的時間戳 */
} obst_msg_t;

static fsm_t             fsm;
static QueueHandle_t     obst_queue;
static TaskHandle_t      gate_task_handle;
static TaskHandle_t      alarm_task_handle;
static volatile uint32_t obst_dropped;

/* fsm_init 決定的初始值，tasks 啟動時套用 */
static uint8_t init_gate_deg;
static bool    init_alarm_on;
static bool    init_obstacle_check;
static bool    booted_by_watchdog;

static uint32_t now_ms(void) { return to_ms_since_boot(get_absolute_time()); }

uint32_t tasks_obstacle_dropped_count(void) { return obst_dropped; }

static volatile bool alarm_on_now; /* 最後一次要求的警示開關（T13：crossing/status 的 alarm） */
bool tasks_alarm_on(void) { return alarm_on_now; }

/* ======================= CrossingTask ======================= */

/* 把狀態機的決定分派出去：STATE、號誌直接輸出；柵欄、警示、受困偵測交給各自的 task */
static void apply_actions(const fsm_actions_t *a)
{
    if (a->state_changed) {
        out_state(a->new_state);
    }
    if (a->set_signal) { /* 號誌最先：EMERGENCY 時要求列車停車最緊急 */
        out_signal(a->signal);
    }
    if (a->set_gate) {
        xTaskNotify(gate_task_handle, (uint32_t)a->gate_deg, eSetValueWithOverwrite);
    }
    if (a->set_alarm) {
        alarm_on_now = a->alarm_on;
        xTaskNotify(alarm_task_handle, a->alarm_on ? 1u : 0u, eSetValueWithOverwrite);
    }
    if (a->set_obstacle_check) {
        const obst_msg_t m = {a->obstacle_check_on ? OBST_MSG_CHECK_ON : OBST_MSG_CHECK_OFF, 0, 0};
        if (xQueueSend(obst_queue, &m, pdMS_TO_TICKS(FSM_TICK_MS)) != pdTRUE) {
            obst_dropped++; /* 開關訊息不應遺失；計數由 heartbeat 回報 */
        }
    }
}

static void on_button(void);

/* 狀態機處理一個事件，送出 EVT 並分派動作 */
static void handle_event(const event_t *ev)
{
    fsm_actions_t a;
    fsm_handle_event(&fsm, ev, now_ms(), &a);
    out_evt(ev->type, ev->t_us); /* R8.1：t_us 為事件產生的時間 */
    apply_actions(&a);
    comm_post_event(ev->type, fsm.state, ev->t_us); /* R6.1：不阻塞，失敗只計數（R6.3） */
}

static void crossing_task(void *arg)
{
    (void)arg;
    /* 排程器啟動後才註冊按鈕：避免開機瞬間的中斷在排程器啟動前要求切換 task */
    hw_button_init(on_button);

    button_hold_t hold;
    button_hold_reset(&hold);
    fsm_actions_t a;
    for (;;) {
        safety_checkin(SAFETY_TASK_CROSSING);
#ifdef CROSSING_TEST_STUCK_TASK
        /* 只在一般開機時停住：watchdog 重新開機後照常執行，避免一直重開 */
        if (!booted_by_watchdog && now_ms() >= STUCK_AFTER_MS) {
            out_log("test,stuck,crossing");
            for (;;) {
                vTaskDelay(portMAX_DELAY); /* 阻塞、不再回報心跳 */
            }
        }
#endif
        event_t ev;
        if (event_receive(&ev, FSM_TICK_MS)) {
            if (ev.type == EV_TOF_SAMPLE) { /* 不經狀態機、不送 EVT，直接轉給 ObstacleTask */
                const obst_msg_t m = {OBST_MSG_SAMPLE, ev.value, ev.t_us};
                if (xQueueSend(obst_queue, &m, 0) != pdTRUE) {
                    obst_dropped++;
                }
            } else {
                handle_event(&ev);
            }
        }
        /* R4.4：每一圈輪詢按鈕（最長 FSM_TICK_MS），按住滿 BUTTON_LONG_PRESS_MS 產生 EV_BUTTON_LONG。
         * 按下的 EV_BUTTON 由中斷投遞，一定比 2 秒後的長按先處理 */
        if (button_hold_update(&hold, hw_button_is_pressed(), now_ms())) {
            const event_t lp = {.type = EV_BUTTON_LONG, .value = 0, .t_us = time_us_64()};
            handle_event(&lp);
        }
        /* 每一圈都 tick，避免 ToF 讀值密集時延後 WARNING → MONITOR（design.md 第 3 節） */
        fsm_tick(&fsm, now_ms(), &a);
        apply_actions(&a);
        if (a.state_changed) { /* 計時轉移（WARNING → MONITOR） */
            comm_post_timer(a.new_state, time_us_64());
        }
    }
}

/* ======================= ObstacleTask ======================= */

static void post_event(event_type_t type, uint64_t t_us)
{
    const event_t ev = {.type = type, .value = 0, .t_us = t_us};
    event_post(&ev);
}

static void obstacle_task(void *arg)
{
    (void)arg;
    bool              check_on = init_obstacle_check;
    obstacle_filter_t filter;
    obstacle_filter_reset(&filter);

    for (;;) {
        safety_checkin(SAFETY_TASK_OBSTACLE);
        obst_msg_t m;
        if (xQueueReceive(obst_queue, &m, pdMS_TO_TICKS(SAFETY_CHECKIN_MS)) != pdTRUE) {
            continue; /* 沒有讀值：醒來回報心跳 */
        }
        switch (m.kind) {
        case OBST_MSG_CHECK_ON:
            /* 每次開啟都從「淨空」重新計數，已開啟時也重設（T6a）：按鈕解除後回到 MONITOR 時，
             * 若車仍在，連續 OBSTACLE_CONFIRM_N 筆後再次送出 EV_OBSTACLE，不會停在「已判定受困」 */
            obstacle_filter_reset(&filter);
            check_on = true;
            break;
        case OBST_MSG_CHECK_OFF:
            check_on = false; /* R3.4 */
            break;
        case OBST_MSG_SAMPLE:
            safety_tof_feed(); /* R5.1：不論受困偵測是否開啟都要計時 */
            if (check_on) { /* R3.1、R3.3 */
                const uint16_t mm = m.mm > UINT16_MAX ? UINT16_MAX : (uint16_t)m.mm;
                switch (obstacle_filter_update(&filter, mm)) {
                case OBST_DETECTED: post_event(EV_OBSTACLE, m.t_us); break;
                case OBST_CLEARED:  post_event(EV_CLEAR, m.t_us); break;
                case OBST_NONE:     break;
                }
            }
            break;
        }
    }
}

/* ======================= SerialTask ======================= */

static void serial_task(void *arg)
{
    (void)arg;
    TickType_t last_resend = xTaskGetTickCount();
    for (;;) {
        safety_checkin(SAFETY_TASK_SERIAL);
        out_serial_poll();
        if (xTaskGetTickCount() - last_resend >= pdMS_TO_TICKS(RESEND_PERIOD_MS)) {
            last_resend += pdMS_TO_TICKS(RESEND_PERIOD_MS);
            out_resend_all();
        }
        vTaskDelay(pdMS_TO_TICKS(SERIAL_POLL_MS));
    }
}

/* ======================= GateTask ======================= */

static void gate_task(void *arg)
{
    (void)arg;
    uint8_t    cur    = init_gate_deg; /* tasks_start() 已直接輸出的位置 */
    uint8_t    target = init_gate_deg;
    TickType_t last   = xTaskGetTickCount();
    for (;;) {
        safety_checkin(SAFETY_TASK_GATE);
        uint32_t v;
        if (cur == target) { /* 靜止：等新的目標，最多 SAFETY_CHECKIN_MS 就醒來回報心跳 */
            if (xTaskNotifyWait(0, 0, &v, pdMS_TO_TICKS(SAFETY_CHECKIN_MS)) == pdTRUE) {
                target = (uint8_t)v;
                last   = xTaskGetTickCount();
            }
            continue;
        }
        if (xTaskNotifyWait(0, 0, &v, 0) == pdTRUE) { /* 移動中目標改變：立即反向 */
            target = (uint8_t)v;
        }
        cur = gate_next_deg(cur, target); /* R2.3 */
        out_gate(cur);
        xTaskDelayUntil(&last, pdMS_TO_TICKS(GATE_STEP_MS));
    }
}

/* ======================= AlarmTask ======================= */

static void alarm_apply(bool on, uint32_t phase)
{
    const alarm_output_t o = alarm_pattern(on, phase);
    out_lamp(o.lamp_left, o.lamp_right);
    out_buzzer(o.buzzer);
}

static void alarm_task(void *arg)
{
    (void)arg;
    bool       on    = init_alarm_on;
    uint32_t   phase = 0;
    TickType_t next  = xTaskGetTickCount() + pdMS_TO_TICKS(LAMP_PERIOD_MS);
    alarm_apply(on, phase);
    for (;;) {
        safety_checkin(SAFETY_TASK_ALARM);
        TickType_t wait = pdMS_TO_TICKS(SAFETY_CHECKIN_MS); /* 關閉時也定期醒來回報心跳 */
        if (on) { /* 依截止時間計算，避免重複的開啟通知打亂交替節奏 */
            const TickType_t now = xTaskGetTickCount();
            wait = (TickType_t)(next - now) > pdMS_TO_TICKS(LAMP_PERIOD_MS) ? 0 : next - now;
        }
        uint32_t v;
        if (xTaskNotifyWait(0, 0, &v, wait) == pdTRUE) {
            const bool want = (v != 0);
            if (want != on) { /* 開啟時立即亮燈、響警鈴，不等週期（T14 量測警示啟動延遲） */
                on    = want;
                phase = 0;
                next  = xTaskGetTickCount() + pdMS_TO_TICKS(LAMP_PERIOD_MS);
                alarm_apply(on, phase);
            }
        } else if (on) {
            phase++;
            next += pdMS_TO_TICKS(LAMP_PERIOD_MS);
            alarm_apply(on, phase);
        }
    }
}

/* ======================= 啟動 ======================= */

static void on_button(void) /* 在中斷中執行（hw_io.h）：只投遞事件（N2） */
{
    const event_t ev = {.type = EV_BUTTON, .value = 0, .t_us = time_us_64()};
    event_post_from_isr(&ev);
}

/* Release 編譯（Pico SDK 預設）會關閉 assert，configASSERT 不檢查；建立失敗一律明確 panic */
static void create(TaskFunction_t fn, const char *name, UBaseType_t prio, TaskHandle_t *h)
{
    if (xTaskCreate(fn, name, TASK_STACK_WORDS, NULL, prio, h) != pdPASS) {
        panic("LOG,FATAL,task_create,%s", name);
    }
}

void tasks_start(bool after_watchdog_reset)
{
    fsm_actions_t a;
    booted_by_watchdog = after_watchdog_reset;
    fsm_init(&fsm, after_watchdog_reset, &a); /* R5.3：watchdog 重新開機時進入 FAILSAFE */

    /* 初始輸出：排程器尚未啟動，直接呼叫輸出層（不上鎖）。
     * 柵欄直接輸出初始角度：一般開機為升起（與 hw_init() 相同）；watchdog 重新開機為放下，
     * 緊接在 hw_init() 之後（相隔數微秒，伺服來不及轉動），柵欄不會先升起再放下（R5.3） */
    init_gate_deg       = (uint8_t)a.gate_deg;
    init_alarm_on       = a.alarm_on;
    alarm_on_now        = a.alarm_on;
    init_obstacle_check = a.obstacle_check_on;
    out_gate(init_gate_deg);
    out_state(a.new_state);
    out_signal(a.signal);
    out_lamp(false, false);
    out_buzzer(false);

    event_queue_init();
    obst_queue = xQueueCreate(OBST_QUEUE_LEN, sizeof(obst_msg_t));
    if (obst_queue == NULL) {
        panic("LOG,FATAL,obst_queue");
    }

    create(crossing_task, "crossing", PRIO_CROSSING, NULL);
    create(obstacle_task, "obstacle", PRIO_OBSTACLE, NULL);
    create(serial_task, "serial", PRIO_SERIAL, NULL);
    create(gate_task, "gate", PRIO_GATE, &gate_task_handle);
    create(alarm_task, "alarm", PRIO_ALARM, &alarm_task_handle);

    sim_link_init(event_post); /* 事件出口在 out_serial_poll() 持鎖時被呼叫，只投遞事件 */
}

/* out.c — 輸出層（R7.1），說明見 out.h 與 design.md 第 3 節 */
#include "out.h"

#include <stdarg.h>
#include <stdio.h>

#include "FreeRTOS.h"
#include "pico/stdlib.h" /* printf 經 USB stdio 送出 */
#include "semphr.h"
#include "task.h"

#include "sim_link.h"

#define OUT_LOG_MAX 120 /* LOG 內文最多字元數（不含 "LOG," 與換行），超過截斷 */

static SemaphoreHandle_t serial_mutex;

/* 目前的輸出值，供 out_resend_all() 重送；只在持有 mutex（或排程器啟動前）時讀寫 */
static struct {
    bool        state_known; /* 尚未送過 STATE 時不重送 STATE */
    fsm_state_t state;
    uint8_t     gate_deg;
    bool        lamp_left, lamp_right;
    hw_signal_t signal;
} cur;

/* 排程器啟動前只有一個執行緒，不需要也不能上鎖（沒有目前的 task 可持有 mutex） */
static bool lock(void)
{
    if (xTaskGetSchedulerState() == taskSCHEDULER_NOT_STARTED) {
        return false;
    }
    xSemaphoreTake(serial_mutex, portMAX_DELAY);
    return true;
}

static void unlock(bool locked)
{
    if (locked) {
        xSemaphoreGive(serial_mutex);
    }
}

void out_init(void)
{
    serial_mutex = xSemaphoreCreateMutex();
    configASSERT(serial_mutex != NULL); /* Release 編譯時不檢查；配置失敗會先由 vApplicationMallocFailedHook panic */

    hw_init(); /* 柵欄升起、警示燈滅、號誌滅、警鈴關（hw_io.h） */
    cur.state_known = false;
    cur.state       = ST_IDLE;
    cur.gate_deg    = HW_GATE_UP_DEG;
    cur.lamp_left   = false;
    cur.lamp_right  = false;
    cur.signal      = HW_SIG_OFF;
}

void out_state(fsm_state_t s)
{
    const bool l = lock();
    sim_link_send_state(fsm_state_name(s));
    cur.state       = s;
    cur.state_known = true;
    unlock(l);
}

void out_gate(uint8_t deg)
{
    const bool l = lock();
    hw_gate_set(deg);
    sim_link_send_gate(deg);
    cur.gate_deg = deg;
    unlock(l);
}

void out_lamp(bool left, bool right)
{
    const bool l = lock();
    hw_lamp_set(left, right);
    sim_link_send_lamp(left, right);
    cur.lamp_left  = left;
    cur.lamp_right = right;
    unlock(l);
}

void out_signal(hw_signal_t s)
{
    const bool l = lock();
    hw_signal_set(s);
    sim_link_send_signal(s);
    cur.signal = s;
    unlock(l);
}

void out_buzzer(bool on)
{
#ifdef CROSSING_MUTE_BUZZER
    on = false; /* 開發用靜音（CMake 選項 CROSSING_MUTE_BUZZER，預設關）；Demo 與量測一律用正式版本 */
#endif
    const bool l = lock(); /* 不送序列埠，但與其他輸出維持相同的先後順序 */
    hw_buzzer_set(on);
    unlock(l);
}

void out_evt(event_type_t type, uint64_t t_us)
{
    if (type == EV_TOF_SAMPLE) { /* protocol.md：每 50 ms 一筆，不送 EVT */
        return;
    }
    const bool l = lock();
    sim_link_send_evt(fsm_event_name(type), t_us);
    unlock(l);
}

void out_log(const char *fmt, ...)
{
    char    buf[OUT_LOG_MAX + 1];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof buf, fmt, ap); /* 過長時截斷 */
    va_end(ap);
    for (char *p = buf; *p != '\0'; p++) { /* 一筆 LOG 只能佔一行 */
        if (*p == '\n' || *p == '\r') {
            *p = ' ';
        }
    }

    const bool l = lock();
    printf("LOG,%s\n", buf);
    unlock(l);
}

void out_resend_all(void)
{
    const bool l = lock(); /* 四行在同一個臨界區內送出 */
    if (cur.state_known) {
        sim_link_send_state(fsm_state_name(cur.state));
    }
    sim_link_send_gate(cur.gate_deg);
    sim_link_send_lamp(cur.lamp_left, cur.lamp_right);
    sim_link_send_signal(cur.signal);
    unlock(l);
}

void out_serial_poll(void)
{
    const bool l = lock(); /* sim_link_poll() 會回覆 PONG */
    sim_link_poll();
    unlock(l);
}

void out_snapshot(out_snapshot_t *s)
{
    const bool l   = lock();
    s->state_known = cur.state_known;
    s->state       = cur.state;
    s->gate_deg    = cur.gate_deg;
    s->lamp_left   = cur.lamp_left;
    s->lamp_right  = cur.lamp_right;
    s->signal      = cur.signal;
    unlock(l);
}

/* crossing_fsm.c — 平交道狀態機（R1～R5），說明見 crossing_fsm.h 與 design.md 2.1 */
#include "crossing_fsm.h"

#include <string.h>

#include "config.h"

static void clear_actions(fsm_actions_t *out)
{
    memset(out, 0, sizeof *out);
}

static void enter_state(fsm_t *f, fsm_state_t next, fsm_actions_t *out)
{
    f->state           = next;
    out->state_changed = true;
    out->new_state     = next;
}

static void set_gate(fsm_actions_t *out, int deg)
{
    out->set_gate = true;
    out->gate_deg = deg;
}

static void set_alarm(fsm_actions_t *out, bool on)
{
    out->set_alarm = true;
    out->alarm_on  = on;
}

static void set_signal(fsm_actions_t *out, hw_signal_t s)
{
    out->set_signal = true;
    out->signal     = s;
}

static void set_obstacle_check(fsm_actions_t *out, bool on)
{
    out->set_obstacle_check = true;
    out->obstacle_check_on  = on;
}

void fsm_init(fsm_t *f, bool after_watchdog_reset, fsm_actions_t *out)
{
    clear_actions(out);
    f->warn_start_ms       = 0;
    f->emergency_by_button = false;

    if (after_watchdog_reset) { /* R5.3 */
        enter_state(f, ST_FAILSAFE, out);
        set_gate(out, GATE_DOWN_DEG);
        set_alarm(out, true);
        set_signal(out, HW_SIG_RED);
        set_obstacle_check(out, false);
    } else {
        enter_state(f, ST_IDLE, out);
        set_gate(out, GATE_UP_DEG);
        set_alarm(out, false);
        set_signal(out, HW_SIG_GREEN);
        set_obstacle_check(out, false);
    }
}

void fsm_handle_event(fsm_t *f, const event_t *ev, uint32_t now_ms, fsm_actions_t *out)
{
    clear_actions(out);

    switch (f->state) {
    case ST_IDLE:
        if (ev->type == EV_IR_APPROACH) { /* R1.1 */
            f->warn_start_ms = now_ms;
            enter_state(f, ST_WARNING, out);
            set_alarm(out, true);
        }
        break;

    default:
        /* 其餘轉移於 T4～T6 加入；未列在轉移表的組合一律忽略 */
        break;
    }
}

void fsm_tick(fsm_t *f, uint32_t now_ms, fsm_actions_t *out)
{
    clear_actions(out);

    switch (f->state) {
    case ST_WARNING: {
        /* R2.1「達到」即轉移；有號數差值處理溢位，now 早於 warn_start 時不提早放下柵欄 */
        const int32_t elapsed = (int32_t)(now_ms - f->warn_start_ms);
        if (elapsed >= (int32_t)WARNING_DELAY_MS) {
            enter_state(f, ST_MONITOR, out);
            set_gate(out, GATE_DOWN_DEG);
            set_obstacle_check(out, true);
        }
        break;
    }

    default:
        break;
    }
}

const char *fsm_state_name(fsm_state_t s)
{
    switch (s) {
    case ST_IDLE:      return "IDLE";
    case ST_WARNING:   return "WARNING";
    case ST_MONITOR:   return "MONITOR";
    case ST_EMERGENCY: return "EMERGENCY";
    case ST_CROSSING:  return "CROSSING";
    case ST_FAILSAFE:  return "FAILSAFE";
    }
    return "UNKNOWN";
}

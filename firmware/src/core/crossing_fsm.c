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

/* R5.1、R5.3：四項輸出全部重新下令，不依賴進入前的輸出狀態 */
static void enter_failsafe(fsm_t *f, fsm_actions_t *out)
{
    f->emergency_by_button = false;
    enter_state(f, ST_FAILSAFE, out);
    set_gate(out, GATE_DOWN_DEG);
    set_alarm(out, true);
    set_signal(out, HW_SIG_RED);
    set_obstacle_check(out, false);
}

void fsm_init(fsm_t *f, bool after_watchdog_reset, fsm_actions_t *out)
{
    clear_actions(out);
    f->warn_start_ms       = 0;
    f->emergency_by_button = false;

    if (after_watchdog_reset) { /* R5.3 */
        enter_failsafe(f, out);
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

    /* 跨狀態的規則依序判斷，優先於下方依狀態的轉移（design.md 2.1「判斷順序」） */
    if (f->state == ST_FAILSAFE) { /* R5.4：忽略所有事件，含 EV_FAULT、EV_BUTTON */
        return;
    }
    if (ev->type == EV_FAULT) { /* R5.1 */
        enter_failsafe(f, out);
        return;
    }
    if (ev->type == EV_BUTTON) {
        if (f->state != ST_EMERGENCY) { /* R4.1：不論來源，輸出一律相同；受困偵測不變 */
            enter_state(f, ST_EMERGENCY, out);
            set_gate(out, GATE_DOWN_DEG);
            set_alarm(out, true);
            set_signal(out, HW_SIG_RED);
        }
        f->emergency_by_button = true; /* R4.3：已在 EMERGENCY 時只標記，不輸出動作 */
        return;
    }

    switch (f->state) {
    case ST_IDLE:
        if (ev->type == EV_IR_APPROACH) { /* R1.1 */
            f->warn_start_ms = now_ms;
            enter_state(f, ST_WARNING, out);
            set_alarm(out, true);
        }
        break;

    case ST_WARNING:
        if (ev->type == EV_IR_ENTRY) { /* R2.4（Q5）：列車提早抵達，立即放下柵欄 */
            enter_state(f, ST_CROSSING, out);
            set_gate(out, GATE_DOWN_DEG);
        }
        break;

    case ST_MONITOR:
        if (ev->type == EV_OBSTACLE) { /* R3.2：受困偵測維持開啟（R3.1） */
            f->emergency_by_button = false;
            enter_state(f, ST_EMERGENCY, out);
            set_signal(out, HW_SIG_RED);
        } else if (ev->type == EV_IR_ENTRY) { /* R3.5 */
            enter_state(f, ST_CROSSING, out);
            set_obstacle_check(out, false);
        }
        break;

    case ST_EMERGENCY:
        if (ev->type == EV_CLEAR && !f->emergency_by_button) { /* R3.3；按鈕觸發不自動解除（R4.2） */
            enter_state(f, ST_MONITOR, out);
            set_signal(out, HW_SIG_GREEN);
        } else if (ev->type == EV_IR_ENTRY) { /* R3.6（Q2）：列車未及停車；號誌維持紅燈 */
            f->emergency_by_button = false;
            enter_state(f, ST_CROSSING, out);
            set_gate(out, GATE_DOWN_DEG);
            set_alarm(out, true);
            set_obstacle_check(out, false);
        }
        break;

    case ST_CROSSING:
        if (ev->type == EV_IR_EXIT) { /* R2.2：號誌一律轉綠（R3.6 路徑時為紅） */
            enter_state(f, ST_IDLE, out);
            set_gate(out, GATE_UP_DEG);
            set_alarm(out, false);
            set_signal(out, HW_SIG_GREEN);
        }
        break;

    default:
        /* FAILSAFE、EV_FAULT、EV_BUTTON 已在函式開頭處理；未列在轉移表的組合一律忽略 */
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

const char *fsm_event_name(event_type_t t)
{
    switch (t) {
    case EV_IR_APPROACH: return "IR_APPROACH";
    case EV_IR_ENTRY:    return "IR_ENTRY";
    case EV_IR_EXIT:     return "IR_EXIT";
    case EV_TOF_SAMPLE:  return "TOF_SAMPLE";
    case EV_OBSTACLE:    return "OBSTACLE";
    case EV_CLEAR:       return "CLEAR";
    case EV_BUTTON:      return "BUTTON";
    case EV_FAULT:       return "FAULT";
    }
    return "UNKNOWN";
}

/* button_hold.c — 緊急按鈕長按偵測，說明見 button_hold.h */
#include "button_hold.h"

#include "config.h"

void button_hold_reset(button_hold_t *h)
{
    h->pressed        = false;
    h->fired          = false;
    h->press_start_ms = 0;
}

bool button_hold_update(button_hold_t *h, bool pressed, uint32_t now_ms)
{
    if (!pressed) { /* 放開：下次按下重新計時 */
        h->pressed = false;
        h->fired   = false;
        return false;
    }
    if (!h->pressed) { /* 放開 → 按下 */
        h->pressed        = true;
        h->press_start_ms = now_ms;
    }
    /* 無號數差值處理溢位；「達到」即觸發，每次按住只觸發一次 */
    if (!h->fired && (uint32_t)(now_ms - h->press_start_ms) >= BUTTON_LONG_PRESS_MS) {
        h->fired = true;
        return true;
    }
    return false;
}

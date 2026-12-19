/* mqtt_format.c — MQTT 訊息的 JSON 內容，說明見 mqtt_format.h */
#include "mqtt_format.h"

#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>

static const char *signal_name(hw_signal_t s)
{
    switch (s) {
    case HW_SIG_RED:   return "R";
    case HW_SIG_GREEN: return "G";
    case HW_SIG_OFF:   break;
    }
    return "OFF";
}

/* snprintf 到 buf；放不下（或格式錯誤）時回傳 false 且 buf 為空字串 */
static bool put(char *buf, size_t len, const char *fmt, ...)
{
    if (buf == NULL || len == 0) {
        return false;
    }
    va_list ap;
    va_start(ap, fmt);
    const int n = vsnprintf(buf, len, fmt, ap);
    va_end(ap);
    if (n < 0 || (size_t)n >= len) {
        buf[0] = '\0';
        return false;
    }
    return true;
}

static unsigned long long to_ms(uint64_t t_us) { return (unsigned long long)(t_us / 1000u); }

bool mqtt_format_event(char *buf, size_t len, event_type_t type, fsm_state_t state, uint64_t t_us)
{
    return put(buf, len, "{\"type\":\"%s\",\"state\":\"%s\",\"t_ms\":%llu}",
               fsm_event_name(type), fsm_state_name(state), to_ms(t_us));
}

bool mqtt_format_timer(char *buf, size_t len, fsm_state_t state, uint64_t t_us)
{
    return put(buf, len, "{\"type\":\"TIMER\",\"state\":\"%s\",\"t_ms\":%llu}", fsm_state_name(state), to_ms(t_us));
}

bool mqtt_format_boot(char *buf, size_t len, fsm_state_t state, uint64_t t_us, bool booted_by_watchdog)
{
    return put(buf, len, "{\"type\":\"BOOT\",\"state\":\"%s\",\"t_ms\":%llu,\"boot\":\"%s\"}",
               fsm_state_name(state), to_ms(t_us), booted_by_watchdog ? "watchdog" : "normal");
}

bool mqtt_format_status(char *buf, size_t len, const mqtt_status_t *s)
{
    return put(buf, len,
               "{\"type\":\"STATUS\",\"state\":\"%s\",\"gate\":%u,\"signal\":\"%s\",\"alarm\":%d,"
               "\"t_ms\":%llu,\"boot\":\"%s\",\"dropped\":%" PRIu32 "}",
               fsm_state_name(s->state), (unsigned)s->gate_deg, signal_name(s->signal), s->alarm_on ? 1 : 0,
               to_ms(s->t_us), s->booted_by_watchdog ? "watchdog" : "normal", s->dropped);
}

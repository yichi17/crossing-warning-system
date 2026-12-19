/*
 * mqtt_format.h — MQTT 訊息的 JSON 內容（R6.1、R6.2，T13；格式見 docs/protocol.md 第二節）
 *
 *   crossing/event ：{"type":"<事件名稱>","state":"<處理後的狀態>","t_ms":<開機後毫秒>}
 *                    type 另有 "TIMER"（狀態機計時轉移）與 "BOOT"（開機後第一次連上 broker，多一個 boot 欄位）
 *   crossing/status：{"type":"STATUS","state":…,"gate":<度>,"signal":"R|G|OFF","alarm":0|1,
 *                     "t_ms":…,"boot":"normal|watchdog","dropped":<CommTask 丟棄的訊息數>}
 *
 * 名稱沿用 fsm_event_name()、fsm_state_name()，與序列埠的 EVT、STATE 一致。
 * 每個函式在 buf 放得下完整內容（含結尾 '\0'）時回傳 true；放不下時回傳 false 且 buf 為空字串。
 * 純 C、不含 FreeRTOS／lwIP（N1）。
 */
#ifndef CROSSING_MQTT_FORMAT_H
#define CROSSING_MQTT_FORMAT_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "crossing_fsm.h"
#include "hw_io.h" /* hw_signal_t（只用標準型別） */

#define MQTT_TOPIC_EVENT  "crossing/event"
#define MQTT_TOPIC_STATUS "crossing/status"

typedef struct {
    fsm_state_t state;
    uint8_t     gate_deg;
    hw_signal_t signal;
    bool        alarm_on;
    uint64_t    t_us;
    bool        booted_by_watchdog;
    uint32_t    dropped;
} mqtt_status_t;

bool mqtt_format_event(char *buf, size_t len, event_type_t type, fsm_state_t state, uint64_t t_us);
bool mqtt_format_timer(char *buf, size_t len, fsm_state_t state, uint64_t t_us);
bool mqtt_format_boot(char *buf, size_t len, fsm_state_t state, uint64_t t_us, bool booted_by_watchdog);
bool mqtt_format_status(char *buf, size_t len, const mqtt_status_t *s);

#endif /* CROSSING_MQTT_FORMAT_H */

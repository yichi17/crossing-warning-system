/*
 * event_queue.h — 事件佇列與投遞函式（design.md 第 3 節、5.2 節；RTOS 層內部介面）
 *
 * 所有事件共用一個佇列（長度 EVENT_QUEUE_LEN），由 CrossingTask 取出。
 * 投遞一律不等待：佇列滿時丟棄該事件並計數（heartbeat 的 LOG 會回報），
 * 避免卡住 SerialTask 或中斷。
 */
#ifndef EVENT_QUEUE_H
#define EVENT_QUEUE_H

#include <stdbool.h>
#include <stdint.h>

#include "events.h"

#define EVENT_QUEUE_LEN 16

void event_queue_init(void);                 /* 排程器啟動前呼叫一次 */

void event_post(const event_t *ev);          /* task 中呼叫；型別符合 sim_event_sink_t */
bool event_post_try(const event_t *ev);      /* 同 event_post，回傳是否成功（SafetyTask 失敗時重試） */
void event_post_from_isr(const event_t *ev); /* 中斷中呼叫（按鈕回呼，N2） */

bool     event_receive(event_t *ev, uint32_t timeout_ms); /* CrossingTask 使用；逾時回傳 false */
uint32_t event_dropped_count(void);

#endif /* EVENT_QUEUE_H */

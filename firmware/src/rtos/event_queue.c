/* event_queue.c — 事件佇列與投遞函式，說明見 event_queue.h */
#include "event_queue.h"

#include "FreeRTOS.h"
#include "pico/stdlib.h" /* panic */
#include "queue.h"

static QueueHandle_t     queue;
static volatile uint32_t dropped;

void event_queue_init(void)
{
    queue = xQueueCreate(EVENT_QUEUE_LEN, sizeof(event_t));
    if (queue == NULL) { /* Release 編譯會關閉 configASSERT，因此明確 panic */
        panic("LOG,FATAL,event_queue");
    }
}

bool event_post_try(const event_t *ev)
{
    if (xQueueSend(queue, ev, 0) != pdTRUE) {
        dropped++;
        return false;
    }
    return true;
}

void event_post(const event_t *ev)
{
    (void)event_post_try(ev);
}

void event_post_from_isr(const event_t *ev)
{
    BaseType_t woken = pdFALSE;
    if (xQueueSendFromISR(queue, ev, &woken) != pdTRUE) {
        dropped++;
    }
    portYIELD_FROM_ISR(woken); /* CrossingTask 優先權最高：離開中斷後立即切換過去 */
}

bool event_receive(event_t *ev, uint32_t timeout_ms)
{
    return xQueueReceive(queue, ev, pdMS_TO_TICKS(timeout_ms)) == pdTRUE;
}

uint32_t event_dropped_count(void) { return dropped; }

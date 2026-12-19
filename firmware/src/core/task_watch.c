/* task_watch.c — task 心跳逾時偵測（R5.2），說明見 task_watch.h */
#include "task_watch.h"

#include "config.h"

void task_watch_init(task_watch_t *w, uint8_t n, uint32_t now_ms)
{
    w->n = n > TASK_WATCH_MAX ? TASK_WATCH_MAX : n;
    for (uint8_t i = 0; i < TASK_WATCH_MAX; i++) {
        w->last_ms[i] = now_ms; /* 開機時尚未執行的 task 也有一段寬限時間 */
    }
}

void task_watch_checkin(task_watch_t *w, uint8_t id, uint32_t now_ms)
{
    if (id < w->n) {
        w->last_ms[id] = now_ms;
    }
}

int task_watch_first_stale(const task_watch_t *w, uint32_t now_ms)
{
    for (uint8_t i = 0; i < w->n; i++) {
        /* 有號數差值：處理 uint32_t 溢位；為負（task 搶先回報了較新的時間）時不算逾時 */
        const int32_t elapsed = (int32_t)(now_ms - w->last_ms[i]);
        if (elapsed > (int32_t)TASK_HEARTBEAT_TIMEOUT_MS) {
            return i;
        }
    }
    return -1;
}

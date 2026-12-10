/* tof_monitor.c — ToF 讀值逾時偵測（R5.1），說明見 tof_monitor.h */
#include "tof_monitor.h"

#include "config.h"

void tof_monitor_reset(tof_monitor_t *m)
{
    m->last_ms = 0;
    m->started = false;
}

void tof_monitor_feed(tof_monitor_t *m, uint32_t now_ms)
{
    m->last_ms = now_ms;
    m->started = true;
}

bool tof_monitor_timed_out(const tof_monitor_t *m, uint32_t now_ms)
{
    if (!m->started) {
        return false; /* 尚未收到第一筆讀值 */
    }
    /* 有號數差值：處理 uint32_t 溢位；為負（now 早於最後一次 feed）時不算逾時 */
    const int32_t elapsed = (int32_t)(now_ms - m->last_ms);
    return elapsed > (int32_t)TOF_TIMEOUT_MS;
}

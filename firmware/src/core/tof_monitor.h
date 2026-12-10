/*
 * tof_monitor.h — ToF 讀值逾時偵測（R5.1）
 *
 * 每收到一筆 ToF 讀值呼叫 feed；定期呼叫 timed_out 檢查距上一筆是否「超過」TOF_TIMEOUT_MS。
 *   - 尚未 feed 過（開機後第一筆讀值前）一律不逾時。
 *     限制：若模擬器自始至終未連上，不會判定逾時。
 *   - 剛好等於 TOF_TIMEOUT_MS 不算逾時。
 *   - 以有號數差值比較：now_ms 早於最後一次 feed 的時間（跨 task 搶先執行）時不算逾時；
 *     uint32_t 毫秒計數溢位時仍正確。
 *   - 不鎖住：逾時後再 feed 即恢復未逾時。
 *
 * 純 C、不含 FreeRTOS；跨 task 共用時的臨界區保護由呼叫端負責（T12）。
 */
#ifndef CROSSING_TOF_MONITOR_H
#define CROSSING_TOF_MONITOR_H

#include <stdbool.h>
#include <stdint.h>

typedef struct {
    uint32_t last_ms; /* 最後一筆讀值的時間 */
    bool     started; /* 是否已收到過讀值 */
} tof_monitor_t;

void tof_monitor_reset(tof_monitor_t *m);                            /* 回到「尚未開始」 */
void tof_monitor_feed(tof_monitor_t *m, uint32_t now_ms);            /* 收到一筆讀值 */
bool tof_monitor_timed_out(const tof_monitor_t *m, uint32_t now_ms); /* 超過 TOF_TIMEOUT_MS */

#endif /* CROSSING_TOF_MONITOR_H */

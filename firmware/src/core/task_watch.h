/*
 * task_watch.h — task 心跳逾時偵測（R5.2，T12）
 *
 * 每個受監控的 task 有一個編號（0 ～ n-1），定期呼叫 checkin 回報心跳；
 * SafetyTask 定期呼叫 first_stale，找出距上次心跳「超過」TASK_HEARTBEAT_TIMEOUT_MS 的 task。
 *   - init 時所有 task 的心跳時間都設為 now_ms（開機時尚未執行的 task 也有一段寬限時間）。
 *   - 剛好等於 TASK_HEARTBEAT_TIMEOUT_MS 不算逾時。
 *   - 以有號數差值比較：心跳時間比 now_ms 新（task 在 SafetyTask 取得時間後搶先回報）時不算逾時；
 *     uint32_t 毫秒計數溢位時仍正確。
 *   - 超出範圍的編號忽略；n 超過 TASK_WATCH_MAX 時只監控前 TASK_WATCH_MAX 個。
 *
 * 不需要鎖：每個 task 只寫自己的那一格（32 位元寫入為原子操作），SafetyTask 只讀。
 * 純 C、不含 FreeRTOS（N1）。
 */
#ifndef CROSSING_TASK_WATCH_H
#define CROSSING_TASK_WATCH_H

#include <stdint.h>

#define TASK_WATCH_MAX 8

typedef struct {
    volatile uint32_t last_ms[TASK_WATCH_MAX]; /* 各 task 最後一次心跳的時間 */
    uint8_t           n;                       /* 受監控的 task 數 */
} task_watch_t;

void task_watch_init(task_watch_t *w, uint8_t n, uint32_t now_ms);
void task_watch_checkin(task_watch_t *w, uint8_t id, uint32_t now_ms);
int  task_watch_first_stale(const task_watch_t *w, uint32_t now_ms); /* 逾時的最小編號；都正常回傳 -1 */

#endif /* CROSSING_TASK_WATCH_H */

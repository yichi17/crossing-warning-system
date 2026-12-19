/*
 * safety_policy.h — SafetyTask 每一圈的決定（R5.1、R5.2，T12）
 *
 * 輸入 ToF 是否逾時、第一個心跳逾時的 task、是否已有人要求重新開機，
 * 決定要不要投遞 EV_FAULT、要不要餵 watchdog：
 *   - ToF 逾時（R5.1）：系統仍可信，投遞 EV_FAULT 讓狀態機進入 FAILSAFE，並「繼續」餵 watchdog。
 *     一旦偵測到就記住；投遞失敗（佇列滿）下一圈重試，即使 ToF 已恢復；成功後不再投遞。
 *   - 心跳逾時（R5.2）：程式已不可信，永久停止餵 watchdog，讓系統重新開機（R5.3 開機後進入 FAILSAFE）；
 *     之後即使該 task 恢復也不再餵。stop_now 只在停止的那一圈為 true（供 LOG）。
 *   - 已要求重新開機（例如 picotool reboot -f 經 USB reset 介面呼叫 watchdog_reboot()）：
 *     SDK 以 watchdog 倒數重新開機，繼續餵會把倒數重設而永遠不重開；因此永久停止餵，
 *     但不是故障：stop_now 不為 true、不影響 EV_FAULT 的投遞。
 *
 * 純 C、不含 FreeRTOS（N1）；計時與實際投遞、餵 watchdog 由 SafetyTask 負責。
 */
#ifndef CROSSING_SAFETY_POLICY_H
#define CROSSING_SAFETY_POLICY_H

#include <stdbool.h>

typedef struct {
    bool fault_pending;   /* 已偵測到 ToF 逾時 */
    bool fault_posted;    /* EV_FAULT 已投遞成功 */
    bool feeding_stopped; /* 已因心跳逾時停止餵 watchdog */
    bool reboot_requested; /* 已有人要求重新開機 */
} safety_policy_t;

typedef struct {
    bool post_fault;    /* 這一圈要投遞 EV_FAULT；成功後呼叫 safety_policy_fault_posted() */
    bool feed_watchdog; /* 這一圈要餵 watchdog */
    bool stop_now;      /* 這一圈才停止餵 watchdog */
} safety_decision_t;

void              safety_policy_reset(safety_policy_t *p);
safety_decision_t safety_policy_step(safety_policy_t *p, bool tof_timed_out, int stale_task,
                                     bool reboot_requested);
void              safety_policy_fault_posted(safety_policy_t *p);

#endif /* CROSSING_SAFETY_POLICY_H */

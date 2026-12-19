/* safety_policy.c — SafetyTask 每一圈的決定（R5.1、R5.2），說明見 safety_policy.h */
#include "safety_policy.h"

void safety_policy_reset(safety_policy_t *p)
{
    p->fault_pending   = false;
    p->fault_posted    = false;
    p->feeding_stopped  = false;
    p->reboot_requested = false;
}

safety_decision_t safety_policy_step(safety_policy_t *p, bool tof_timed_out, int stale_task,
                                     bool reboot_requested)
{
    safety_decision_t d = {false, false, false};

    if (tof_timed_out) {
        p->fault_pending = true; /* 記住：投遞成功前每一圈都重試 */
    }
    d.post_fault = p->fault_pending && !p->fault_posted;

    if (stale_task >= 0 && !p->feeding_stopped) {
        p->feeding_stopped = true; /* 永久停止：程式已不可信，交給 watchdog 重新開機 */
        d.stop_now         = true;
    }
    if (reboot_requested) {
        p->reboot_requested = true; /* 記住：SDK 改掉的暫存器之後不會改回 */
    }
    /* ToF 逾時不影響餵 watchdog；已要求重新開機時不餵，否則倒數一直被重設而不重開（不是故障，不送 stop_now） */
    d.feed_watchdog = !p->feeding_stopped && !p->reboot_requested;
    return d;
}

void safety_policy_fault_posted(safety_policy_t *p)
{
    p->fault_posted = true;
}

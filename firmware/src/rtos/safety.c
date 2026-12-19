/* safety.c — SafetyTask 與硬體 watchdog（T12），說明見 safety.h */
#include "safety.h"

#include "FreeRTOS.h"
#include "hardware/watchdog.h"
#include "pico/stdlib.h"
#include "task.h"

#include "config.h"
#include "event_queue.h"
#include "out.h"
#include "safety_policy.h"
#include "task_watch.h"
#include "tof_monitor.h"

/* 優先權：低於 Gate／Alarm（3）、高於 Heartbeat（1）。CrossingTask 仍為最高的應用 task（N3）；
 * 較高優先權的 task 佔住 CPU 時 SafetyTask 跑不到、不會餵 watchdog，一樣會重新開機 */
#define PRIO_SAFETY (tskIDLE_PRIORITY + 2)

static const char *const TASK_NAMES[SAFETY_TASK_COUNT] = {"crossing", "obstacle", "serial", "gate", "alarm"};

static task_watch_t    watch;
static tof_monitor_t   tof; /* ObstacleTask 寫、SafetyTask 讀：在臨界區內存取（design.md 2.3） */
static safety_policy_t policy;

static uint32_t now_ms(void) { return to_ms_since_boot(get_absolute_time()); }

void safety_checkin(safety_task_id_t id)
{
    task_watch_checkin(&watch, (uint8_t)id, now_ms()); /* 每個 task 只寫自己那一格，32 位元寫入不需鎖 */
}

void safety_tof_feed(void)
{
    taskENTER_CRITICAL();
    tof_monitor_feed(&tof, now_ms());
    taskEXIT_CRITICAL();
}

static void safety_task(void *arg)
{
    (void)arg;
    watchdog_enable(WATCHDOG_TIMEOUT_MS, true); /* true：除錯器暫停時 watchdog 也暫停 */
    /* watchdog_enable() 在 scratch[4] 寫入固定值；SDK 的 watchdog_reboot()（例如 picotool reboot -f
     * 經 USB reset 介面以 100 ms 倒數重新開機）會改寫它並立即返回。偵測到被改掉就停止餵，
     * 否則每 100 ms 一次的 watchdog_update() 會把倒數重設，Pico 不一定會重開 */
    const uint32_t scratch4_at_enable = watchdog_hw->scratch[4];

    TickType_t last = xTaskGetTickCount();
    for (;;) {
        xTaskDelayUntil(&last, pdMS_TO_TICKS(SAFETY_PERIOD_MS));

        taskENTER_CRITICAL();
        const uint32_t now     = now_ms();
        const bool     tof_out = tof_monitor_timed_out(&tof, now);
        taskEXIT_CRITICAL();
        const int  stale      = task_watch_first_stale(&watch, now);
        const bool reboot_req = watchdog_hw->scratch[4] != scratch4_at_enable;

        const safety_decision_t d = safety_policy_step(&policy, tof_out, stale, reboot_req);
        if (d.feed_watchdog) { /* 先餵：下面的 LOG 可能等待序列埠 mutex */
            watchdog_update();
        }
        if (d.post_fault) { /* R5.1：佇列滿時下一圈重試 */
            const event_t ev = {.type = EV_FAULT, .value = 0, .t_us = time_us_64()};
            if (event_post_try(&ev)) {
                safety_policy_fault_posted(&policy);
                out_log("fault,tof_timeout");
            }
        }
        if (d.stop_now) { /* R5.2：之後不再餵，WATCHDOG_TIMEOUT_MS 內重新開機 */
            out_log("FATAL,heartbeat,%s", TASK_NAMES[stale]);
        }
    }
}

void safety_start(void)
{
    task_watch_init(&watch, SAFETY_TASK_COUNT, now_ms());
    tof_monitor_reset(&tof);
    safety_policy_reset(&policy);
    if (xTaskCreate(safety_task, "safety", 1024, NULL, PRIO_SAFETY, NULL) != pdPASS) {
        panic("LOG,FATAL,task_create,safety");
    }
}

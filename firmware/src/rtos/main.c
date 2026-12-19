/*
 * main.c — 韌體進入點
 *
 * 開機順序（design.md 第 3 節）：判斷是否為 watchdog 重新開機 → stdio → 輸出層 → 狀態機與 tasks
 * → SafetyTask → CommTask → 排程器。
 * HeartbeatTask 初始化 CYW43 後通知 CommTask（T13），保留板載 LED 1 Hz 閃爍，
 * 每 10 秒以 LOG 回報執行狀態、開機原因、遺失的事件數與 MQTT 連線狀態。
 */
#include <stdbool.h>

#include "FreeRTOS.h"
#include "task.h"

#include "hardware/watchdog.h"
#include "pico/cyw43_arch.h"
#include "pico/stdlib.h"

#include "comm.h"
#include "event_queue.h"
#include "out.h"
#include "safety.h"
#include "tasks.h"

#define HEARTBEAT_HALF_PERIOD_MS 500 /* 亮 0.5 s、暗 0.5 s */
#define HEARTBEAT_LOG_EVERY_S    10

#ifdef CROSSING_MUTE_BUZZER
#define BUZZER_MUTED 1
#else
#define BUZZER_MUTED 0
#endif

static bool booted_by_watchdog; /* R5.3：HeartbeatTask 的 LOG 回報（開機時 USB 尚未連線，無法即時送出） */

static void heartbeat_task(void *arg)
{
    (void)arg;

    /* pico_cyw43_arch_sys_freertos 規定在排程器啟動後才初始化 */
    if (cyw43_arch_init() != 0) {
        for (;;) {
            out_log("FATAL,cyw43_init");
            vTaskDelay(pdMS_TO_TICKS(1000));
        }
    }
    comm_cyw43_ready(); /* T13：CommTask 開始連 Wi-Fi */

    bool       led_on  = false;
    uint32_t   seconds = 0;
    TickType_t last    = xTaskGetTickCount();
    for (;;) {
        led_on = !led_on;
        cyw43_arch_gpio_put(CYW43_WL_GPIO_LED_PIN, led_on);
        if (led_on && ++seconds % HEARTBEAT_LOG_EVERY_S == 0) {
            out_log("alive,%lu,boot=%s,buzzer_muted=%d,event_dropped=%lu,obst_dropped=%lu,comm=%s,comm_dropped=%lu",
                    (unsigned long)seconds, booted_by_watchdog ? "watchdog" : "normal", BUZZER_MUTED,
                    (unsigned long)event_dropped_count(),
                    (unsigned long)tasks_obstacle_dropped_count(), comm_status_name(),
                    (unsigned long)comm_dropped_count());
        }
        xTaskDelayUntil(&last, pdMS_TO_TICKS(HEARTBEAT_HALF_PERIOD_MS));
    }
}

int main(void)
{
    /* 只有「啟用 watchdog 後逾時」造成的重新開機為 true；上電、picotool 燒錄或 reboot 為 false */
    booted_by_watchdog = watchdog_enable_caused_reboot();

    stdio_init_all();
    out_init();
    tasks_start(booted_by_watchdog); /* R5.3 */
    safety_start();                  /* R5.1、R5.2：排程器啟動後才啟用 watchdog */
    comm_start(booted_by_watchdog);  /* R6：最低優先權，失敗不影響上面的 task（R6.3） */

    xTaskCreate(heartbeat_task, "heartbeat", 1024, NULL, tskIDLE_PRIORITY + 1, NULL);
    vTaskStartScheduler();

    /* 只有 heap 不足以建立 idle／timer task 時才會到這裡 */
    panic("LOG,FATAL,scheduler_returned");
}

/* ---- FreeRTOS 防護 hook（FreeRTOSConfig.h 已啟用） ---- */

void vApplicationStackOverflowHook(TaskHandle_t task, char *name)
{
    (void)task;
    panic("LOG,FATAL,stack_overflow,%s", name);
}

void vApplicationMallocFailedHook(void)
{
    panic("LOG,FATAL,malloc_failed");
}

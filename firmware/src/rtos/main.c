/*
 * main.c — 韌體進入點（T9 建置骨架）
 *
 * 目前只有 HeartbeatTask：板載 LED 1 Hz 閃爍，並每秒經 USB 序列埠送出 LOG,alive,<秒數>。
 * 用來確認「編譯 → 燒錄 → FreeRTOS 排程 → task 執行」整條流程。
 * T11 加入 CrossingTask 等主要 tasks 後改寫。
 */
#include <stdio.h>

#include "FreeRTOS.h"
#include "task.h"

#include "pico/cyw43_arch.h"
#include "pico/stdlib.h"

#define HEARTBEAT_HALF_PERIOD_MS 500 /* 亮 0.5 s、暗 0.5 s */

static void heartbeat_task(void *arg)
{
    (void)arg;

    /* pico_cyw43_arch_sys_freertos 規定在排程器啟動後才初始化 */
    if (cyw43_arch_init() != 0) {
        for (;;) {
            printf("LOG,FATAL,cyw43_init\n");
            vTaskDelay(pdMS_TO_TICKS(1000));
        }
    }

    /* USB 序列埠開機後需要一段時間才被電腦辨識，因此每秒都送，而非只在開機送一次 */
    bool       led_on  = false;
    uint32_t   seconds = 0;
    TickType_t last    = xTaskGetTickCount();
    for (;;) {
        led_on = !led_on;
        cyw43_arch_gpio_put(CYW43_WL_GPIO_LED_PIN, led_on);
        if (led_on) {
            printf("LOG,alive,%lu\n", (unsigned long)++seconds);
        }
        xTaskDelayUntil(&last, pdMS_TO_TICKS(HEARTBEAT_HALF_PERIOD_MS));
    }
}

int main(void)
{
    stdio_init_all();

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

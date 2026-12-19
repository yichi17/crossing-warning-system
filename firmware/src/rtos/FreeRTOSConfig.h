/*
 * FreeRTOSConfig.h — FreeRTOS 設定（RP2350 ARM，單核）
 *
 * 單核：N3「CrossingTask 為最高優先權」在單核上語意明確，
 * design.md 第 3 節的共享旗標與臨界區也只需考慮單一核心。
 */
#ifndef FREERTOS_CONFIG_H
#define FREERTOS_CONFIG_H

/* ---- 排程 ---- */
#define configNUMBER_OF_CORES                   1
#define configUSE_PREEMPTION                    1
#define configUSE_TIME_SLICING                  1
#define configTICK_RATE_HZ                      1000 /* 1 tick = 1 ms */
#define configMAX_PRIORITIES                    8
#define configMINIMAL_STACK_SIZE                256  /* 單位為 word */
#define configMAX_TASK_NAME_LEN                 16
#define configUSE_16_BIT_TICKS                  0
#define configIDLE_SHOULD_YIELD                 1
#define configUSE_IDLE_HOOK                     0
#define configUSE_TICK_HOOK                     0
#define configUSE_PASSIVE_IDLE_HOOK             0

/* ---- 記憶體（heap_4） ---- */
#define configSUPPORT_DYNAMIC_ALLOCATION        1
#define configSUPPORT_STATIC_ALLOCATION         0
#define configTOTAL_HEAP_SIZE                   (128 * 1024) /* T13：lwIP／CYW43／CommTask；RP2350 有 520 KB RAM */

/* ---- 同步機制 ---- */
#define configUSE_MUTEXES                       1
#define configUSE_RECURSIVE_MUTEXES             1
#define configUSE_COUNTING_SEMAPHORES           1
#define configUSE_TASK_NOTIFICATIONS            1
#define configQUEUE_REGISTRY_SIZE               8

/* ---- 軟體計時器（Pico SDK 互通與 cyw43 會用到） ---- */
#define configUSE_TIMERS                        1
#define configTIMER_TASK_PRIORITY               (configMAX_PRIORITIES - 1)
#define configTIMER_QUEUE_LENGTH                10
#define configTIMER_TASK_STACK_DEPTH            1024

/* ---- 除錯防護：hook 定義於 main.c ---- */
#define configCHECK_FOR_STACK_OVERFLOW          2
#define configUSE_MALLOC_FAILED_HOOK            1
#include <assert.h>
#define configASSERT(x)                         assert(x)

/* ---- RP2350 port ---- */
#define configENABLE_FPU                        1
#define configENABLE_MPU                        0
#define configENABLE_TRUSTZONE                  0
#define configRUN_FREERTOS_SECURE_ONLY          1
#define configMAX_SYSCALL_INTERRUPT_PRIORITY    16

/* ---- 與 Pico SDK 互通（SDK 的 mutex、sleep 可與 FreeRTOS 共用） ---- */
#define configSUPPORT_PICO_SYNC_INTEROP         1
#define configSUPPORT_PICO_TIME_INTEROP         1

/* ---- 可用的 API ---- */
#define INCLUDE_vTaskDelay                      1
#define INCLUDE_xTaskDelayUntil                 1 /* 不可同時定義舊名 INCLUDE_vTaskDelayUntil，否則 FreeRTOS.h 會 #error */
#define INCLUDE_vTaskDelete                     1
#define INCLUDE_vTaskSuspend                    1
#define INCLUDE_vTaskPrioritySet                1
#define INCLUDE_uxTaskPriorityGet               1
#define INCLUDE_xTaskGetCurrentTaskHandle       1
#define INCLUDE_xTaskGetSchedulerState          1
#define INCLUDE_uxTaskGetStackHighWaterMark     1
#define INCLUDE_xTimerPendFunctionCall          1 /* SYNC_INTEROP 的 event_groups 需要，缺少會編譯失敗 */
#define INCLUDE_xSemaphoreGetMutexHolder        1 /* pico_async_context_freertos（cyw43）需要，缺少會編譯失敗 */
#define INCLUDE_xQueueGetMutexHolder            1

#endif /* FREERTOS_CONFIG_H */

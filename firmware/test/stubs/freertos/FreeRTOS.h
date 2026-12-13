/*
 * FreeRTOS.h — 電腦端測試用替身（不是 FreeRTOS-Kernel）
 *
 * 只提供 src/rtos/out.c 用到的型別與巨集；mutex 與排程器狀態見 semphr.h、task.h，
 * 控制與檢查介面見 freertos_stub.h。只加在 test_out 的 include 路徑。
 */
#ifndef FREERTOS_STUB_H_
#define FREERTOS_STUB_H_

#include <assert.h>
#include <stdint.h>

typedef long     BaseType_t;
typedef uint32_t TickType_t;

#define pdFALSE       ((BaseType_t)0)
#define pdTRUE        ((BaseType_t)1)
#define portMAX_DELAY ((TickType_t)0xffffffffUL)

#define configASSERT(x) assert(x)

#endif /* FREERTOS_STUB_H_ */

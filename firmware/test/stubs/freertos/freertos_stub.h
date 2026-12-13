/*
 * freertos_stub.h — FreeRTOS 替身的控制與檢查介面（只給測試使用）
 *
 * mutex 為非遞迴（與 xSemaphoreCreateMutex 相同）：已上鎖時再上鎖，或未上鎖時解鎖，
 * 在真正的 FreeRTOS 會造成死結或錯誤，替身改為記錄在 stub_mutex_errors()。
 */
#ifndef FREERTOS_STUB_CTRL_H_
#define FREERTOS_STUB_CTRL_H_

#include <stdbool.h>

void stub_rtos_reset(void);                         /* 清除所有計數；排程器回到未啟動 */
void stub_rtos_set_scheduler_running(bool running); /* 模擬 vTaskStartScheduler() 前後 */
bool stub_rtos_scheduler_running(void);

int stub_mutex_created(void); /* xSemaphoreCreateMutex 呼叫次數 */
int stub_mutex_takes(void);   /* 成功上鎖次數 */
int stub_mutex_gives(void);   /* 解鎖次數 */
int stub_mutex_depth(void);   /* 目前是否持有（0 或 1） */
int stub_mutex_errors(void);  /* 重複上鎖、未上鎖就解鎖的次數 */

#endif /* FREERTOS_STUB_CTRL_H_ */

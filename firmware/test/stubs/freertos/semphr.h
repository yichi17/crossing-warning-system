/* semphr.h — 電腦端測試用替身：mutex 只記錄上鎖、解鎖，不會真的阻塞（見 freertos_stub.h） */
#ifndef SEMPHR_STUB_H_
#define SEMPHR_STUB_H_

#include "FreeRTOS.h"

typedef struct stub_mutex *SemaphoreHandle_t;

SemaphoreHandle_t xSemaphoreCreateMutex(void);
BaseType_t        xSemaphoreTake(SemaphoreHandle_t m, TickType_t ticks_to_wait);
BaseType_t        xSemaphoreGive(SemaphoreHandle_t m);

#endif /* SEMPHR_STUB_H_ */

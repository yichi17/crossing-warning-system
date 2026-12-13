/* freertos_stub.c — 電腦端測試用的 FreeRTOS 替身實作，說明見 freertos_stub.h */
#include "freertos_stub.h"

#include <stddef.h>

#include "semphr.h"
#include "task.h"

struct stub_mutex {
    int unused;
};

static struct stub_mutex the_mutex;
static bool              scheduler_running;
static int               created, takes, gives, depth, errors;

void stub_rtos_reset(void)
{
    scheduler_running = false;
    created = takes = gives = depth = errors = 0;
}

void stub_rtos_set_scheduler_running(bool running) { scheduler_running = running; }
bool stub_rtos_scheduler_running(void) { return scheduler_running; }

int stub_mutex_created(void) { return created; }
int stub_mutex_takes(void) { return takes; }
int stub_mutex_gives(void) { return gives; }
int stub_mutex_depth(void) { return depth; }
int stub_mutex_errors(void) { return errors; }

SemaphoreHandle_t xSemaphoreCreateMutex(void)
{
    created++;
    return &the_mutex;
}

BaseType_t xSemaphoreTake(SemaphoreHandle_t m, TickType_t ticks_to_wait)
{
    (void)ticks_to_wait;
    if (m == NULL || depth > 0) { /* 非遞迴 mutex 重複上鎖：真機上會永遠等待 */
        errors++;
        return pdFALSE;
    }
    depth = 1;
    takes++;
    return pdTRUE;
}

BaseType_t xSemaphoreGive(SemaphoreHandle_t m)
{
    if (m == NULL || depth == 0) {
        errors++;
        return pdFALSE;
    }
    depth = 0;
    gives++;
    return pdTRUE;
}

BaseType_t xTaskGetSchedulerState(void)
{
    return scheduler_running ? taskSCHEDULER_RUNNING : taskSCHEDULER_NOT_STARTED;
}

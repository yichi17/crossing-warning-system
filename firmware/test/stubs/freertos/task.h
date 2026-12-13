/* task.h — 電腦端測試用替身：只提供排程器狀態（數值與 FreeRTOS-Kernel 相同） */
#ifndef TASK_STUB_H_
#define TASK_STUB_H_

#include "FreeRTOS.h"

#define taskSCHEDULER_SUSPENDED   ((BaseType_t)0)
#define taskSCHEDULER_NOT_STARTED ((BaseType_t)1)
#define taskSCHEDULER_RUNNING     ((BaseType_t)2)

BaseType_t xTaskGetSchedulerState(void);

#endif /* TASK_STUB_H_ */

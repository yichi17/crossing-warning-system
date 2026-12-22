/*
 * hw_io_fake.h — 電腦端測試用的 hw_io 替身（取代 firmware/src/hal/hw_io.c）
 *
 * 記錄每個 hw_* 被呼叫的次數與最後的參數；排程器啟動後若在未持有 mutex 時被呼叫，
 * 計入 calls_without_lock（輸出層必須在同一個臨界區內同時驅動實體與送出序列埠訊息）。
 */
#ifndef HW_IO_FAKE_H
#define HW_IO_FAKE_H

#include <stdbool.h>
#include <stdint.h>

#include "hw_io.h"

typedef struct {
    int         init_calls;
    int         gate_calls;   uint8_t gate_deg;
    int         lamp_calls;   bool    lamp_left, lamp_right;
    int         signal_calls; hw_signal_t signal;
    int         buzzer_calls; bool    buzzer_on;
    int         calls_without_lock;
} hw_fake_t;

extern hw_fake_t hw_fake;

void hw_fake_reset(void);

#endif /* HW_IO_FAKE_H */

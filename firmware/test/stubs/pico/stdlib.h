/*
 * pico/stdlib.h — 電腦端測試用替身（不是 Pico SDK）
 *
 * 只提供 firmware/src/hal/sim_link.c 用到的部分。printf 以巨集改寫成 stub_printf，
 * 讓測試能檢查送出的序列埠訊息；sim_link.c 先 include <stdio.h> 再 include 本檔，
 * 因此只有 sim_link.c 內的 printf 呼叫被改寫。控制函式見 pico_stub.h。
 */
#ifndef PICO_STDLIB_STUB_H
#define PICO_STDLIB_STUB_H

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

#include "pico_stub.h"

#define PICO_ERROR_TIMEOUT (-1)

uint64_t time_us_64(void);
int      getchar_timeout_us(uint32_t timeout_us);
int      stub_printf(const char *fmt, ...);

#define printf stub_printf

#endif /* PICO_STDLIB_STUB_H */

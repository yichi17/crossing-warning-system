/* pico_stub.c — 電腦端測試用的 Pico SDK 替身實作，說明見 pico_stub.h */
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "pico/stdlib.h"

static uint64_t    fake_time_us = 0;
static const char *input         = "";
static char        output[1024];
static size_t      output_len = 0;
static void      (*printf_hook)(void) = NULL;

void stub_set_time_us(uint64_t t) { fake_time_us = t; }
void stub_set_input(const char *s) { input = s; }
const char *stub_output(void) { return output; }
void stub_set_printf_hook(void (*hook)(void)) { printf_hook = hook; }

void stub_clear_output(void)
{
    output_len = 0;
    output[0]  = '\0';
}

uint64_t time_us_64(void) { return fake_time_us; }

int getchar_timeout_us(uint32_t timeout_us)
{
    (void)timeout_us;
    if (*input == '\0') {
        return PICO_ERROR_TIMEOUT;
    }
    return (unsigned char)*input++;
}

int stub_printf(const char *fmt, ...)
{
    if (printf_hook) {
        printf_hook();
    }
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(output + output_len, sizeof output - output_len, fmt, ap);
    va_end(ap);
    if (n > 0) {
        output_len += (size_t)n;
        if (output_len >= sizeof output) {
            output_len = sizeof output - 1; /* 緩衝區滿：截斷 */
        }
    }
    return n;
}

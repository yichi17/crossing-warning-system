/*
 * pico_stub.h — 電腦端測試用的 Pico SDK 替身控制介面
 *
 * 讓 firmware/src/hal/sim_link.c 不經修改即可在電腦上編譯與測試：
 *   - time_us_64()          回傳 stub_set_time_us() 設定的時間
 *   - getchar_timeout_us()  依序讀取 stub_set_input() 提供的字串，讀完回 PICO_ERROR_TIMEOUT
 *   - printf                寫入緩衝區，可用 stub_output() 讀出、stub_clear_output() 清除；
 *                           每次呼叫前會先呼叫 stub_set_printf_hook() 設定的函式（未設定則略過）
 *
 * 只給測試使用；真正的韌體使用 Pico SDK 的 pico/stdlib.h。
 */
#ifndef PICO_STUB_H
#define PICO_STUB_H

#include <stdint.h>

void        stub_set_time_us(uint64_t t);
void        stub_set_input(const char *s);
const char *stub_output(void);
void        stub_clear_output(void);
void        stub_set_printf_hook(void (*hook)(void)); /* 傳 NULL 取消 */

#endif /* PICO_STUB_H */

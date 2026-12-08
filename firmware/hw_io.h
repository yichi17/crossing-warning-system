/*
 * hw_io.h — 事件與指令 API：實體元件驅動（共用介面）
 *
 * 狀態：草案，待吳柏霖確認（依據：執行計畫書第四節「介面二」）
 * 實作：吳柏霖
 * 修改規則：定案後若要修改，需三人同意
 *
 * 韌體的 task 不直接呼叫這些函式，而是經由輸出層 out_*()，
 * 由輸出層同時呼叫 hw_io（實體）與 sim_link（回傳模擬器），確保兩邊一致。
 */
#ifndef CROSSING_HW_IO_H
#define CROSSING_HW_IO_H

#include <stdbool.h>

#include "events.h" /* signal_t */

void hw_io_init(void);                     /* 初始化所有腳位、PWM；開機時呼叫一次（計畫書未列，提議新增） */
void hw_gate_set(int deg);                 /* 柵欄伺服角度：0 = 升起、90 = 放下 */
void hw_lamp_set(bool left, bool right);   /* 左、右兩組警示燈是否點亮 */
void hw_signal_set(signal_t color);        /* 軌道旁號誌：SIG_GREEN、SIG_RED、SIG_OFF */
void hw_buzzer_set(bool on);               /* 警鈴開關 */

/*
 * 註冊緊急按鈕的回呼。按鈕去彈跳後，每按一次呼叫 callback 一次。
 * callback 會在中斷中執行：不得阻塞，只能投遞事件（event_post_from_isr）後返回。
 */
void hw_button_init(void (*callback)(void));

#endif /* CROSSING_HW_IO_H */

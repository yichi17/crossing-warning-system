/*
 * alarm_pattern.h — 警示燈與警鈴的輸出樣式（R1.2、R1.3）
 *
 * AlarmTask 每 LAMP_PERIOD_MS 把 phase 加一並呼叫 alarm_pattern()：
 *   - 警示開啟：phase 為偶數時左燈亮、奇數時右燈亮，兩組不同時亮；警鈴持續。
 *   - 警示關閉：燈與警鈴全關（phase 不影響結果）。
 * 純 C，可在電腦上測試（N1）。
 */
#ifndef ALARM_PATTERN_H
#define ALARM_PATTERN_H

#include <stdbool.h>
#include <stdint.h>

typedef struct {
    bool lamp_left;
    bool lamp_right;
    bool buzzer;
} alarm_output_t;

alarm_output_t alarm_pattern(bool alarm_on, uint32_t phase);

#endif /* ALARM_PATTERN_H */

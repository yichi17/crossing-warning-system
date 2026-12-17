/*
 * button_hold.h — 緊急按鈕長按偵測（R4.4）
 *
 * CrossingTask 每一圈輪詢 hw_button_is_pressed() 並呼叫 button_hold_update()；
 * 連續按住滿 BUTTON_LONG_PRESS_MS 時回傳 true 一次，放開後才會再次觸發。
 * 純 C、不含 FreeRTOS；時間一律由參數傳入。
 */
#ifndef BUTTON_HOLD_H
#define BUTTON_HOLD_H

#include <stdbool.h>
#include <stdint.h>

typedef struct {
    bool     pressed;        /* 上一次輪詢是否按著 */
    bool     fired;          /* 這次按住已經回報過 */
    uint32_t press_start_ms; /* 這次按下的時間 */
} button_hold_t;

void button_hold_reset(button_hold_t *h);

/* 輪詢一次；按住滿 BUTTON_LONG_PRESS_MS 的那一次呼叫回傳 true，其餘回傳 false */
bool button_hold_update(button_hold_t *h, bool pressed, uint32_t now_ms);

#endif /* BUTTON_HOLD_H */

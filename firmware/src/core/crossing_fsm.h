/*
 * crossing_fsm.h — 平交道狀態機（R1～R5），轉移表見 design.md 2.1
 *
 * 狀態機只負責「決定」：輸入事件與目前時間，把應執行的動作填進 fsm_actions_t；
 * 實際驅動元件由 rtos/ 的輸出層負責（R7.1）。
 * 純 C、不含 FreeRTOS；時間一律由參數傳入。
 */
#ifndef CROSSING_FSM_H
#define CROSSING_FSM_H

#include <stdbool.h>
#include <stdint.h>

#include "events.h" /* event_t */
#include "hw_io.h"  /* hw_signal_t（只用標準型別，不含 Pico SDK） */

typedef enum { ST_IDLE, ST_WARNING, ST_MONITOR, ST_EMERGENCY, ST_CROSSING, ST_FAILSAFE } fsm_state_t;

/* 列車位置：只在 EMERGENCY 中使用，按鈕觸發的緊急狀態解除時依此決定去處（R4.5） */
typedef enum { TRAIN_NONE, TRAIN_APPROACHING, TRAIN_ON_CROSSING } train_pos_t;

typedef struct {
    fsm_state_t state;
    uint32_t    warn_start_ms;       /* WARNING 開始時間 */
    bool        emergency_by_button; /* R4.2：按鈕觸發不自動解除 */
    bool        release_armed;       /* R4.4：觸發之後又按過按鈕，長按才會解除 */
    train_pos_t train_pos;           /* R4.5：進入 EMERGENCY 時依來源設定，期間依紅外線事件更新 */
} fsm_t;

/* 只有設了旗標（set_*）的輸出需要改變，其餘維持原樣 */
typedef struct {
    bool        state_changed;
    fsm_state_t new_state;
    bool        set_gate;           int      gate_deg;
    bool        set_alarm;          bool     alarm_on; /* 警示燈閃爍 + 警鈴 */
    bool        set_signal;         hw_signal_t signal;
    bool        set_obstacle_check; bool     obstacle_check_on;
} fsm_actions_t;

/* 開機時呼叫。after_watchdog_reset 為 true 時直接進入 FAILSAFE（R5.3），否則進入 IDLE；
 * out 填入初始狀態的完整輸出（所有 set_* 皆為 true）與 state_changed = true。 */
void fsm_init(fsm_t *f, bool after_watchdog_reset, fsm_actions_t *out);

/* 處理一個事件；out 先清為全 0，再填入此事件造成的動作。未列在轉移表的組合一律忽略。 */
void fsm_handle_event(fsm_t *f, const event_t *ev, uint32_t now_ms, fsm_actions_t *out);

/* 定期呼叫（CrossingTask 每一圈），處理與時間有關的轉移；out 先清為全 0。
 * WARNING 計時「達到」WARNING_DELAY_MS → MONITOR、柵欄放下、受困偵測開（R2.1）。 */
void fsm_tick(fsm_t *f, uint32_t now_ms, fsm_actions_t *out);

/* 狀態名稱，與 docs/protocol.md 的 STATE 訊息一致；不合法的值回 "UNKNOWN"。 */
const char *fsm_state_name(fsm_state_t s);

/* 事件名稱（去掉 EV_ 前綴），與 docs/protocol.md 的 EVT 訊息一致；不合法的值回 "UNKNOWN"。 */
const char *fsm_event_name(event_type_t t);

#endif /* CROSSING_FSM_H */

/*
 * obstacle_filter.h — 受困判定過濾器（R3.1、R3.3）
 *
 * 每餵一筆 ToF 距離讀值，回報受困狀態是否改變：
 *   - 未受困時，連續 OBSTACLE_CONFIRM_N 筆 mm <  OBSTACLE_THRESHOLD_MM → OBST_DETECTED
 *   - 已受困時，連續 OBSTACLE_CONFIRM_N 筆 mm >= OBSTACLE_CLEAR_MM     → OBST_CLEARED
 *   - 其餘情況（含狀態未改變）→ OBST_NONE
 * 連續計數被一筆不符合條件的讀值打斷時歸零。
 * 兩個門檻之間是遲滯區間（12/20 加入）：讀值落在區間內時維持目前的判定，
 * 車停在門檻附近時不會隨雜訊反覆受困／解除。
 *
 * 純 C、不含 FreeRTOS；不知道狀態機目前的狀態。
 * 只在受困偵測開啟時（MONITOR、EMERGENCY）呼叫，開啟時先 reset（R3.4，由 ObstacleTask 負責）。
 */
#ifndef CROSSING_OBSTACLE_FILTER_H
#define CROSSING_OBSTACLE_FILTER_H

#include <stdbool.h>
#include <stdint.h>

typedef enum { OBST_NONE, OBST_DETECTED, OBST_CLEARED } obst_result_t;

typedef struct {
    uint8_t below_cnt; /* 未受困時：連續低於門檻的筆數 */
    uint8_t above_cnt; /* 已受困時：連續大於等於解除門檻的筆數 */
    bool    present;   /* 目前是否判定為受困 */
} obstacle_filter_t;

void          obstacle_filter_reset(obstacle_filter_t *f);
obst_result_t obstacle_filter_update(obstacle_filter_t *f, uint16_t mm); /* 只在狀態改變時回傳 DETECTED/CLEARED */

#endif /* CROSSING_OBSTACLE_FILTER_H */

/* obstacle_filter.c — 受困判定過濾器（R3.1、R3.3），說明見 obstacle_filter.h */
#include "obstacle_filter.h"

#include "config.h"

void obstacle_filter_reset(obstacle_filter_t *f)
{
    f->below_cnt = 0;
    f->above_cnt = 0;
    f->present   = false;
}

obst_result_t obstacle_filter_update(obstacle_filter_t *f, uint16_t mm)
{
    const bool below = mm < OBSTACLE_THRESHOLD_MM; /* 等於門檻算沒有障礙（R3.3「大於等於」） */

    if (!f->present) {
        f->below_cnt = below ? (uint8_t)(f->below_cnt + 1) : 0;
        if (f->below_cnt >= OBSTACLE_CONFIRM_N) {
            f->below_cnt = 0; /* 狀態改變後歸零，計數不會無限增加 */
            f->present   = true;
            return OBST_DETECTED;
        }
    } else {
        f->above_cnt = below ? 0 : (uint8_t)(f->above_cnt + 1);
        if (f->above_cnt >= OBSTACLE_CONFIRM_N) {
            f->above_cnt = 0;
            f->present   = false;
            return OBST_CLEARED;
        }
    }
    return OBST_NONE;
}

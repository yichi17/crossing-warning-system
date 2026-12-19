// events.h — 事件定義（草案，需與 C：黃羿齊確認後定案）
// sim_link 與按鈕中斷把輸入轉成 event_t，交給 CrossingTask / ObstacleTask。
#ifndef EVENTS_H
#define EVENTS_H

#include <stdint.h>

typedef enum {
    EV_IR_APPROACH = 0,   // 接近光束 A：通 → 遮斷
    EV_IR_ENTRY,          // 進入光束 E：通 → 遮斷
    EV_IR_EXIT,           // 離開光束 X：遮斷 → 通（車尾通過、列車完全離開；12/19 修改）
    EV_TOF_SAMPLE,        // ToF 距離讀值，value = mm（交給 ObstacleTask）
    EV_OBSTACLE,          // ObstacleTask 判定受困
    EV_CLEAR,             // ObstacleTask 判定淨空
    EV_BUTTON,            // 緊急按鈕
    EV_FAULT,             // 感測器故障（逾時等）
    EV_BUTTON_LONG,       // 緊急按鈕按住滿 BUTTON_LONG_PRESS_MS（CrossingTask 輪詢產生；T6a，R4.4）
} event_type_t;

typedef struct {
    event_type_t type;
    uint32_t value;       // EV_TOF_SAMPLE 的距離（mm）；其他事件為 0
    uint64_t t_us;        // 事件產生時間（time_us_64），量測用
} event_t;

#endif // EVENTS_H

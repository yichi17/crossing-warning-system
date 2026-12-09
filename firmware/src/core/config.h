/*
 * config.h — 韌體參數（對應 requirements.md「參數」表）
 *
 * 純 C：只有巨集定義，core/ 與 rtos/ 共用。
 * 各任務用到參數時再加入；初始值實測後調整。
 */
#ifndef CROSSING_CONFIG_H
#define CROSSING_CONFIG_H

/* R2 柵欄角度 */
#define GATE_UP_DEG   0  /* 升起 */
#define GATE_DOWN_DEG 90 /* 放下 */

/* R3.1、R3.3 受困判定 */
#define OBSTACLE_THRESHOLD_MM 500 /* 佔位值：待戴卓彥提供模擬器的道路寬度與無車／有車時的距離後調整 */
#define OBSTACLE_CONFIRM_N    3   /* 連續幾筆讀值才確認受困／解除 */

/* R5.1 ToF 讀值逾時 */
#define TOF_TIMEOUT_MS 500 /* 距上一筆讀值「超過」此時間即逾時（剛好等於不算） */

#endif /* CROSSING_CONFIG_H */

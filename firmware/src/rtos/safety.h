/*
 * safety.h — SafetyTask 與硬體 watchdog（T12，R5.1、R5.2、R5.3），設計見 design.md 第 3 節
 *
 *   - 受監控的 task 每圈呼叫 safety_checkin()；閒置時最多等 SAFETY_CHECKIN_MS 就醒來回報。
 *   - ObstacleTask 每收到一筆 ToF 讀值呼叫 safety_tof_feed()。
 *   - SafetyTask 每 SAFETY_PERIOD_MS 檢查：ToF 逾時 → 投遞 EV_FAULT（繼續餵 watchdog）；
 *     任一 task 心跳逾時 → 送出 LOG,FATAL,heartbeat,<task> 並永久停止餵 watchdog，
 *     WATCHDOG_TIMEOUT_MS 內重新開機，開機後進入 FAILSAFE（main.c）。
 *   - watchdog 在 SafetyTask 開始執行時才啟用：排程器啟動前的初始化不受限。
 */
#ifndef SAFETY_H
#define SAFETY_H

#include <stdbool.h>

typedef enum {
    SAFETY_TASK_CROSSING,
    SAFETY_TASK_OBSTACLE,
    SAFETY_TASK_SERIAL,
    SAFETY_TASK_GATE,
    SAFETY_TASK_ALARM,
    SAFETY_TASK_COUNT
} safety_task_id_t;

#define SAFETY_CHECKIN_MS 100 /* 閒置的 task 最長等待時間（遠小於 TASK_HEARTBEAT_TIMEOUT_MS） */

void safety_start(void);                   /* 排程器啟動前呼叫一次：初始化監控並建立 SafetyTask */
void safety_checkin(safety_task_id_t id);  /* 受監控的 task 回報心跳 */
void safety_tof_feed(void);                /* 收到一筆 ToF 讀值（R5.1） */

#endif /* SAFETY_H */

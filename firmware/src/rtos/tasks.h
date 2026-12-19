/*
 * tasks.h — 平交道的主要 tasks（T11），設計見 design.md 第 3 節
 *
 *   CrossingTask（5）事件 → 狀態機 → 分派動作；每一圈 fsm_tick
 *   ObstacleTask（4）ToF 讀值 → obstacle_filter → EV_OBSTACLE／EV_CLEAR
 *   SerialTask  （4）每 SERIAL_POLL_MS 讀序列埠；每 RESEND_PERIOD_MS 定期重送
 *   GateTask    （3）朝目標角度每 GATE_STEP_MS 移動 GATE_STEP_DEG
 *   AlarmTask   （3）警示燈每 LAMP_PERIOD_MS 交替、警鈴持續
 *   以上 5 個 task 每圈向 SafetyTask 回報心跳（safety.h，T12）
 */
#ifndef TASKS_H
#define TASKS_H

#include <stdbool.h>
#include <stdint.h>

/* 排程器啟動前、out_init() 之後呼叫一次：初始化狀態機並送出初始輸出、建立佇列與 tasks、
 * 註冊 sim_link 事件出口（按鈕回呼由 CrossingTask 啟動後註冊）。
 * after_watchdog_reset 為 true 時狀態機進入 FAILSAFE，柵欄直接輸出放下的角度（R5.3）。 */
void tasks_start(bool after_watchdog_reset);

uint32_t tasks_obstacle_dropped_count(void); /* ObstacleTask 佇列滿而丟棄的讀值數 */
bool     tasks_alarm_on(void);               /* 最後一次要求的警示開關（T13：crossing/status） */

#endif /* TASKS_H */

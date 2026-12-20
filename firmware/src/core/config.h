/*
 * config.h — 韌體參數（對應 requirements.md「參數」表）
 *
 * 純 C：只有巨集定義，core/ 與 rtos/ 共用。
 * 柵欄角度以 hw_io.h 為準（實機校正只改 HW_GATE_*），此處只是別名。
 * 各任務用到參數時再加入；初始值實測後調整。
 */
#ifndef CROSSING_CONFIG_H
#define CROSSING_CONFIG_H

#include "hw_io.h" /* HW_GATE_UP_DEG、HW_GATE_DOWN_DEG（只用標準型別，不含 Pico SDK） */

/* R2.1 警示計時 */
#define WARNING_DELAY_MS 3000 /* WARNING 計時「達到」此時間即放下柵欄並進入 MONITOR */

/* R2 柵欄角度 */
#define GATE_UP_DEG   HW_GATE_UP_DEG   /* 升起 */
#define GATE_DOWN_DEG HW_GATE_DOWN_DEG /* 放下 */

/* R2.3 柵欄平順移動：每 GATE_STEP_MS 移動 GATE_STEP_DEG（0° → 90° 共 30 步，約 0.6 s） */
#define GATE_STEP_MS  20
#define GATE_STEP_DEG 3

/* R1.2 警示燈：左右兩組每 LAMP_PERIOD_MS 交替一次 */
#define LAMP_PERIOD_MS 500

/* R4.4 按鈕觸發的緊急狀態：再按一次並按住滿此時間即解除（Q1，12/17 決定） */
#define BUTTON_LONG_PRESS_MS 2000

/* R3.1、R3.3 受困判定 */
/* 依模擬器幾何掃描（12/20）：會被列車撞到的玩具車（與 y∈[-60,60] 重疊），ToF 看得到時讀值最高 277 mm；
 * 300 與 277 相距 23 mm ≈ 4.6σ（雜訊 σ = 5 mm）。原本的佔位值 500 讓離軌道近 30 cm 的車也算受困，
 * 且車停在讀值約 500 處時判定隨雜訊反覆切換（C 階段實測）。 */
#define OBSTACLE_THRESHOLD_MM 300 /* 受困：連續 N 筆 <  此值（R3.1） */
#define OBSTACLE_CLEAR_MM     320 /* 解除：連續 N 筆 >= 此值（R3.3）；比受困門檻高 4σ 的遲滯區間，避免反覆切換 */
#define OBSTACLE_CONFIRM_N    3   /* 連續幾筆讀值才確認受困／解除 */
_Static_assert(OBSTACLE_CLEAR_MM > OBSTACLE_THRESHOLD_MM, "解除門檻必須高於受困門檻（遲滯區間）");

/* R5.1 ToF 讀值逾時 */
#define TOF_TIMEOUT_MS 500 /* 距上一筆讀值「超過」此時間即逾時（剛好等於不算） */

/* R5.2 task 心跳與硬體 watchdog（T12） */
#define TASK_HEARTBEAT_TIMEOUT_MS 1000 /* 距上次心跳「超過」此時間即視為卡住（剛好等於不算） */
#define WATCHDOG_TIMEOUT_MS       2000 /* 停止餵 watchdog 後，最晚在此時間內重新開機 */
#define SAFETY_PERIOD_MS          100  /* SafetyTask 檢查 ToF 逾時與心跳的週期 */

/* R6 MQTT（T13） */
#define COMM_STATUS_PERIOD_MS 1000  /* crossing/status 發布週期（R6.2） */
#define COMM_RETRY_MIN_MS     1000  /* Wi-Fi／MQTT 連線失敗後第一次重試的等待時間 */
#define COMM_RETRY_MAX_MS     30000 /* 重試等待時間每次加倍，最多到此值 */

#endif /* CROSSING_CONFIG_H */

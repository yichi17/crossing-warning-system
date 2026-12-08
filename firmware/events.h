/*
 * events.h — 事件與指令 API：事件型別（共用介面）
 *
 * 狀態：草案，待吳柏霖、戴卓彥確認（依據：執行計畫書第四節「介面二」）
 * 修改規則：定案後若要修改，需三人同意，並同步更新 docs/protocol.md
 *
 * 本檔只使用標準 C 型別，不 include FreeRTOS 或 Pico SDK 標頭，
 * 因此狀態機（firmware/src/core/）可以在電腦上編譯與測試。
 */
#ifndef CROSSING_EVENTS_H
#define CROSSING_EVENTS_H

#include <stdbool.h>
#include <stdint.h>

/* 事件種類 */
typedef enum {
    EV_IR_APPROACH, /* 接近光束（IR,A）由通變遮斷 — sim_link 產生 */
    EV_IR_ENTRY,    /* 進入光束（IR,E）由通變遮斷 — sim_link 產生 */
    EV_IR_EXIT,     /* 離開光束（IR,X）由通變遮斷 — sim_link 產生 */
    EV_TOF_SAMPLE,  /* ToF 距離讀值（TOF,<mm>），附 tof_mm — sim_link 產生，交給 ObstacleTask 判定 */
    EV_OBSTACLE,    /* 判定有車輛受困 — ObstacleTask 產生 */
    EV_CLEAR,       /* 判定受困解除 — ObstacleTask 產生 */
    EV_BUTTON,      /* 實體緊急按鈕按下（去彈跳後） — 按鈕中斷產生 */
    EV_FAULT        /* 偵測到故障（如 ToF 讀值逾時） — SafetyTask 產生 */
} event_type_t;

/* 軌道旁號誌顏色（對應協定 SIG,<R/G/OFF>） */
typedef enum {
    SIG_GREEN, /* G */
    SIG_RED,   /* R */
    SIG_OFF    /* OFF */
} signal_t;

/* 事件 */
typedef struct {
    event_type_t type;
    uint32_t     t_us;   /* 事件產生時間（開機後微秒，約 71.6 分鐘溢位一次；待確認是否改 64 位元） */
    uint16_t     tof_mm; /* 僅 EV_TOF_SAMPLE 使用：距離（mm）；其他事件填 0 */
} event_t;

/*
 * 投遞事件到 CrossingTask 的事件佇列（所有事件共用同一個 FreeRTOS 佇列）。
 * 實作在 firmware/ 的 RTOS 層（黃羿齊提供）；介面刻意不使用 FreeRTOS 型別。
 * 回傳 true 表示已放入佇列；佇列已滿時回傳 false，事件被丟棄。
 */
bool event_post(const event_t *ev);          /* 在 task 中呼叫（例如 sim_link 的接收 task） */
bool event_post_from_isr(const event_t *ev); /* 在中斷中呼叫；不會阻塞，必要時於返回前切換 task */

#endif /* CROSSING_EVENTS_H */

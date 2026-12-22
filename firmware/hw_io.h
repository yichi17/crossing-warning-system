// hw_io.h — 平交道系統實體 I/O（共用介面）
// 狀態機與 tasks 只透過這些函式驅動實體元件，不直接碰 GPIO。
#ifndef HW_IO_H
#define HW_IO_H

#include <stdbool.h>
#include <stdint.h>

// ---- 腳位（與 docs/hardware.md 一致）----
#define HW_PIN_SERVO        2   // MG90S 訊號（PWM）
#define HW_PIN_LAMP_L1      6   // 警示燈 左 1
#define HW_PIN_LAMP_L2      7   // 警示燈 左 2
#define HW_PIN_LAMP_R1      8   // 警示燈 右 1
#define HW_PIN_LAMP_R2      9   // 警示燈 右 2
#define HW_PIN_SIG_RED      10  // 軌道旁號誌 紅
#define HW_PIN_SIG_GREEN    11  // 軌道旁號誌 綠
#define HW_PIN_BUTTON       14  // 緊急按鈕（內部上拉，按下 = LOW）
#define HW_PIN_BUZZER       15  // 經 1kΩ 接 S8050 基極

#define HW_GATE_UP_DEG      0   // 柵欄升起
#define HW_GATE_DOWN_DEG    90  // 柵欄放下
#define HW_BUTTON_DEBOUNCE_MS 50

typedef enum {
    HW_SIG_OFF = 0,
    HW_SIG_RED,
    HW_SIG_GREEN,
} hw_signal_t;

// 按鈕回呼：在「中斷」中被呼叫。
// 在 FreeRTOS 裡請只用 xQueueSendFromISR() 之類的 FromISR API，不要在裡面做耗時工作。
typedef void (*hw_button_cb_t)(void);

// 開機時呼叫一次：設定所有腳位，並讓輸出進入安全初始狀態
// （柵欄升起、警示燈滅、號誌滅、警鈴關）。
void hw_init(void);

void hw_gate_set(uint8_t deg);              // 0~180，超出範圍會被限制
void hw_lamp_set(bool left, bool right);    // 左、右兩組警示燈
void hw_signal_set(hw_signal_t color);      // 軌道旁號誌
void hw_buzzer_set(bool on);                // 有源蜂鳴器
void hw_button_init(hw_button_cb_t cb);     // 按下瞬間觸發一次（已去彈跳）
bool hw_button_is_pressed(void);            // 去彈跳後是否按著；hw_button_init() 前為 false。
                                            // 只讀取變數、不碰 GPIO，可在 task 中輪詢（長按偵測，R4.4）

#endif // HW_IO_H

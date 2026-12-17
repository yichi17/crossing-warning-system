// hw_io.c — 平交道系統實體 I/O 實作（Pico SDK）
#include "hw_io.h"

#include "pico/stdlib.h"
#include "hardware/pwm.h"
#include "hardware/clocks.h"

// 伺服：50 Hz，脈寬 500 µs = 0°，2500 µs = 180°
#define SERVO_PERIOD_US   20000
#define SERVO_MIN_US      500
#define SERVO_MAX_US      2500

static uint servo_slice;
static hw_button_cb_t button_cb = NULL;
// 按鈕去彈跳：任何邊緣都重新計時，電位穩定 BUTTON_STABLE_MS 後才判斷（12/10 接線測試後改寫）
#define BUTTON_STABLE_MS  20
static volatile alarm_id_t button_alarm = 0;     // 0 = 沒有等待中的計時器
static volatile bool button_pressed = false;     // 最後一次「穩定」的狀態

static void out_pin_init(uint pin) {
    gpio_init(pin);
    gpio_set_dir(pin, GPIO_OUT);
    gpio_put(pin, 0);
}

void hw_init(void) {
    out_pin_init(HW_PIN_LAMP_L1);
    out_pin_init(HW_PIN_LAMP_L2);
    out_pin_init(HW_PIN_LAMP_R1);
    out_pin_init(HW_PIN_LAMP_R2);
    out_pin_init(HW_PIN_SIG_RED);
    out_pin_init(HW_PIN_SIG_GREEN);
    out_pin_init(HW_PIN_BUZZER);

    // 伺服 PWM：計數頻率 1 MHz（1 tick = 1 µs）
    gpio_set_function(HW_PIN_SERVO, GPIO_FUNC_PWM);
    servo_slice = pwm_gpio_to_slice_num(HW_PIN_SERVO);
    float div = (float)clock_get_hz(clk_sys) / 1000000.0f;
    pwm_set_clkdiv(servo_slice, div);
    pwm_set_wrap(servo_slice, SERVO_PERIOD_US - 1);
    hw_gate_set(HW_GATE_UP_DEG);
    pwm_set_enabled(servo_slice, true);
}

void hw_gate_set(uint8_t deg) {
    if (deg > 180) deg = 180;
    uint32_t us = SERVO_MIN_US + (uint32_t)deg * (SERVO_MAX_US - SERVO_MIN_US) / 180;
    pwm_set_gpio_level(HW_PIN_SERVO, (uint16_t)us);
}

void hw_lamp_set(bool left, bool right) {
    gpio_put(HW_PIN_LAMP_L1, left);
    gpio_put(HW_PIN_LAMP_L2, left);
    gpio_put(HW_PIN_LAMP_R1, right);
    gpio_put(HW_PIN_LAMP_R2, right);
}

void hw_signal_set(hw_signal_t color) {
    gpio_put(HW_PIN_SIG_RED,   color == HW_SIG_RED);
    gpio_put(HW_PIN_SIG_GREEN, color == HW_SIG_GREEN);
}

void hw_buzzer_set(bool on) {
    gpio_put(HW_PIN_BUZZER, on);
}

// 計時器到時（中斷中執行）：電位已穩定 BUTTON_STABLE_MS，依目前電位更新狀態
static int64_t button_settled(alarm_id_t id, void *user_data) {
    (void)id;
    (void)user_data;
    button_alarm = 0;
    bool pressed = (gpio_get(HW_PIN_BUTTON) == 0);   // 內部上拉，按下 = LOW
    if (pressed != button_pressed) {
        button_pressed = pressed;
        if (pressed && button_cb) button_cb();       // 只有「放開 → 按下」算一次按壓
    }
    return 0;                                        // 不重複觸發
}

// GPIO 中斷：不論按下或放開、邊緣如何擠在一起，都只重新開始計時，不在這裡判斷
static void button_isr(uint gpio, uint32_t events) {
    (void)events;
    if (gpio != HW_PIN_BUTTON) return;
    if (button_alarm > 0) cancel_alarm(button_alarm);
    button_alarm = add_alarm_in_ms(BUTTON_STABLE_MS, button_settled, NULL, true);
}

void hw_button_init(hw_button_cb_t cb) {
    button_cb = cb;
    gpio_init(HW_PIN_BUTTON);
    gpio_set_dir(HW_PIN_BUTTON, GPIO_IN);
    gpio_pull_up(HW_PIN_BUTTON);
    // 注意：Pico SDK 的 GPIO 中斷回呼全晶片只有一個，
    // 若其他模組也要用 GPIO 中斷，需改成共用分派。
    // 預設為放開：上拉剛設定時立刻讀可能仍是低電位，誤判為按住會漏掉第一次按壓
    button_pressed = false;
    // 兩種邊緣都只用來重新計時，按壓與否由穩定後的電位決定
    gpio_set_irq_enabled_with_callback(HW_PIN_BUTTON, GPIO_IRQ_EDGE_FALL | GPIO_IRQ_EDGE_RISE,
                                       true, button_isr);
}

// T6a（黃羿齊 12/17 新增）：回傳 button_settled() 更新的穩定狀態，供長按偵測輪詢
bool hw_button_is_pressed(void) {
    return button_pressed;
}

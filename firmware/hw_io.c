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
static volatile uint32_t last_press_ms = 0;
static volatile uint32_t last_release_ms = 0;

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

static void button_isr(uint gpio, uint32_t events) {
    if (gpio != HW_PIN_BUTTON) return;
    uint32_t now = to_ms_since_boot(get_absolute_time());
    // 放開（上升邊緣）只記錄時間。放開瞬間的彈跳也會產生下降邊緣，
    // 且距按下常已超過 50 ms，只看「距上次按下」無法濾除（12/10 接線測試發現）
    if (events & GPIO_IRQ_EDGE_RISE) {
        last_release_ms = now;
        return;
    }
    if (!(events & GPIO_IRQ_EDGE_FALL)) return;
    if (now - last_release_ms < HW_BUTTON_DEBOUNCE_MS) return; // 剛放開：放開時的彈跳，忽略
    if (now - last_press_ms < HW_BUTTON_DEBOUNCE_MS) return;   // 剛按下：按下時的彈跳，忽略
    last_press_ms = now;
    if (button_cb) button_cb();
}

void hw_button_init(hw_button_cb_t cb) {
    button_cb = cb;
    gpio_init(HW_PIN_BUTTON);
    gpio_set_dir(HW_PIN_BUTTON, GPIO_IN);
    gpio_pull_up(HW_PIN_BUTTON);
    // 注意：Pico SDK 的 GPIO 中斷回呼全晶片只有一個，
    // 若其他模組也要用 GPIO 中斷，需改成共用分派。
    // 下降邊緣 = 按下；上升邊緣 = 放開（用來濾除放開時的彈跳）
    gpio_set_irq_enabled_with_callback(HW_PIN_BUTTON, GPIO_IRQ_EDGE_FALL | GPIO_IRQ_EDGE_RISE,
                                       true, button_isr);
}

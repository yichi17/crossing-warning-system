/* hw_io_fake.c — 電腦端測試用的 hw_io 替身實作，說明見 hw_io_fake.h */
#include "hw_io_fake.h"

#include <string.h>

#include "freertos_stub.h"

hw_fake_t hw_fake;

void hw_fake_reset(void) { memset(&hw_fake, 0, sizeof hw_fake); }

static void check_lock(void)
{
    if (stub_rtos_scheduler_running() && stub_mutex_depth() == 0) {
        hw_fake.calls_without_lock++;
    }
}

void hw_init(void)
{
    check_lock();
    hw_fake.init_calls++;
}

void hw_gate_set(uint8_t deg)
{
    check_lock();
    hw_fake.gate_calls++;
    hw_fake.gate_deg = deg;
}

void hw_lamp_set(bool left, bool right)
{
    check_lock();
    hw_fake.lamp_calls++;
    hw_fake.lamp_left  = left;
    hw_fake.lamp_right = right;
}

void hw_signal_set(hw_signal_t color)
{
    check_lock();
    hw_fake.signal_calls++;
    hw_fake.signal = color;
}

void hw_buzzer_set(bool on)
{
    check_lock();
    hw_fake.buzzer_calls++;
    hw_fake.buzzer_on = on;
}

void hw_button_init(hw_button_cb_t cb) { (void)cb; }

bool hw_button_is_pressed(void) { return false; }

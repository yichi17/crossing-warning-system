/*
 * hwtest_main.c — 接線測試韌體（T9a，產生 build/crossing_hwtest.uf2）
 *
 * 只使用 hw_io（吳柏霖交付），不含 FreeRTOS、狀態機與序列埠協定，
 * 元件沒有動作時，原因只可能是接線或 hw_io.c 本身。
 *
 * 開機後無限循環：柵欄放下／升起 → 警示燈左／右／全亮 → 號誌紅／綠 → 警鈴，
 * 每一步先從 USB 序列埠送出 LOG,HWTEST,... 說明「現在應該看到什麼」。
 * 按鈕可隨時按，每觸發一次送出 LOG,HWTEST,BUTTON,<累計次數>,<距上次觸發的 ms>，
 * 用來確認一次按壓只觸發一次（放開時的彈跳是否被當成再按一次）。
 */
#include <stdio.h>

#include "pico/stdio_usb.h"
#include "pico/stdlib.h"

#include "hw_io.h"

/* ---- 每一步停留的時間（要放慢觀察就改這裡） ---- */
#define GATE_HOLD_MS     2000
#define LAMP_HOLD_MS     1000
#define SIG_HOLD_MS      1000
#define BUZZER_ON_MS     500
#define ROUND_GAP_MS     2000
#define USB_WAIT_MS      3000 /* 開機時等待序列埠連線的上限，避免前幾行訊息丟失 */
#define POLL_SLICE_MS    10   /* 等待期間每 10 ms 檢查一次按鈕事件 */

/* ---- 按鈕事件：中斷只記錄時間，由主迴圈印出（N2：ISR 不做阻塞操作） ---- */
#define PRESS_RING_SIZE  16 /* 2 的次方 */

static volatile uint32_t press_ms[PRESS_RING_SIZE];
static volatile uint32_t press_head;    /* 只由中斷寫入 */
static uint32_t          press_tail;    /* 只由主迴圈寫入 */
static uint32_t          press_count;
static uint32_t          last_press_ms;

static void on_button(void) /* 在 GPIO 中斷中被 hw_io 呼叫 */
{
    uint32_t head = press_head;
    if (head - press_tail < PRESS_RING_SIZE) { /* 滿了就丟棄，主迴圈會補印 */
        press_ms[head % PRESS_RING_SIZE] = to_ms_since_boot(get_absolute_time());
        press_head = head + 1;
    }
}

static void drain_button_events(void)
{
    while (press_tail != press_head) {
        uint32_t t = press_ms[press_tail % PRESS_RING_SIZE];
        press_tail++;
        press_count++;
        if (press_count == 1) {
            printf("LOG,HWTEST,BUTTON,%lu,first\n", (unsigned long)press_count);
        } else {
            printf("LOG,HWTEST,BUTTON,%lu,%lu\n", (unsigned long)press_count,
                   (unsigned long)(t - last_press_ms));
        }
        last_press_ms = t;
    }
}

/* 停留 ms 毫秒，期間持續處理按鈕事件 */
static void hold(uint32_t ms)
{
    for (uint32_t waited = 0; waited < ms; waited += POLL_SLICE_MS) {
        drain_button_events();
        sleep_ms(POLL_SLICE_MS);
    }
    drain_button_events();
}

static void wait_for_usb(void)
{
    for (uint32_t waited = 0; waited < USB_WAIT_MS && !stdio_usb_connected(); waited += 100) {
        sleep_ms(100);
    }
}

int main(void)
{
    stdio_init_all();
    wait_for_usb();

    hw_init(); /* 柵欄升起、警示燈滅、號誌滅、警鈴關 */
    hw_button_init(on_button);

    printf("LOG,HWTEST,START,servo=GP%d,lamp=GP%d-%d,sig_red=GP%d,sig_green=GP%d,button=GP%d,buzzer=GP%d\n",
           HW_PIN_SERVO, HW_PIN_LAMP_L1, HW_PIN_LAMP_R2, HW_PIN_SIG_RED, HW_PIN_SIG_GREEN,
           HW_PIN_BUTTON, HW_PIN_BUZZER);
    hold(ROUND_GAP_MS);

    for (uint32_t round = 1;; round++) {
        printf("LOG,HWTEST,ROUND,%lu,start\n", (unsigned long)round);

        /* 1～2 柵欄 */
        printf("LOG,HWTEST,GATE,%d,DOWN\n", HW_GATE_DOWN_DEG);
        hw_gate_set(HW_GATE_DOWN_DEG);
        hold(GATE_HOLD_MS);
        printf("LOG,HWTEST,GATE,%d,UP\n", HW_GATE_UP_DEG);
        hw_gate_set(HW_GATE_UP_DEG);
        hold(GATE_HOLD_MS);

        /* 3～5 警示燈 */
        printf("LOG,HWTEST,LAMP,LEFT\n");
        hw_lamp_set(true, false);
        hold(LAMP_HOLD_MS);
        printf("LOG,HWTEST,LAMP,RIGHT\n");
        hw_lamp_set(false, true);
        hold(LAMP_HOLD_MS);
        printf("LOG,HWTEST,LAMP,BOTH\n");
        hw_lamp_set(true, true);
        hold(LAMP_HOLD_MS);
        hw_lamp_set(false, false);

        /* 6～7 號誌 */
        printf("LOG,HWTEST,SIG,RED\n");
        hw_signal_set(HW_SIG_RED);
        hold(SIG_HOLD_MS);
        printf("LOG,HWTEST,SIG,GREEN\n");
        hw_signal_set(HW_SIG_GREEN);
        hold(SIG_HOLD_MS);
        hw_signal_set(HW_SIG_OFF);

        /* 8 警鈴 */
        printf("LOG,HWTEST,BUZZER,ON\n");
        hw_buzzer_set(true);
        hold(BUZZER_ON_MS);
        hw_buzzer_set(false);

        /* 9 全部熄滅，休息後下一輪 */
        printf("LOG,HWTEST,ROUND,%lu,done,buttons=%lu\n", (unsigned long)round,
               (unsigned long)press_count);
        hold(ROUND_GAP_MS);
    }
}

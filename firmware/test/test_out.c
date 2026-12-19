/*
 * 輸出層 out.c 單元測試（T10，R7.1、R8.1，docs/protocol.md 第一節）
 *
 * 替身：FreeRTOS mutex 與排程器狀態（stubs/freertos/）、hw_io（stubs/hw_io_fake.c）、
 *       Pico SDK 的 printf／getchar（stubs/pico_stub.c）。
 * sim_link 使用吳柏霖交付的真實版本（firmware/sim_link.c，未修改），
 * 因此這裡檢查的是實際會送到序列埠的字串。
 */
#include <string.h>

#include "unity.h"

#include "freertos_stub.h"
#include "hw_io_fake.h"
#include "out.h"
#include "pico_stub.h"
#include "sim_link.h"

/* ---- 排程器啟動後，每一行序列埠輸出都必須在持有 mutex 時寫出 ---- */
static int prints_without_lock;

static void check_print_locked(void)
{
    if (stub_rtos_scheduler_running() && stub_mutex_depth() == 0) {
        prints_without_lock++;
    }
}

/* ---- 記錄 sim_link 交出的事件 ---- */
static event_t last_event;
static int     n_events;

static void record_sink(const event_t *ev)
{
    last_event = *ev;
    n_events++;
}

void setUp(void)
{
    stub_rtos_reset();
    hw_fake_reset();
    stub_set_time_us(0);
    stub_set_input("");
    stub_clear_output();
    stub_set_printf_hook(check_print_locked);
    prints_without_lock = 0;
    n_events            = 0;
    memset(&last_event, 0, sizeof last_event);

    sim_link_init(record_sink);
    out_init(); /* 與韌體相同：排程器啟動前呼叫 */
    stub_rtos_set_scheduler_running(true);
}

void tearDown(void)
{
    /* 每個測試結束時：鎖已釋放、沒有重複上鎖、所有輸出都在臨界區內 */
    TEST_ASSERT_EQUAL_INT_MESSAGE(0, stub_mutex_depth(), "mutex 未釋放");
    TEST_ASSERT_EQUAL_INT_MESSAGE(0, stub_mutex_errors(), "mutex 重複上鎖或未上鎖就解鎖");
    TEST_ASSERT_EQUAL_INT_MESSAGE(0, prints_without_lock, "序列埠輸出未持有 mutex");
    TEST_ASSERT_EQUAL_INT_MESSAGE(0, hw_fake.calls_without_lock, "hw_io 呼叫未持有 mutex");
    stub_set_printf_hook(NULL);
}

/* 呼叫一次 out_* 前後，mutex 應恰好上鎖、解鎖各一次 */
#define ASSERT_ONE_LOCK(call)                                                   \
    do {                                                                        \
        const int takes0 = stub_mutex_takes(), gives0 = stub_mutex_gives();     \
        call;                                                                   \
        TEST_ASSERT_EQUAL_INT_MESSAGE(1, stub_mutex_takes() - takes0, #call);   \
        TEST_ASSERT_EQUAL_INT_MESSAGE(1, stub_mutex_gives() - gives0, #call);   \
    } while (0)

/* 1. out_init：建立一把 mutex、呼叫 hw_init 一次，不送任何序列埠訊息 */
static void test_init_creates_mutex_and_inits_hw(void)
{
    TEST_ASSERT_EQUAL_INT(1, stub_mutex_created());
    TEST_ASSERT_EQUAL_INT(1, hw_fake.init_calls);
    TEST_ASSERT_EQUAL_STRING("", stub_output());
}

/* 2. R7.1：柵欄同時送往實體與模擬器 */
static void test_gate_drives_hw_and_sim(void)
{
    ASSERT_ONE_LOCK(out_gate(90));
    TEST_ASSERT_EQUAL_INT(1, hw_fake.gate_calls);
    TEST_ASSERT_EQUAL_UINT8(90, hw_fake.gate_deg);
    TEST_ASSERT_EQUAL_STRING("GATE,90\n", stub_output());
}

/* 3. R7.1：警示燈左右分別送出 */
static void test_lamp_drives_hw_and_sim(void)
{
    ASSERT_ONE_LOCK(out_lamp(true, false));
    TEST_ASSERT_EQUAL_INT(1, hw_fake.lamp_calls);
    TEST_ASSERT_TRUE(hw_fake.lamp_left);
    TEST_ASSERT_FALSE(hw_fake.lamp_right);
    TEST_ASSERT_EQUAL_STRING("LAMP,1,0\n", stub_output());
}

/* 4. R7.1：號誌三種顏色 */
static void test_signal_drives_hw_and_sim(void)
{
    ASSERT_ONE_LOCK(out_signal(HW_SIG_RED));
    TEST_ASSERT_EQUAL_INT(HW_SIG_RED, hw_fake.signal);
    out_signal(HW_SIG_GREEN);
    TEST_ASSERT_EQUAL_INT(HW_SIG_GREEN, hw_fake.signal);
    out_signal(HW_SIG_OFF);
    TEST_ASSERT_EQUAL_INT(HW_SIG_OFF, hw_fake.signal);
    TEST_ASSERT_EQUAL_INT(3, hw_fake.signal_calls);
    TEST_ASSERT_EQUAL_STRING("SIG,R\nSIG,G\nSIG,OFF\n", stub_output());
}

/* 5. 警鈴只驅動實體，協定沒有對應訊息 */
static void test_buzzer_drives_hw_only(void)
{
    ASSERT_ONE_LOCK(out_buzzer(true));
    TEST_ASSERT_EQUAL_INT(1, hw_fake.buzzer_calls);
    TEST_ASSERT_TRUE(hw_fake.buzzer_on);
    out_buzzer(false);
    TEST_ASSERT_FALSE(hw_fake.buzzer_on);
    TEST_ASSERT_EQUAL_STRING("", stub_output());
}

/* 6. R6.1：六種狀態名稱與 protocol.md 一致；STATE 沒有實體元件 */
static void test_state_sends_all_names(void)
{
    ASSERT_ONE_LOCK(out_state(ST_IDLE));
    out_state(ST_WARNING);
    out_state(ST_MONITOR);
    out_state(ST_EMERGENCY);
    out_state(ST_CROSSING);
    out_state(ST_FAILSAFE);
    TEST_ASSERT_EQUAL_STRING("STATE,IDLE\nSTATE,WARNING\nSTATE,MONITOR\n"
                             "STATE,EMERGENCY\nSTATE,CROSSING\nSTATE,FAILSAFE\n",
                             stub_output());
    TEST_ASSERT_EQUAL_INT(0, hw_fake.gate_calls + hw_fake.lamp_calls + hw_fake.signal_calls +
                                 hw_fake.buzzer_calls);
}

/* 7. R8.1：8 種事件名稱（含 T6a 的 BUTTON_LONG）與 protocol.md 一致；t_us 超過 32 位元也完整送出 */
static void test_evt_sends_protocol_names(void)
{
    ASSERT_ONE_LOCK(out_evt(EV_OBSTACLE, 4294967296123ULL));
    TEST_ASSERT_EQUAL_STRING("EVT,OBSTACLE,4294967296123\n", stub_output());

    stub_clear_output();
    out_evt(EV_IR_APPROACH, 1);
    out_evt(EV_IR_ENTRY, 2);
    out_evt(EV_IR_EXIT, 3);
    out_evt(EV_CLEAR, 4);
    out_evt(EV_BUTTON, 5);
    out_evt(EV_FAULT, 6);
    out_evt(EV_BUTTON_LONG, 7);
    TEST_ASSERT_EQUAL_STRING("EVT,IR_APPROACH,1\nEVT,IR_ENTRY,2\nEVT,IR_EXIT,3\n"
                             "EVT,CLEAR,4\nEVT,BUTTON,5\nEVT,FAULT,6\nEVT,BUTTON_LONG,7\n",
                             stub_output());
}

/* 8. protocol.md：EV_TOF_SAMPLE 每 50 ms 一筆，不送 EVT */
static void test_evt_skips_tof_sample(void)
{
    out_evt(EV_TOF_SAMPLE, 123);
    TEST_ASSERT_EQUAL_STRING("", stub_output());
}

/* 9. CLAUDE.md：除錯輸出一律以 LOG, 開頭、單獨一行 */
static void test_log_prefix_and_format(void)
{
    ASSERT_ONE_LOCK(out_log("boot %d", 3));
    TEST_ASSERT_EQUAL_STRING("LOG,boot 3\n", stub_output());
}

/* 10. 訊息內的換行不可把一筆 LOG 拆成兩行（第二行會被模擬器當成協定訊息） */
static void test_log_replaces_newlines(void)
{
    out_log("GATE\n90\r");
    TEST_ASSERT_EQUAL_STRING("LOG,GATE 90 \n", stub_output());
}

/* 11. 過長的訊息截斷，仍以 LOG, 開頭、以單一換行結尾 */
static void test_log_truncates_long_message(void)
{
    char long_msg[301];
    memset(long_msg, 'x', 300);
    long_msg[300] = '\0';
    out_log("%s", long_msg);

    const char  *o = stub_output();
    const size_t n = strlen(o);
    TEST_ASSERT_EQUAL_INT(0, strncmp(o, "LOG,x", 5));
    TEST_ASSERT_TRUE_MESSAGE(n < 300, "未截斷");
    TEST_ASSERT_EQUAL_CHAR('\n', o[n - 1]);
    TEST_ASSERT_EQUAL_PTR_MESSAGE(o + n - 1, strchr(o, '\n'), "只能有一個換行");
}

/* 12. 尚未送過 STATE 時，重送 hw_init 後的實際輸出（柵欄升起、燈滅、號誌滅），不送 STATE */
static void test_resend_after_init(void)
{
    ASSERT_ONE_LOCK(out_resend_all());
    TEST_ASSERT_EQUAL_STRING("GATE,0\nLAMP,0,0\nSIG,OFF\n", stub_output());
}

/* 13. 重送最後一次的值，四行在同一個臨界區內送出；不再呼叫 hw_io */
static void test_resend_latest_values(void)
{
    out_state(ST_MONITOR);
    out_gate(45);
    out_gate(90);
    out_lamp(false, true);
    out_signal(HW_SIG_GREEN);
    const int hw_calls_before = hw_fake.gate_calls + hw_fake.lamp_calls + hw_fake.signal_calls;
    stub_clear_output();

    ASSERT_ONE_LOCK(out_resend_all());
    TEST_ASSERT_EQUAL_STRING("STATE,MONITOR\nGATE,90\nLAMP,0,1\nSIG,G\n", stub_output());
    TEST_ASSERT_EQUAL_INT_MESSAGE(hw_calls_before,
                                  hw_fake.gate_calls + hw_fake.lamp_calls + hw_fake.signal_calls,
                                  "重送不應再驅動實體");
}

/* 14. out_serial_poll：PONG 也在臨界區內送出；解析出的事件交給事件出口 */
static void test_serial_poll_under_lock(void)
{
    stub_set_input("PING,7\nIR,A,1\n");
    ASSERT_ONE_LOCK(out_serial_poll());
    TEST_ASSERT_EQUAL_STRING("PONG,7\n", stub_output());
    TEST_ASSERT_EQUAL_INT(1, n_events);
    TEST_ASSERT_EQUAL_INT(EV_IR_APPROACH, last_event.type);
}

/* 15. 排程器啟動前（開機時的初始輸出）：不上鎖，輸出照常送出 */
static void test_before_scheduler_no_lock(void)
{
    stub_rtos_set_scheduler_running(false);
    out_state(ST_IDLE);
    out_gate(0);
    out_signal(HW_SIG_GREEN);
    out_log("boot");
    TEST_ASSERT_EQUAL_INT(0, stub_mutex_takes());
    TEST_ASSERT_EQUAL_STRING("STATE,IDLE\nGATE,0\nSIG,G\nLOG,boot\n", stub_output());
    TEST_ASSERT_EQUAL_UINT8(0, hw_fake.gate_deg);
    TEST_ASSERT_EQUAL_INT(HW_SIG_GREEN, hw_fake.signal);
}

/* 16. 再次 out_init 會清除記住的值（回到 hw_init 後的輸出） */
static void test_init_resets_remembered_values(void)
{
    out_state(ST_FAILSAFE);
    out_gate(90);
    stub_rtos_set_scheduler_running(false);
    out_init();
    stub_rtos_set_scheduler_running(true);
    stub_clear_output();
    out_resend_all();
    TEST_ASSERT_EQUAL_STRING("GATE,0\nLAMP,0,0\nSIG,OFF\n", stub_output());
}

/* 17. out_snapshot：在一個臨界區內取得最後一次的輸出值，不送出任何訊息（T13） */
static void test_snapshot_latest_values(void)
{
    out_state(ST_EMERGENCY);
    out_gate(87);
    out_lamp(true, false);
    out_signal(HW_SIG_RED);
    stub_clear_output();

    out_snapshot_t s;
    memset(&s, 0, sizeof s);
    ASSERT_ONE_LOCK(out_snapshot(&s));
    TEST_ASSERT_TRUE(s.state_known);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, s.state);
    TEST_ASSERT_EQUAL_UINT8(87, s.gate_deg);
    TEST_ASSERT_TRUE(s.lamp_left);
    TEST_ASSERT_FALSE(s.lamp_right);
    TEST_ASSERT_EQUAL_INT(HW_SIG_RED, s.signal);
    TEST_ASSERT_EQUAL_STRING("", stub_output());
}

/* 18. 尚未送過 STATE：state_known 為 false，其餘為 hw_init 後的輸出 */
static void test_snapshot_after_init(void)
{
    out_snapshot_t s;
    memset(&s, 0xA5, sizeof s);
    out_snapshot(&s);
    TEST_ASSERT_FALSE(s.state_known);
    TEST_ASSERT_EQUAL_UINT8(0, s.gate_deg);
    TEST_ASSERT_FALSE(s.lamp_left);
    TEST_ASSERT_FALSE(s.lamp_right);
    TEST_ASSERT_EQUAL_INT(HW_SIG_OFF, s.signal);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_init_creates_mutex_and_inits_hw);
    RUN_TEST(test_gate_drives_hw_and_sim);
    RUN_TEST(test_lamp_drives_hw_and_sim);
    RUN_TEST(test_signal_drives_hw_and_sim);
    RUN_TEST(test_buzzer_drives_hw_only);
    RUN_TEST(test_state_sends_all_names);
    RUN_TEST(test_evt_sends_protocol_names);
    RUN_TEST(test_evt_skips_tof_sample);
    RUN_TEST(test_log_prefix_and_format);
    RUN_TEST(test_log_replaces_newlines);
    RUN_TEST(test_log_truncates_long_message);
    RUN_TEST(test_resend_after_init);
    RUN_TEST(test_resend_latest_values);
    RUN_TEST(test_serial_poll_under_lock);
    RUN_TEST(test_before_scheduler_no_lock);
    RUN_TEST(test_init_resets_remembered_values);
    RUN_TEST(test_snapshot_latest_values);
    RUN_TEST(test_snapshot_after_init);
    return UNITY_END();
}

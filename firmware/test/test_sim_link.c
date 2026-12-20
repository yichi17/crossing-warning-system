/*
 * sim_link 單元測試（吳柏霖 12/9 交付的 firmware/sim_link.c；12/19 改為 X 光束恢復時才產生 EV_IR_EXIT）
 * 依 docs/protocol.md 第一節檢查序列埠訊息的解析與送出格式。
 * Pico SDK 由 firmware/test/stubs/ 的替身提供。
 */
#include <string.h>

#include "unity.h"

#include "pico_stub.h"
#include "sim_link.h"

/* ---- 記錄 sim_link 交出的事件 ---- */
#define MAX_EVENTS 16
static event_t events[MAX_EVENTS];
static int     n_events;

static void record_sink(const event_t *ev)
{
    if (n_events < MAX_EVENTS) {
        events[n_events] = *ev;
    }
    n_events++;
}

static void feed(const char *s)
{
    while (*s) {
        sim_link_feed_char(*s++);
    }
}

void setUp(void)
{
    n_events = 0;
    memset(events, 0, sizeof events);
    stub_set_time_us(0);
    stub_set_input("");
    stub_clear_output();
    sim_link_init(record_sink);
}

void tearDown(void) {}

/* ===== IR ===== */

/* 1. IR,A,1 → EV_IR_APPROACH，value = 0，t_us 為當下時間 */
static void test_ir_approach_blocked_emits_event(void)
{
    stub_set_time_us(1234567);
    feed("IR,A,1\n");
    TEST_ASSERT_EQUAL_INT(1, n_events);
    TEST_ASSERT_EQUAL_INT(EV_IR_APPROACH, events[0].type);
    TEST_ASSERT_EQUAL_UINT32(0, events[0].value);
    TEST_ASSERT_EQUAL_UINT64(1234567, events[0].t_us);
    TEST_ASSERT_EQUAL_UINT32(1, sim_link_rx_ok_count());
    TEST_ASSERT_EQUAL_UINT32(0, sim_link_rx_dropped_count());
}

/* 2. E、X 對應 EV_IR_ENTRY、EV_IR_EXIT（X 在恢復時產生） */
static void test_ir_entry_and_exit_map_to_events(void)
{
    feed("IR,E,1\nIR,X,1\nIR,X,0\n");
    TEST_ASSERT_EQUAL_INT(2, n_events);
    TEST_ASSERT_EQUAL_INT(EV_IR_ENTRY, events[0].type);
    TEST_ASSERT_EQUAL_INT(EV_IR_EXIT, events[1].type);
}

/* 3. 同一道光束連續遮斷只產生一次事件（A、E 只在 通 → 遮斷 時產生） */
static void test_ir_repeated_blocked_emits_once(void)
{
    feed("IR,A,1\nIR,A,1\nIR,A,1\n");
    TEST_ASSERT_EQUAL_INT(1, n_events);
    TEST_ASSERT_EQUAL_UINT32(3, sim_link_rx_ok_count());
}

/* 4. 恢復後再遮斷，再產生一次 */
static void test_ir_clear_then_blocked_emits_again(void)
{
    feed("IR,A,1\nIR,A,0\nIR,A,1\n");
    TEST_ASSERT_EQUAL_INT(2, n_events);
}

/* 5. IR,<id>,0 不產生事件，但算成功解析 */
static void test_ir_clear_alone_emits_nothing(void)
{
    feed("IR,A,0\n");
    TEST_ASSERT_EQUAL_INT(0, n_events);
    TEST_ASSERT_EQUAL_UINT32(1, sim_link_rx_ok_count());
}

/* 6. 三道光束各自記錄狀態 */
static void test_ir_beams_are_independent(void)
{
    feed("IR,A,1\nIR,E,1\nIR,X,1\nIR,X,0\n");
    TEST_ASSERT_EQUAL_INT(3, n_events);
}

/* ===== X 光束：遮斷 → 通（車尾通過、列車完全離開）才產生 EV_IR_EXIT ===== */

/* 6a. X 遮斷（車頭到達出口）不產生事件，但算成功解析 */
static void test_ir_exit_blocked_emits_nothing(void)
{
    feed("IR,X,1\n");
    TEST_ASSERT_EQUAL_INT(0, n_events);
    TEST_ASSERT_EQUAL_UINT32(1, sim_link_rx_ok_count());
}

/* 6b. X 遮斷後恢復 → 一個 EV_IR_EXIT，t_us 為恢復那一行的時間 */
static void test_ir_exit_cleared_emits_exit_at_clear_time(void)
{
    stub_set_time_us(1000);
    feed("IR,X,1\n");
    stub_set_time_us(2400000);
    feed("IR,X,0\n");
    TEST_ASSERT_EQUAL_INT(1, n_events);
    TEST_ASSERT_EQUAL_INT(EV_IR_EXIT, events[0].type);
    TEST_ASSERT_EQUAL_UINT32(0, events[0].value);
    TEST_ASSERT_EQUAL_UINT64(2400000, events[0].t_us);
}

/* 6c. 沒有先遮斷就收到 X 恢復（開機、重新連線）不產生事件 */
static void test_ir_exit_clear_without_block_emits_nothing(void)
{
    feed("IR,X,0\nIR,X,0\n");
    TEST_ASSERT_EQUAL_INT(0, n_events);
    TEST_ASSERT_EQUAL_UINT32(2, sim_link_rx_ok_count());
}

/* 6d. 重複遮斷（重新連線時模擬器重送）只在恢復時產生一次 */
static void test_ir_exit_repeated_block_then_clear_emits_once(void)
{
    feed("IR,X,1\nIR,X,1\nIR,X,0\n");
    TEST_ASSERT_EQUAL_INT(1, n_events);
}

/* 6e. 兩列車各自離開 → 兩次 */
static void test_ir_exit_two_trains_emit_twice(void)
{
    feed("IR,X,1\nIR,X,0\nIR,X,1\nIR,X,0\n");
    TEST_ASSERT_EQUAL_INT(2, n_events);
    TEST_ASSERT_EQUAL_INT(EV_IR_EXIT, events[1].type);
}

/* 6f. E 不受影響：遮斷時產生、恢復時不產生 */
static void test_ir_entry_still_fires_on_block_only(void)
{
    feed("IR,E,1\n");
    TEST_ASSERT_EQUAL_INT(1, n_events);
    TEST_ASSERT_EQUAL_INT(EV_IR_ENTRY, events[0].type);
    feed("IR,E,0\n");
    TEST_ASSERT_EQUAL_INT(1, n_events);
}

/* ===== TOF ===== */

/* 7. TOF,<mm> → EV_TOF_SAMPLE，value = 距離 */
static void test_tof_emits_sample_with_distance(void)
{
    stub_set_time_us(5000);
    feed("TOF,850\n");
    TEST_ASSERT_EQUAL_INT(1, n_events);
    TEST_ASSERT_EQUAL_INT(EV_TOF_SAMPLE, events[0].type);
    TEST_ASSERT_EQUAL_UINT32(850, events[0].value);
    TEST_ASSERT_EQUAL_UINT64(5000, events[0].t_us);
}

/* 8. 距離範圍邊界：0 與 65535 接受，65536 丟棄 */
static void test_tof_range_boundaries(void)
{
    feed("TOF,0\nTOF,65535\nTOF,65536\n");
    TEST_ASSERT_EQUAL_INT(2, n_events);
    TEST_ASSERT_EQUAL_UINT32(0, events[0].value);
    TEST_ASSERT_EQUAL_UINT32(65535, events[1].value);
    TEST_ASSERT_EQUAL_UINT32(1, sim_link_rx_dropped_count());
}

/* ===== PING ===== */

/* 9. PING,<seq> 直接回覆 PONG,<seq>，不產生事件 */
static void test_ping_replies_pong_without_event(void)
{
    feed("PING,12\n");
    TEST_ASSERT_EQUAL_STRING("PONG,12\n", stub_output());
    TEST_ASSERT_EQUAL_INT(0, n_events);
}

/* ===== 行格式 ===== */

/* 10. 容許 \r\n 行尾 */
static void test_crlf_accepted(void)
{
    feed("TOF,850\r\n");
    TEST_ASSERT_EQUAL_INT(1, n_events);
    TEST_ASSERT_EQUAL_UINT32(850, events[0].value);
}

/* 11. 格式錯誤的訊息一律丟棄：不產生事件、不送出任何訊息、丟棄計數加一 */
static void test_malformed_lines_dropped(void)
{
    const char *bad[] = {
        "IR,B,1",      /* 未知的光束 */
        "IR,A,2",      /* 狀態只能 0/1 */
        "IR,A",        /* 欄位不足 */
        "IR,A,1,0",    /* 欄位過多 */
        "IR,AE,1",     /* id 只能一個字元 */
        "TOF,",        /* 空數字 */
        "TOF,-1",      /* 負號 */
        "TOF,12a",     /* 非數字 */
        "TOF,850 ",    /* 含空白 */
        "PING,",       /* 空序號 */
        "PING,x",      /* 非數字 */
        "XYZ,1",       /* 未知訊息 */
        "ir,a,1",      /* 大小寫不同 */
        "TOF,1,2,3,4", /* 超過 4 個欄位 */
        ",",           /* 只有逗號 */
    };
    const unsigned n = sizeof bad / sizeof bad[0];
    for (unsigned i = 0; i < n; i++) {
        feed(bad[i]);
        feed("\n");
        TEST_ASSERT_EQUAL_INT_MESSAGE(0, n_events, bad[i]);
        TEST_ASSERT_EQUAL_UINT32_MESSAGE(i + 1, sim_link_rx_dropped_count(), bad[i]);
    }
    TEST_ASSERT_EQUAL_STRING("", stub_output());
    TEST_ASSERT_EQUAL_UINT32(0, sim_link_rx_ok_count());
}

/* 12. 空行忽略：不算成功也不算丟棄 */
static void test_empty_line_ignored(void)
{
    feed("\n\r\n");
    TEST_ASSERT_EQUAL_UINT32(0, sim_link_rx_ok_count());
    TEST_ASSERT_EQUAL_UINT32(0, sim_link_rx_dropped_count());
}

/* 13. 剛好 48 字元（LINE_MAX）的行可以正常解析 */
static void test_line_at_max_length_parsed(void)
{
    /* "TOF," + 41 個 0 + "850" = 48 字元 */
    const char *line = "TOF,00000000000000000000000000000000000000000850";
    TEST_ASSERT_EQUAL_size_t(48, strlen(line));
    feed(line);
    feed("\n");
    TEST_ASSERT_EQUAL_INT(1, n_events);
    TEST_ASSERT_EQUAL_UINT32(850, events[0].value);
}

/* 14. 超過 48 字元的行整行丟棄，下一行恢復正常 */
static void test_overlong_line_dropped_then_recovers(void)
{
    /* "TOF," + 42 個 0 + "850" = 49 字元 */
    const char *line = "TOF,000000000000000000000000000000000000000000850";
    TEST_ASSERT_EQUAL_size_t(49, strlen(line));
    feed(line);
    feed("\nTOF,1\n");
    TEST_ASSERT_EQUAL_INT(1, n_events);
    TEST_ASSERT_EQUAL_UINT32(1, events[0].value);
    TEST_ASSERT_EQUAL_UINT32(1, sim_link_rx_dropped_count());
}

/* ===== poll ===== */

/* 15. sim_link_poll 讀完目前所有可用字元 */
static void test_poll_reads_all_available_input(void)
{
    stub_set_input("IR,A,1\nTOF,900\n");
    sim_link_poll();
    TEST_ASSERT_EQUAL_INT(2, n_events);
    TEST_ASSERT_EQUAL_INT(EV_IR_APPROACH, events[0].type);
    TEST_ASSERT_EQUAL_INT(EV_TOF_SAMPLE, events[1].type);
}

/* 16. 一行分兩次到達：第二次 poll 才完成 */
static void test_poll_partial_line_completes_later(void)
{
    stub_set_input("TOF,9");
    sim_link_poll();
    TEST_ASSERT_EQUAL_INT(0, n_events);
    stub_set_input("00\n");
    sim_link_poll();
    TEST_ASSERT_EQUAL_INT(1, n_events);
    TEST_ASSERT_EQUAL_UINT32(900, events[0].value);
}

/* ===== 送出格式 ===== */

/* 17. Pico → 模擬器的訊息格式與 protocol.md 一致 */
static void test_send_message_formats(void)
{
    sim_link_send_state("WARNING");
    sim_link_send_gate(90);
    sim_link_send_lamp(true, false);
    sim_link_send_signal(HW_SIG_RED);
    sim_link_send_signal(HW_SIG_GREEN);
    sim_link_send_signal(HW_SIG_OFF);
    sim_link_send_evt("OBSTACLE", 5000000000ULL); /* 超過 32 位元 */
    TEST_ASSERT_EQUAL_STRING("STATE,WARNING\n"
                             "GATE,90\n"
                             "LAMP,1,0\n"
                             "SIG,R\n"
                             "SIG,G\n"
                             "SIG,OFF\n"
                             "EVT,OBSTACLE,5000000000\n",
                             stub_output());
}

/* ===== 初始化 ===== */

/* 18. 沒有註冊事件出口時不當機 */
static void test_null_sink_does_not_crash(void)
{
    sim_link_init(NULL);
    feed("IR,A,1\nTOF,850\n");
    TEST_ASSERT_EQUAL_INT(0, n_events);
    TEST_ASSERT_EQUAL_UINT32(2, sim_link_rx_ok_count());
}

/* 19. init 會重設光束狀態與計數 */
static void test_init_resets_beams_and_counters(void)
{
    feed("IR,A,1\nXYZ\n");
    sim_link_init(record_sink);
    TEST_ASSERT_EQUAL_UINT32(0, sim_link_rx_ok_count());
    TEST_ASSERT_EQUAL_UINT32(0, sim_link_rx_dropped_count());
    feed("IR,A,1\n"); /* 光束狀態已重設為「通」，應再產生事件 */
    TEST_ASSERT_EQUAL_INT(2, n_events);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_ir_approach_blocked_emits_event);
    RUN_TEST(test_ir_entry_and_exit_map_to_events);
    RUN_TEST(test_ir_repeated_blocked_emits_once);
    RUN_TEST(test_ir_clear_then_blocked_emits_again);
    RUN_TEST(test_ir_clear_alone_emits_nothing);
    RUN_TEST(test_ir_beams_are_independent);
    RUN_TEST(test_ir_exit_blocked_emits_nothing);
    RUN_TEST(test_ir_exit_cleared_emits_exit_at_clear_time);
    RUN_TEST(test_ir_exit_clear_without_block_emits_nothing);
    RUN_TEST(test_ir_exit_repeated_block_then_clear_emits_once);
    RUN_TEST(test_ir_exit_two_trains_emit_twice);
    RUN_TEST(test_ir_entry_still_fires_on_block_only);
    RUN_TEST(test_tof_emits_sample_with_distance);
    RUN_TEST(test_tof_range_boundaries);
    RUN_TEST(test_ping_replies_pong_without_event);
    RUN_TEST(test_crlf_accepted);
    RUN_TEST(test_malformed_lines_dropped);
    RUN_TEST(test_empty_line_ignored);
    RUN_TEST(test_line_at_max_length_parsed);
    RUN_TEST(test_overlong_line_dropped_then_recovers);
    RUN_TEST(test_poll_reads_all_available_input);
    RUN_TEST(test_poll_partial_line_completes_later);
    RUN_TEST(test_send_message_formats);
    RUN_TEST(test_null_sink_does_not_crash);
    RUN_TEST(test_init_resets_beams_and_counters);
    return UNITY_END();
}

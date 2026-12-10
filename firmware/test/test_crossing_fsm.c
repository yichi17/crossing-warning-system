/* crossing_fsm 單元測試 — T3：骨架、IDLE → WARNING（R1.1）、watchdog 重開機進入 FAILSAFE（R5.3） */
#include "unity.h"

#include "config.h"
#include "crossing_fsm.h"

static fsm_t         f;
static fsm_actions_t out;

static event_t ev(event_type_t type)
{
    event_t e = {type, 0, 0};
    return e;
}

/* 把 out 的所有旗標設成 true，模擬呼叫端傳入「上一次留下的值」 */
static void fill_out_with_stale_values(void)
{
    out.state_changed      = true;
    out.new_state          = ST_EMERGENCY;
    out.set_gate           = true;
    out.gate_deg           = 45;
    out.set_alarm          = true;
    out.alarm_on           = true;
    out.set_signal         = true;
    out.signal             = HW_SIG_RED;
    out.set_obstacle_check = true;
    out.obstacle_check_on  = true;
}

static void assert_no_actions(void)
{
    TEST_ASSERT_FALSE_MESSAGE(out.state_changed, "state_changed 應為 false");
    TEST_ASSERT_FALSE_MESSAGE(out.set_gate, "set_gate 應為 false");
    TEST_ASSERT_FALSE_MESSAGE(out.set_alarm, "set_alarm 應為 false");
    TEST_ASSERT_FALSE_MESSAGE(out.set_signal, "set_signal 應為 false");
    TEST_ASSERT_FALSE_MESSAGE(out.set_obstacle_check, "set_obstacle_check 應為 false");
}

void setUp(void)
{
    fsm_actions_t init_out;
    fsm_init(&f, false, &init_out);
    fill_out_with_stale_values();
}

void tearDown(void) {}

/* 1. 一般開機進入 IDLE */
static void test_init_normal_enters_idle(void)
{
    fsm_init(&f, false, &out);
    TEST_ASSERT_EQUAL_INT(ST_IDLE, f.state);
    TEST_ASSERT_FALSE(f.emergency_by_button);
}

/* 2. 一般開機的完整初始輸出：柵欄升起、警示關、號誌綠、受困偵測關 */
static void test_init_normal_outputs(void)
{
    fsm_init(&f, false, &out);
    TEST_ASSERT_TRUE(out.state_changed);
    TEST_ASSERT_EQUAL_INT(ST_IDLE, out.new_state);
    TEST_ASSERT_TRUE(out.set_gate);
    TEST_ASSERT_EQUAL_INT(GATE_UP_DEG, out.gate_deg);
    TEST_ASSERT_TRUE(out.set_alarm);
    TEST_ASSERT_FALSE(out.alarm_on);
    TEST_ASSERT_TRUE(out.set_signal);
    TEST_ASSERT_EQUAL_INT(HW_SIG_GREEN, out.signal);
    TEST_ASSERT_TRUE(out.set_obstacle_check);
    TEST_ASSERT_FALSE(out.obstacle_check_on);
}

/* 3. watchdog 重開機直接進入 FAILSAFE，輸出：柵欄放下、警示開、號誌紅、受困偵測關（R5.3） */
static void test_init_after_watchdog_enters_failsafe(void)
{
    fsm_init(&f, true, &out);
    TEST_ASSERT_EQUAL_INT(ST_FAILSAFE, f.state);
    TEST_ASSERT_FALSE(f.emergency_by_button);
    TEST_ASSERT_TRUE(out.state_changed);
    TEST_ASSERT_EQUAL_INT(ST_FAILSAFE, out.new_state);
    TEST_ASSERT_TRUE(out.set_gate);
    TEST_ASSERT_EQUAL_INT(GATE_DOWN_DEG, out.gate_deg);
    TEST_ASSERT_TRUE(out.set_alarm);
    TEST_ASSERT_TRUE(out.alarm_on);
    TEST_ASSERT_TRUE(out.set_signal);
    TEST_ASSERT_EQUAL_INT(HW_SIG_RED, out.signal);
    TEST_ASSERT_TRUE(out.set_obstacle_check);
    TEST_ASSERT_FALSE(out.obstacle_check_on);
}

/* 4. IDLE + EV_IR_APPROACH → WARNING，只開警示（R1.1） */
static void test_idle_approach_enters_warning(void)
{
    event_t e = ev(EV_IR_APPROACH);
    fsm_handle_event(&f, &e, 1000, &out);
    TEST_ASSERT_EQUAL_INT(ST_WARNING, f.state);
    TEST_ASSERT_TRUE(out.state_changed);
    TEST_ASSERT_EQUAL_INT(ST_WARNING, out.new_state);
    TEST_ASSERT_TRUE(out.set_alarm);
    TEST_ASSERT_TRUE(out.alarm_on);
    TEST_ASSERT_FALSE(out.set_gate);           /* 柵欄 3 秒後才放下（T4） */
    TEST_ASSERT_FALSE(out.set_signal);
    TEST_ASSERT_FALSE(out.set_obstacle_check);
}

/* 5. 進入 WARNING 時記錄 warn_start_ms */
static void test_idle_approach_records_warn_start(void)
{
    event_t e = ev(EV_IR_APPROACH);
    fsm_handle_event(&f, &e, 12345, &out);
    TEST_ASSERT_EQUAL_UINT32(12345, f.warn_start_ms);
}

/* 6. WARNING 再收到 EV_IR_APPROACH：忽略，不重設 warn_start_ms */
static void test_warning_ignores_repeated_approach(void)
{
    event_t e = ev(EV_IR_APPROACH);
    fsm_handle_event(&f, &e, 1000, &out);
    fill_out_with_stale_values();
    fsm_handle_event(&f, &e, 2500, &out);
    TEST_ASSERT_EQUAL_INT(ST_WARNING, f.state);
    TEST_ASSERT_EQUAL_UINT32(1000, f.warn_start_ms);
    assert_no_actions();
}

/* 7. IDLE 忽略轉移表未列出的事件（EV_BUTTON、EV_FAULT 屬 T6，不在此測） */
static void test_idle_ignores_unlisted_events(void)
{
    const event_type_t ignored[] = {EV_IR_ENTRY, EV_IR_EXIT, EV_OBSTACLE, EV_CLEAR, EV_TOF_SAMPLE};
    for (unsigned i = 0; i < sizeof ignored / sizeof ignored[0]; i++) {
        event_t e = ev(ignored[i]);
        fill_out_with_stale_values();
        fsm_handle_event(&f, &e, 1000, &out);
        TEST_ASSERT_EQUAL_INT_MESSAGE(ST_IDLE, f.state, "IDLE 不應轉移");
        assert_no_actions();
    }
}

/* 8. handle_event 先清除 out 中上一次留下的值 */
static void test_handle_event_clears_stale_out(void)
{
    event_t e = ev(EV_CLEAR); /* IDLE 會忽略的事件 */
    fill_out_with_stale_values();
    fsm_handle_event(&f, &e, 0, &out);
    assert_no_actions();
}

/* 9. watchdog 重開機後的 FAILSAFE 收到 EV_IR_APPROACH 仍為 FAILSAFE（R5.4 部分，T6 補完整） */
static void test_failsafe_ignores_approach(void)
{
    fsm_actions_t init_out;
    fsm_init(&f, true, &init_out);
    event_t e = ev(EV_IR_APPROACH);
    fill_out_with_stale_values();
    fsm_handle_event(&f, &e, 1000, &out);
    TEST_ASSERT_EQUAL_INT(ST_FAILSAFE, f.state);
    assert_no_actions();
}

/* 10. 狀態名稱與 docs/protocol.md 的 STATE 訊息一致 */
static void test_state_names_match_protocol(void)
{
    TEST_ASSERT_EQUAL_STRING("IDLE", fsm_state_name(ST_IDLE));
    TEST_ASSERT_EQUAL_STRING("WARNING", fsm_state_name(ST_WARNING));
    TEST_ASSERT_EQUAL_STRING("MONITOR", fsm_state_name(ST_MONITOR));
    TEST_ASSERT_EQUAL_STRING("EMERGENCY", fsm_state_name(ST_EMERGENCY));
    TEST_ASSERT_EQUAL_STRING("CROSSING", fsm_state_name(ST_CROSSING));
    TEST_ASSERT_EQUAL_STRING("FAILSAFE", fsm_state_name(ST_FAILSAFE));
}

/* 11. 不合法的狀態值回 "UNKNOWN"，不回 NULL */
static void test_state_name_invalid_is_unknown(void)
{
    const char *name = fsm_state_name((fsm_state_t)99);
    TEST_ASSERT_NOT_NULL(name);
    TEST_ASSERT_EQUAL_STRING("UNKNOWN", name);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_init_normal_enters_idle);
    RUN_TEST(test_init_normal_outputs);
    RUN_TEST(test_init_after_watchdog_enters_failsafe);
    RUN_TEST(test_idle_approach_enters_warning);
    RUN_TEST(test_idle_approach_records_warn_start);
    RUN_TEST(test_warning_ignores_repeated_approach);
    RUN_TEST(test_idle_ignores_unlisted_events);
    RUN_TEST(test_handle_event_clears_stale_out);
    RUN_TEST(test_failsafe_ignores_approach);
    RUN_TEST(test_state_names_match_protocol);
    RUN_TEST(test_state_name_invalid_is_unknown);
    return UNITY_END();
}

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

/* 7. IDLE 忽略轉移表未列出的事件（EV_BUTTON、EV_FAULT 會轉移，見 T6 測試） */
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

/* 9. watchdog 重開機後的 FAILSAFE 收到 EV_IR_APPROACH 仍為 FAILSAFE（R5.4；全部事件見 T6-9） */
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

/* ===== T4：警示計時 WARNING → MONITOR（R2.1） ===== */

#define D ((uint32_t)WARNING_DELAY_MS)

/* 在 start_ms 進入 WARNING */
static void enter_warning(uint32_t start_ms)
{
    event_t e = ev(EV_IR_APPROACH);
    fsm_handle_event(&f, &e, start_ms, &out);
    TEST_ASSERT_EQUAL_INT(ST_WARNING, f.state);
    fill_out_with_stale_values();
}

static void assert_entered_monitor(void)
{
    TEST_ASSERT_EQUAL_INT(ST_MONITOR, f.state);
    TEST_ASSERT_TRUE(out.state_changed);
    TEST_ASSERT_EQUAL_INT(ST_MONITOR, out.new_state);
    TEST_ASSERT_TRUE(out.set_gate);
    TEST_ASSERT_EQUAL_INT(GATE_DOWN_DEG, out.gate_deg);
    TEST_ASSERT_TRUE(out.set_obstacle_check);
    TEST_ASSERT_TRUE(out.obstacle_check_on);
    TEST_ASSERT_FALSE_MESSAGE(out.set_alarm, "警示已開，不應再設定");
    TEST_ASSERT_FALSE_MESSAGE(out.set_signal, "號誌不應改變");
}

/* T4-1. 時間未到不轉移 */
static void test_tick_before_delay_stays_warning(void)
{
    enter_warning(1000);
    fsm_tick(&f, 1000 + D - 1, &out);
    TEST_ASSERT_EQUAL_INT(ST_WARNING, f.state);
    assert_no_actions();
}

/* T4-2. 邊界：剛好達到 WARNING_DELAY_MS 即轉移，柵欄放下、受困偵測開 */
static void test_tick_at_delay_enters_monitor(void)
{
    enter_warning(1000);
    fsm_tick(&f, 1000 + D, &out);
    assert_entered_monitor();
}

/* T4-3. tick 晚到仍會轉移 */
static void test_late_tick_still_enters_monitor(void)
{
    enter_warning(1000);
    fsm_tick(&f, 1000 + D + 500, &out);
    assert_entered_monitor();
}

/* T4-4. 進入 MONITOR 後再 tick，不重複下令 */
static void test_tick_in_monitor_does_nothing(void)
{
    enter_warning(1000);
    fsm_tick(&f, 1000 + D, &out);
    fill_out_with_stale_values();
    fsm_tick(&f, 1000 + D + 20, &out);
    TEST_ASSERT_EQUAL_INT(ST_MONITOR, f.state);
    assert_no_actions();
}

/* T4-5. 每 20 ms tick 一次：只轉移一次，且發生在第一個達到 DELAY 的 tick */
static void test_periodic_ticks_transition_once(void)
{
    const uint32_t start = 1000;
    int            transitions = 0;
    uint32_t       at = 0;
    enter_warning(start);
    for (uint32_t t = start; t <= start + D + 200; t += 20) {
        fsm_tick(&f, t, &out);
        if (out.state_changed) {
            transitions++;
            at = t;
        }
    }
    TEST_ASSERT_EQUAL_INT(1, transitions);
    TEST_ASSERT_EQUAL_UINT32(start + D, at); /* D 為 20 的倍數，剛好落在某個 tick */
}

/* T4-6. IDLE 時 tick 沒有任何動作 */
static void test_tick_in_idle_does_nothing(void)
{
    fsm_tick(&f, 1000000, &out);
    TEST_ASSERT_EQUAL_INT(ST_IDLE, f.state);
    assert_no_actions();
}

/* T4-7. FAILSAFE 時 tick 沒有任何動作 */
static void test_tick_in_failsafe_does_nothing(void)
{
    fsm_actions_t init_out;
    fsm_init(&f, true, &init_out);
    fsm_tick(&f, 1000000, &out);
    TEST_ASSERT_EQUAL_INT(ST_FAILSAFE, f.state);
    assert_no_actions();
}

/* T4-8. tick 先清除 out 中上一次留下的值 */
static void test_tick_clears_stale_out(void)
{
    fsm_tick(&f, 0, &out); /* IDLE，不會轉移 */
    assert_no_actions();
}

/* T4-9. uint32_t 溢位：跨過歸零仍正確 */
static void test_tick_wraparound(void)
{
    const uint32_t start = 0xFFFFFFFFu - 999u; /* 歸零前 1000 ms */
    enter_warning(start);
    fsm_tick(&f, start + D - 1, &out);
    TEST_ASSERT_EQUAL_INT(ST_WARNING, f.state);
    fsm_tick(&f, start + D, &out);
    assert_entered_monitor();
}

/* T4-10. now 早於 warn_start_ms：不轉移（不提早放下柵欄） */
static void test_tick_with_earlier_now_stays_warning(void)
{
    enter_warning(5000);
    fsm_tick(&f, 4990, &out);
    TEST_ASSERT_EQUAL_INT(ST_WARNING, f.state);
    assert_no_actions();
}

/* T4-11. 與 T3 結合：WARNING 期間重複的 EV_IR_APPROACH 不延後柵欄放下 */
static void test_repeated_approach_does_not_delay_gate(void)
{
    enter_warning(1000);
    event_t e = ev(EV_IR_APPROACH);
    fsm_handle_event(&f, &e, 2500, &out);
    fsm_tick(&f, 1000 + D, &out);
    assert_entered_monitor();
}

/* ===== T5：主要轉移（R2.2、R2.4、R3.2、R3.3、R3.5、R3.6） ===== */

/* 處理一個事件；處理前先把 out 填上舊值，確認 out 只反映這次的動作 */
static void send(event_type_t type)
{
    event_t e = ev(type);
    fill_out_with_stale_values();
    fsm_handle_event(&f, &e, 5000, &out);
}

/* 以事件與 tick 走到指定狀態（不直接改 f.state） */
static void reach_monitor(void)
{
    fsm_actions_t init_out;
    fsm_init(&f, false, &init_out);
    enter_warning(1000);
    fsm_tick(&f, 1000 + D, &out);
    TEST_ASSERT_EQUAL_INT(ST_MONITOR, f.state);
}

static void reach_emergency(void)
{
    reach_monitor();
    send(EV_OBSTACLE);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
}

static void reach_crossing(void)
{
    reach_monitor();
    send(EV_IR_ENTRY);
    TEST_ASSERT_EQUAL_INT(ST_CROSSING, f.state);
}

static void assert_state_changed_to(fsm_state_t s)
{
    TEST_ASSERT_EQUAL_INT(s, f.state);
    TEST_ASSERT_TRUE(out.state_changed);
    TEST_ASSERT_EQUAL_INT(s, out.new_state);
}

/* T5-1. MONITOR + EV_OBSTACLE → EMERGENCY：只設號誌紅，受困偵測維持開啟（R3.2） */
static void test_monitor_obstacle_enters_emergency(void)
{
    reach_monitor();
    send(EV_OBSTACLE);
    assert_state_changed_to(ST_EMERGENCY);
    TEST_ASSERT_TRUE(out.set_signal);
    TEST_ASSERT_EQUAL_INT(HW_SIG_RED, out.signal);
    TEST_ASSERT_FALSE(out.set_gate);
    TEST_ASSERT_FALSE(out.set_alarm);
    TEST_ASSERT_FALSE_MESSAGE(out.set_obstacle_check, "EMERGENCY 期間受困偵測須維持開啟（R3.1）");
    TEST_ASSERT_FALSE(f.emergency_by_button);
}

/* T5-2. MONITOR + EV_IR_ENTRY → CROSSING：只關受困偵測（R3.5） */
static void test_monitor_entry_enters_crossing(void)
{
    reach_monitor();
    send(EV_IR_ENTRY);
    assert_state_changed_to(ST_CROSSING);
    TEST_ASSERT_TRUE(out.set_obstacle_check);
    TEST_ASSERT_FALSE(out.obstacle_check_on);
    TEST_ASSERT_FALSE(out.set_gate);
    TEST_ASSERT_FALSE(out.set_alarm);
    TEST_ASSERT_FALSE(out.set_signal);
}

/* T5-3. EMERGENCY（受困觸發）+ EV_CLEAR → MONITOR：只設號誌綠（R3.3） */
static void test_emergency_clear_returns_to_monitor(void)
{
    reach_emergency();
    send(EV_CLEAR);
    assert_state_changed_to(ST_MONITOR);
    TEST_ASSERT_TRUE(out.set_signal);
    TEST_ASSERT_EQUAL_INT(HW_SIG_GREEN, out.signal);
    TEST_ASSERT_FALSE(out.set_gate);
    TEST_ASSERT_FALSE(out.set_alarm);
    TEST_ASSERT_FALSE(out.set_obstacle_check);
}

/* T5-4. 按鈕觸發的 EMERGENCY 不因 EV_CLEAR 解除（R4.2；按鈕事件本身屬 T6） */
static void test_button_emergency_ignores_clear(void)
{
    reach_emergency();
    f.emergency_by_button = true;
    send(EV_CLEAR);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    assert_no_actions();
}

/* T5-5. CROSSING + EV_IR_EXIT → IDLE：柵欄升起、警示關、號誌綠（R2.2） */
static void test_crossing_exit_returns_to_idle(void)
{
    reach_crossing();
    send(EV_IR_EXIT);
    assert_state_changed_to(ST_IDLE);
    TEST_ASSERT_TRUE(out.set_gate);
    TEST_ASSERT_EQUAL_INT(GATE_UP_DEG, out.gate_deg);
    TEST_ASSERT_TRUE(out.set_alarm);
    TEST_ASSERT_FALSE(out.alarm_on);
    TEST_ASSERT_TRUE(out.set_signal);
    TEST_ASSERT_EQUAL_INT(HW_SIG_GREEN, out.signal);
    TEST_ASSERT_FALSE(out.set_obstacle_check);
}

/* T5-6. Q5：WARNING + EV_IR_ENTRY → CROSSING，柵欄立即放下；之後 tick 不再轉移（R2.4） */
static void test_warning_entry_enters_crossing(void)
{
    enter_warning(1000);
    send(EV_IR_ENTRY);
    assert_state_changed_to(ST_CROSSING);
    TEST_ASSERT_TRUE(out.set_gate);
    TEST_ASSERT_EQUAL_INT(GATE_DOWN_DEG, out.gate_deg);
    TEST_ASSERT_FALSE(out.set_alarm);          /* 警示已在 WARNING 開啟 */
    TEST_ASSERT_FALSE(out.set_signal);
    TEST_ASSERT_FALSE_MESSAGE(out.obstacle_check_on, "受困偵測不可開啟");

    fill_out_with_stale_values();
    fsm_tick(&f, 1000 + D + 100, &out);        /* 超過警示時間也不會轉到 MONITOR */
    TEST_ASSERT_EQUAL_INT(ST_CROSSING, f.state);
    assert_no_actions();
}

/* T5-7. Q2：EMERGENCY + EV_IR_ENTRY → CROSSING：柵欄放下、警示開、受困偵測關、號誌維持紅（R3.6） */
static void test_emergency_entry_enters_crossing(void)
{
    reach_emergency();
    f.emergency_by_button = true; /* 按鈕觸發的緊急狀態也隨列車進入而結束 */
    send(EV_IR_ENTRY);
    assert_state_changed_to(ST_CROSSING);
    TEST_ASSERT_TRUE(out.set_gate);
    TEST_ASSERT_EQUAL_INT(GATE_DOWN_DEG, out.gate_deg);
    TEST_ASSERT_TRUE(out.set_alarm);
    TEST_ASSERT_TRUE(out.alarm_on);
    TEST_ASSERT_TRUE(out.set_obstacle_check);
    TEST_ASSERT_FALSE(out.obstacle_check_on);
    TEST_ASSERT_FALSE_MESSAGE(out.set_signal, "號誌須維持紅燈直到列車離開");
    TEST_ASSERT_FALSE(f.emergency_by_button);
}

/* T5-8. Q2 路徑之後列車離開：號誌轉回綠燈（R2.2） */
static void test_exit_after_emergency_entry_restores_green(void)
{
    reach_emergency();
    send(EV_IR_ENTRY);
    send(EV_IR_EXIT);
    assert_state_changed_to(ST_IDLE);
    TEST_ASSERT_TRUE(out.set_signal);
    TEST_ASSERT_EQUAL_INT(HW_SIG_GREEN, out.signal);
}

/* T5-9. MONITOR／EMERGENCY／CROSSING 忽略轉移表未列出的事件（EV_BUTTON、EV_FAULT 會轉移，見 T6 測試） */
static void test_unlisted_events_ignored_in_main_states(void)
{
    const struct {
        void (*reach)(void);
        fsm_state_t  state;
        event_type_t events[5];
        int          n;
    } cases[] = {
        {reach_monitor, ST_MONITOR, {EV_IR_APPROACH, EV_IR_EXIT, EV_CLEAR, EV_TOF_SAMPLE}, 4},
        {reach_emergency, ST_EMERGENCY, {EV_IR_APPROACH, EV_IR_EXIT, EV_OBSTACLE, EV_TOF_SAMPLE}, 4},
        {reach_crossing, ST_CROSSING, {EV_IR_APPROACH, EV_IR_ENTRY, EV_OBSTACLE, EV_CLEAR, EV_TOF_SAMPLE}, 5},
    };
    for (unsigned c = 0; c < sizeof cases / sizeof cases[0]; c++) {
        for (int i = 0; i < cases[c].n; i++) {
            cases[c].reach();
            send(cases[c].events[i]);
            TEST_ASSERT_EQUAL_INT_MESSAGE(cases[c].state, f.state, fsm_state_name(cases[c].state));
            assert_no_actions();
        }
    }
}

/* 依序執行事件／tick，並檢查每一步後的狀態 */
typedef struct {
    bool         is_tick;
    event_type_t type;
    uint32_t     t;
    fsm_state_t  expect;
} step_t;

static void run_steps(const step_t *steps, int n)
{
    for (int i = 0; i < n; i++) {
        if (steps[i].is_tick) {
            fsm_tick(&f, steps[i].t, &out);
        } else {
            event_t e = ev(steps[i].type);
            fsm_handle_event(&f, &e, steps[i].t, &out);
        }
        TEST_ASSERT_EQUAL_INT_MESSAGE(steps[i].expect, f.state, fsm_state_name(steps[i].expect));
    }
}

/* T5-10. Demo 1 正常通過：IDLE → WARNING → MONITOR → CROSSING → IDLE */
static void test_scenario_normal_pass(void)
{
    const step_t steps[] = {
        {false, EV_IR_APPROACH, 1000, ST_WARNING},
        {true, 0, 1000 + D - 1, ST_WARNING},
        {true, 0, 1000 + D, ST_MONITOR},
        {false, EV_TOF_SAMPLE, 4100, ST_MONITOR},
        {false, EV_IR_ENTRY, 6000, ST_CROSSING},
        {false, EV_IR_EXIT, 9000, ST_IDLE},
    };
    run_steps(steps, (int)(sizeof steps / sizeof steps[0]));
}

/* T5-11. Demo 2 車輛受困：… MONITOR → EMERGENCY → MONITOR → CROSSING → IDLE */
static void test_scenario_vehicle_trapped(void)
{
    const step_t trapped[] = {
        {false, EV_IR_APPROACH, 1000, ST_WARNING},
        {true, 0, 1000 + D, ST_MONITOR},
        {false, EV_OBSTACLE, 4500, ST_EMERGENCY},
        {true, 0, 6000, ST_EMERGENCY},
        {false, EV_CLEAR, 8000, ST_MONITOR},
        {false, EV_IR_ENTRY, 9000, ST_CROSSING},
        {false, EV_IR_EXIT, 12000, ST_IDLE},
    };
    run_steps(trapped, (int)(sizeof trapped / sizeof trapped[0]));
}

/* ===== T6：緊急按鈕（R4.1～R4.3）與故障（R5.1、R5.4） ===== */

static void reach_idle(void)
{
    fsm_actions_t init_out;
    fsm_init(&f, false, &init_out);
    fill_out_with_stale_values();
}

static void reach_warning(void)
{
    reach_idle();
    enter_warning(1000);
}

static void reach_button_emergency(void)
{
    reach_idle();
    send(EV_BUTTON);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    TEST_ASSERT_TRUE(f.emergency_by_button);
}

static void reach_failsafe_by_watchdog(void)
{
    fsm_actions_t init_out;
    fsm_init(&f, true, &init_out);
    fill_out_with_stale_values();
}

static void reach_failsafe_by_fault(void)
{
    reach_monitor();
    send(EV_FAULT);
    TEST_ASSERT_EQUAL_INT(ST_FAILSAFE, f.state);
}

/* R4.1：按鈕觸發的 EMERGENCY 輸出一律為柵欄放下、警示開、號誌紅；受困偵測不變 */
static void assert_button_emergency_outputs(void)
{
    assert_state_changed_to(ST_EMERGENCY);
    TEST_ASSERT_TRUE(f.emergency_by_button);
    TEST_ASSERT_TRUE(out.set_gate);
    TEST_ASSERT_EQUAL_INT(GATE_DOWN_DEG, out.gate_deg);
    TEST_ASSERT_TRUE(out.set_alarm);
    TEST_ASSERT_TRUE(out.alarm_on);
    TEST_ASSERT_TRUE(out.set_signal);
    TEST_ASSERT_EQUAL_INT(HW_SIG_RED, out.signal);
    TEST_ASSERT_FALSE_MESSAGE(out.set_obstacle_check, "按鈕觸發不改變受困偵測");
}

/* R5.1：進入 FAILSAFE 時四項輸出全部重新下令 */
static void assert_failsafe_outputs(void)
{
    assert_state_changed_to(ST_FAILSAFE);
    TEST_ASSERT_TRUE(out.set_gate);
    TEST_ASSERT_EQUAL_INT(GATE_DOWN_DEG, out.gate_deg);
    TEST_ASSERT_TRUE(out.set_alarm);
    TEST_ASSERT_TRUE(out.alarm_on);
    TEST_ASSERT_TRUE(out.set_signal);
    TEST_ASSERT_EQUAL_INT(HW_SIG_RED, out.signal);
    TEST_ASSERT_TRUE(out.set_obstacle_check);
    TEST_ASSERT_FALSE(out.obstacle_check_on);
}

/* T6-1. IDLE + EV_BUTTON → EMERGENCY（R4.1） */
static void test_idle_button_enters_emergency(void)
{
    reach_idle();
    send(EV_BUTTON);
    assert_button_emergency_outputs();
}

/* T6-2. WARNING + EV_BUTTON → EMERGENCY，柵欄立即放下；之後 tick 超過警示時間也不轉移（R4.1） */
static void test_warning_button_enters_emergency(void)
{
    reach_warning();
    send(EV_BUTTON);
    assert_button_emergency_outputs();

    fill_out_with_stale_values();
    fsm_tick(&f, 1000 + D + 100, &out);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    assert_no_actions();
}

/* T6-3. MONITOR + EV_BUTTON → EMERGENCY；受困偵測維持開啟（不下令關閉）（R4.1） */
static void test_monitor_button_enters_emergency(void)
{
    reach_monitor();
    send(EV_BUTTON);
    assert_button_emergency_outputs();
}

/* T6-4. CROSSING + EV_BUTTON → EMERGENCY（R4.1） */
static void test_crossing_button_enters_emergency(void)
{
    reach_crossing();
    send(EV_BUTTON);
    assert_button_emergency_outputs();
}

/* T6-5. 受困觸發的 EMERGENCY + EV_BUTTON → 只標記為按鈕觸發，之後 EV_CLEAR 不解除（R4.3、R4.2） */
static void test_obstacle_emergency_button_marks_by_button(void)
{
    reach_emergency();
    TEST_ASSERT_FALSE(f.emergency_by_button);
    send(EV_BUTTON);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    TEST_ASSERT_TRUE(f.emergency_by_button);
    assert_no_actions();

    send(EV_CLEAR);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    assert_no_actions();
}

/* T6-6. 按鈕觸發的 EMERGENCY 再按一次：什麼都不做（R4.3） */
static void test_button_emergency_repeated_button_no_action(void)
{
    reach_button_emergency();
    send(EV_BUTTON);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    TEST_ASSERT_TRUE(f.emergency_by_button);
    assert_no_actions();
}

/* T6-7. 以真正的按鈕事件進入 EMERGENCY，列車進入 → CROSSING，旗標清除（R3.6） */
static void test_button_emergency_entry_enters_crossing(void)
{
    reach_button_emergency();
    send(EV_IR_ENTRY);
    assert_state_changed_to(ST_CROSSING);
    TEST_ASSERT_FALSE(f.emergency_by_button);
    TEST_ASSERT_FALSE_MESSAGE(out.set_signal, "號誌須維持紅燈直到列車離開");
}

/* T6-8. 五種非 FAILSAFE 狀態收到 EV_FAULT → FAILSAFE，四項輸出全部重新下令（R5.1） */
static void test_fault_enters_failsafe_from_every_state(void)
{
    void (*const reach[])(void) = {reach_idle, reach_warning, reach_monitor, reach_emergency,
                                   reach_button_emergency, reach_crossing};
    for (unsigned i = 0; i < sizeof reach / sizeof reach[0]; i++) {
        reach[i]();
        const fsm_state_t from = f.state;
        send(EV_FAULT);
        TEST_ASSERT_EQUAL_INT_MESSAGE(ST_FAILSAFE, f.state, fsm_state_name(from));
        assert_failsafe_outputs();
    }
}

/* T6-9. FAILSAFE 忽略全部 9 種事件（watchdog 重開機與執行中故障兩種進入方式）（R5.4） */
static void test_failsafe_ignores_all_events(void)
{
    void (*const reach[])(void) = {reach_failsafe_by_watchdog, reach_failsafe_by_fault};
    const event_type_t all[] = {EV_IR_APPROACH, EV_IR_ENTRY, EV_IR_EXIT, EV_TOF_SAMPLE,
                                EV_OBSTACLE,    EV_CLEAR,    EV_BUTTON,  EV_FAULT,
                                EV_BUTTON_LONG};
    for (unsigned r = 0; r < sizeof reach / sizeof reach[0]; r++) {
        reach[r]();
        for (unsigned i = 0; i < sizeof all / sizeof all[0]; i++) {
            send(all[i]);
            TEST_ASSERT_EQUAL_INT(ST_FAILSAFE, f.state);
            assert_no_actions();
        }
        TEST_ASSERT_FALSE(f.emergency_by_button);
    }
}

/* T6-10. WARNING 中故障進入 FAILSAFE，之後 tick 超過警示時間仍為 FAILSAFE（R5.4） */
static void test_fault_in_warning_then_tick_stays_failsafe(void)
{
    reach_warning();
    send(EV_FAULT);
    TEST_ASSERT_EQUAL_INT(ST_FAILSAFE, f.state);
    fill_out_with_stale_values();
    fsm_tick(&f, 1000 + D + 100, &out);
    TEST_ASSERT_EQUAL_INT(ST_FAILSAFE, f.state);
    assert_no_actions();
}

/* ===== T6a：按鈕觸發的緊急狀態以長按解除（R4.4、R4.5；Q1 於 12/17 決定） ===== */

/* 再按一次按鈕（R4.3：不輸出動作），再送出長按事件 */
static void release_by_long_press(void)
{
    send(EV_BUTTON);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    assert_no_actions();
    send(EV_BUTTON_LONG);
}

/* R4.5：解除時四項輸出全部重新下令，號誌一律綠；去處依列車位置 */
static void assert_released_to(fsm_state_t s)
{
    assert_state_changed_to(s);
    TEST_ASSERT_FALSE(f.emergency_by_button);
    TEST_ASSERT_TRUE(out.set_gate);
    TEST_ASSERT_TRUE(out.set_alarm);
    TEST_ASSERT_TRUE(out.set_signal);
    TEST_ASSERT_EQUAL_INT(HW_SIG_GREEN, out.signal);
    TEST_ASSERT_TRUE(out.set_obstacle_check);
    switch (s) {
    case ST_IDLE: /* 沒有列車：柵欄升起、警示關、受困偵測關 */
        TEST_ASSERT_EQUAL_INT(GATE_UP_DEG, out.gate_deg);
        TEST_ASSERT_FALSE(out.alarm_on);
        TEST_ASSERT_FALSE(out.obstacle_check_on);
        break;
    case ST_MONITOR: /* 列車接近中：柵欄放下、警示開、受困偵測開（重新計數） */
        TEST_ASSERT_EQUAL_INT(GATE_DOWN_DEG, out.gate_deg);
        TEST_ASSERT_TRUE(out.alarm_on);
        TEST_ASSERT_TRUE(out.obstacle_check_on);
        break;
    case ST_CROSSING: /* 列車在平交道上：柵欄放下、警示開、受困偵測關 */
        TEST_ASSERT_EQUAL_INT(GATE_DOWN_DEG, out.gate_deg);
        TEST_ASSERT_TRUE(out.alarm_on);
        TEST_ASSERT_FALSE(out.obstacle_check_on);
        break;
    default:
        TEST_FAIL_MESSAGE("解除後只會進入 IDLE、MONITOR 或 CROSSING");
    }
}

/* T6a-1. 觸發緊急的那次按壓按住滿 2 秒：不解除、不輸出動作（R4.4） */
static void test_triggering_press_long_does_not_release(void)
{
    reach_button_emergency();
    send(EV_BUTTON_LONG);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    TEST_ASSERT_TRUE(f.emergency_by_button);
    assert_no_actions();
}

/* T6a-2. IDLE 按下（沒有列車）→ 再按一次並長按 → IDLE：柵欄升起、警示關、號誌綠（R4.5） */
static void test_release_from_idle_returns_to_idle(void)
{
    reach_button_emergency();
    release_by_long_press();
    assert_released_to(ST_IDLE);
}

/* T6a-3. WARNING 按下（列車接近中）→ 解除 → MONITOR；之後列車進入、離開回到 IDLE（R4.5） */
static void test_release_from_warning_goes_to_monitor(void)
{
    reach_warning();
    send(EV_BUTTON);
    release_by_long_press();
    assert_released_to(ST_MONITOR);
    send(EV_IR_ENTRY);
    TEST_ASSERT_EQUAL_INT(ST_CROSSING, f.state);
    send(EV_IR_EXIT);
    TEST_ASSERT_EQUAL_INT(ST_IDLE, f.state);
}

/* T6a-4. MONITOR 按下（列車接近中）→ 解除 → MONITOR（R4.5） */
static void test_release_from_monitor_goes_to_monitor(void)
{
    reach_monitor();
    send(EV_BUTTON);
    release_by_long_press();
    assert_released_to(ST_MONITOR);
}

/* T6a-5. CROSSING 按下、列車尚未離開 → 解除 → CROSSING；列車離開後回到 IDLE（R4.5） */
static void test_release_from_crossing_goes_to_crossing(void)
{
    reach_crossing();
    send(EV_BUTTON);
    release_by_long_press();
    assert_released_to(ST_CROSSING);
    send(EV_IR_EXIT);
    assert_state_changed_to(ST_IDLE);
    TEST_ASSERT_EQUAL_INT(GATE_UP_DEG, out.gate_deg);
}

/* T6a-6. IDLE 按下後列車才接近：EMERGENCY 中的 EV_IR_APPROACH 不輸出動作，但解除時改去 MONITOR（R4.5） */
static void test_approach_during_emergency_changes_release_target(void)
{
    reach_button_emergency();
    send(EV_IR_APPROACH);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    assert_no_actions();
    release_by_long_press();
    assert_released_to(ST_MONITOR);
}

/* T6a-7. 受困觸發的 EMERGENCY：第一次按壓只標記（R4.3），它的長按不解除；
 * 再按一次並長按 → MONITOR，受困偵測重新開啟（車仍在時會再次判定受困） */
static void test_obstacle_emergency_needs_second_press(void)
{
    reach_emergency();
    send(EV_BUTTON);
    send(EV_BUTTON_LONG);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    assert_no_actions();
    release_by_long_press();
    assert_released_to(ST_MONITOR);
}

/* T6a-8. 受困觸發的 EMERGENCY 直接收到長按事件：忽略；之前某次按鈕緊急留下的就緒狀態不沿用 */
static void test_obstacle_emergency_ignores_long_press(void)
{
    reach_button_emergency();
    send(EV_BUTTON); /* 就緒 */
    send(EV_IR_ENTRY); /* R3.6 離開 EMERGENCY */
    send(EV_IR_EXIT);
    TEST_ASSERT_EQUAL_INT(ST_IDLE, f.state);
    enter_warning(40000);
    fsm_tick(&f, 40000 + D, &out);
    send(EV_OBSTACLE);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    send(EV_BUTTON_LONG);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    assert_no_actions();
}

/* T6a-9. 經 R3.6 離開後再由按鈕進入 EMERGENCY：就緒狀態已清除，觸發的那次長按不解除 */
static void test_armed_cleared_after_entry(void)
{
    reach_button_emergency();
    send(EV_BUTTON); /* 就緒 */
    send(EV_IR_ENTRY);
    send(EV_IR_EXIT);
    TEST_ASSERT_EQUAL_INT(ST_IDLE, f.state);
    send(EV_BUTTON);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    send(EV_BUTTON_LONG);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    assert_no_actions();
}

/* T6a-10. 解除後再按下按鈕：重新進入 EMERGENCY，觸發的那次長按不解除 */
static void test_armed_cleared_after_release(void)
{
    reach_button_emergency();
    release_by_long_press();
    TEST_ASSERT_EQUAL_INT(ST_IDLE, f.state);
    send(EV_BUTTON);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    send(EV_BUTTON_LONG);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    assert_no_actions();
}

/* T6a-11. 非 EMERGENCY 狀態忽略長按事件（FAILSAFE 見 T6-9） */
static void test_long_press_ignored_outside_emergency(void)
{
    void (*const reach[])(void) = {reach_idle, reach_warning, reach_monitor, reach_crossing};
    for (unsigned i = 0; i < sizeof reach / sizeof reach[0]; i++) {
        reach[i]();
        const fsm_state_t from = f.state;
        send(EV_BUTTON_LONG);
        TEST_ASSERT_EQUAL_INT_MESSAGE(from, f.state, fsm_state_name(from));
        assert_no_actions();
    }
}

/* T6-11. Demo 3 緊急按鈕：IDLE → WARNING → 按鈕 → EMERGENCY。列車停下不進入平交道時，
 * EV_CLEAR、tick、觸發緊急的那次按壓長按都不會解除；再按一次並長按 → MONITOR（列車接近中），
 * 列車進入、離開後回到 IDLE（T6a 改寫：Q1 決定前停在 EMERGENCY） */
static void test_scenario_emergency_button(void)
{
    const step_t steps[] = {
        {false, EV_IR_APPROACH, 1000, ST_WARNING},
        {false, EV_BUTTON, 2000, ST_EMERGENCY},
        {true, 0, 1000 + D + 1000, ST_EMERGENCY},
        {false, EV_CLEAR, 6000, ST_EMERGENCY},
        {false, EV_BUTTON_LONG, 6500, ST_EMERGENCY},
        {false, EV_BUTTON, 20000, ST_EMERGENCY},
        {false, EV_BUTTON_LONG, 22000, ST_MONITOR},
        {false, EV_IR_ENTRY, 25000, ST_CROSSING},
        {false, EV_IR_EXIT, 28000, ST_IDLE},
    };
    run_steps(steps, (int)(sizeof steps / sizeof steps[0]));
}

/* T6-12. CROSSING 中按下按鈕 → EMERGENCY；列車離開的 EV_IR_EXIT 不解除、不輸出動作，
 * 但記錄列車已離開，長按解除後回到 IDLE、柵欄升起（T6a 改寫：Q1 決定前柵欄永遠不升起） */
static void test_button_in_crossing_exit_then_release_to_idle(void)
{
    reach_crossing();
    send(EV_BUTTON);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    send(EV_IR_EXIT);
    TEST_ASSERT_EQUAL_INT(ST_EMERGENCY, f.state);
    assert_no_actions();
    release_by_long_press();
    assert_released_to(ST_IDLE);
}

/* T6-13. Demo 4 感測器故障：… MONITOR → EV_FAULT → FAILSAFE，之後列車與按鈕事件全部被忽略 */
static void test_scenario_sensor_fault(void)
{
    const step_t steps[] = {
        {false, EV_IR_APPROACH, 1000, ST_WARNING},
        {true, 0, 1000 + D, ST_MONITOR},
        {false, EV_FAULT, 4500, ST_FAILSAFE},
        {false, EV_IR_ENTRY, 6000, ST_FAILSAFE},
        {false, EV_IR_EXIT, 9000, ST_FAILSAFE},
        {false, EV_BUTTON, 9500, ST_FAILSAFE},
        {true, 0, 20000, ST_FAILSAFE},
    };
    run_steps(steps, (int)(sizeof steps / sizeof steps[0]));
}

/* ===== T10：事件名稱（輸出層的 EVT 訊息使用） ===== */

/* T10-1. 9 種事件名稱為去掉 EV_ 前綴，與 docs/protocol.md 的 EVT 一致；不合法的值回 UNKNOWN */
static void test_event_names_match_protocol(void)
{
    TEST_ASSERT_EQUAL_STRING("IR_APPROACH", fsm_event_name(EV_IR_APPROACH));
    TEST_ASSERT_EQUAL_STRING("IR_ENTRY", fsm_event_name(EV_IR_ENTRY));
    TEST_ASSERT_EQUAL_STRING("IR_EXIT", fsm_event_name(EV_IR_EXIT));
    TEST_ASSERT_EQUAL_STRING("TOF_SAMPLE", fsm_event_name(EV_TOF_SAMPLE));
    TEST_ASSERT_EQUAL_STRING("OBSTACLE", fsm_event_name(EV_OBSTACLE));
    TEST_ASSERT_EQUAL_STRING("CLEAR", fsm_event_name(EV_CLEAR));
    TEST_ASSERT_EQUAL_STRING("BUTTON", fsm_event_name(EV_BUTTON));
    TEST_ASSERT_EQUAL_STRING("FAULT", fsm_event_name(EV_FAULT));
    TEST_ASSERT_EQUAL_STRING("BUTTON_LONG", fsm_event_name(EV_BUTTON_LONG)); /* T6a */
    TEST_ASSERT_EQUAL_STRING("UNKNOWN", fsm_event_name((event_type_t)99));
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
    /* T4 */
    RUN_TEST(test_tick_before_delay_stays_warning);
    RUN_TEST(test_tick_at_delay_enters_monitor);
    RUN_TEST(test_late_tick_still_enters_monitor);
    RUN_TEST(test_tick_in_monitor_does_nothing);
    RUN_TEST(test_periodic_ticks_transition_once);
    RUN_TEST(test_tick_in_idle_does_nothing);
    RUN_TEST(test_tick_in_failsafe_does_nothing);
    RUN_TEST(test_tick_clears_stale_out);
    RUN_TEST(test_tick_wraparound);
    RUN_TEST(test_tick_with_earlier_now_stays_warning);
    RUN_TEST(test_repeated_approach_does_not_delay_gate);
    /* T5 */
    RUN_TEST(test_monitor_obstacle_enters_emergency);
    RUN_TEST(test_monitor_entry_enters_crossing);
    RUN_TEST(test_emergency_clear_returns_to_monitor);
    RUN_TEST(test_button_emergency_ignores_clear);
    RUN_TEST(test_crossing_exit_returns_to_idle);
    RUN_TEST(test_warning_entry_enters_crossing);
    RUN_TEST(test_emergency_entry_enters_crossing);
    RUN_TEST(test_exit_after_emergency_entry_restores_green);
    RUN_TEST(test_unlisted_events_ignored_in_main_states);
    RUN_TEST(test_scenario_normal_pass);
    RUN_TEST(test_scenario_vehicle_trapped);
    /* T6 */
    RUN_TEST(test_idle_button_enters_emergency);
    RUN_TEST(test_warning_button_enters_emergency);
    RUN_TEST(test_monitor_button_enters_emergency);
    RUN_TEST(test_crossing_button_enters_emergency);
    RUN_TEST(test_obstacle_emergency_button_marks_by_button);
    RUN_TEST(test_button_emergency_repeated_button_no_action);
    RUN_TEST(test_button_emergency_entry_enters_crossing);
    RUN_TEST(test_fault_enters_failsafe_from_every_state);
    RUN_TEST(test_failsafe_ignores_all_events);
    RUN_TEST(test_fault_in_warning_then_tick_stays_failsafe);
    RUN_TEST(test_scenario_emergency_button);
    RUN_TEST(test_button_in_crossing_exit_then_release_to_idle);
    RUN_TEST(test_scenario_sensor_fault);
    /* T6a */
    RUN_TEST(test_triggering_press_long_does_not_release);
    RUN_TEST(test_release_from_idle_returns_to_idle);
    RUN_TEST(test_release_from_warning_goes_to_monitor);
    RUN_TEST(test_release_from_monitor_goes_to_monitor);
    RUN_TEST(test_release_from_crossing_goes_to_crossing);
    RUN_TEST(test_approach_during_emergency_changes_release_target);
    RUN_TEST(test_obstacle_emergency_needs_second_press);
    RUN_TEST(test_obstacle_emergency_ignores_long_press);
    RUN_TEST(test_armed_cleared_after_entry);
    RUN_TEST(test_armed_cleared_after_release);
    RUN_TEST(test_long_press_ignored_outside_emergency);
    /* T10 */
    RUN_TEST(test_event_names_match_protocol);
    return UNITY_END();
}

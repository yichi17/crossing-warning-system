/* mqtt_format 單元測試 — T13：crossing/event、crossing/status 的 JSON（R6.1、R6.2，docs/protocol.md 第二節） */
#include <string.h>

#include "unity.h"

#include "crossing_fsm.h"
#include "mqtt_format.h"

static char buf[256];

void setUp(void) { memset(buf, 'x', sizeof buf); }
void tearDown(void) {}

/* 1. 事件：type 為事件名稱、state 為處理後的狀態、t_ms 為 t_us / 1000（捨去） */
static void test_event_exact(void)
{
    TEST_ASSERT_TRUE(mqtt_format_event(buf, sizeof buf, EV_OBSTACLE, ST_EMERGENCY, 123456789ULL));
    TEST_ASSERT_EQUAL_STRING("{\"type\":\"OBSTACLE\",\"state\":\"EMERGENCY\",\"t_ms\":123456}", buf);
}

/* 2. 每個事件的 type 都與序列埠 EVT 的名稱相同 */
static void test_event_names_match_evt(void)
{
    for (int t = EV_IR_APPROACH; t <= EV_BUTTON_LONG; t++) {
        char want[64];
        strcpy(want, "{\"type\":\"");
        strcat(want, fsm_event_name((event_type_t)t));
        strcat(want, "\",\"state\":\"IDLE\",\"t_ms\":0}");
        TEST_ASSERT_TRUE(mqtt_format_event(buf, sizeof buf, (event_type_t)t, ST_IDLE, 999));
        TEST_ASSERT_EQUAL_STRING(want, buf);
    }
}

/* 3. 每個狀態的 state 都與序列埠 STATE 的名稱相同 */
static void test_state_names_match_state(void)
{
    for (int s = ST_IDLE; s <= ST_FAILSAFE; s++) {
        char want[64];
        strcpy(want, "{\"type\":\"TIMER\",\"state\":\"");
        strcat(want, fsm_state_name((fsm_state_t)s));
        strcat(want, "\",\"t_ms\":5}");
        TEST_ASSERT_TRUE(mqtt_format_timer(buf, sizeof buf, (fsm_state_t)s, 5000));
        TEST_ASSERT_EQUAL_STRING(want, buf);
    }
}

/* 4. 計時轉移：type 為 TIMER */
static void test_timer_exact(void)
{
    TEST_ASSERT_TRUE(mqtt_format_timer(buf, sizeof buf, ST_MONITOR, 7012345ULL));
    TEST_ASSERT_EQUAL_STRING("{\"type\":\"TIMER\",\"state\":\"MONITOR\",\"t_ms\":7012}", buf);
}

/* 5. 開機：type 為 BOOT，多一個 boot 欄位 */
static void test_boot_exact(void)
{
    TEST_ASSERT_TRUE(mqtt_format_boot(buf, sizeof buf, ST_IDLE, 3500000ULL, false));
    TEST_ASSERT_EQUAL_STRING("{\"type\":\"BOOT\",\"state\":\"IDLE\",\"t_ms\":3500,\"boot\":\"normal\"}", buf);
    TEST_ASSERT_TRUE(mqtt_format_boot(buf, sizeof buf, ST_FAILSAFE, 4000000ULL, true));
    TEST_ASSERT_EQUAL_STRING("{\"type\":\"BOOT\",\"state\":\"FAILSAFE\",\"t_ms\":4000,\"boot\":\"watchdog\"}", buf);
}

/* 6. 狀態：全部欄位 */
static void test_status_exact(void)
{
    const mqtt_status_t s = {ST_MONITOR, 90, HW_SIG_RED, true, 12345678ULL, false, 0};
    TEST_ASSERT_TRUE(mqtt_format_status(buf, sizeof buf, &s));
    TEST_ASSERT_EQUAL_STRING("{\"type\":\"STATUS\",\"state\":\"MONITOR\",\"gate\":90,\"signal\":\"R\",\"alarm\":1,"
                             "\"t_ms\":12345,\"boot\":\"normal\",\"dropped\":0}", buf);
}

/* 7. 狀態：號誌綠／滅、警示關、watchdog 開機、丟棄數 */
static void test_status_variants(void)
{
    mqtt_status_t s = {ST_IDLE, 0, HW_SIG_GREEN, false, 1000ULL, true, 4294967295u};
    TEST_ASSERT_TRUE(mqtt_format_status(buf, sizeof buf, &s));
    TEST_ASSERT_EQUAL_STRING("{\"type\":\"STATUS\",\"state\":\"IDLE\",\"gate\":0,\"signal\":\"G\",\"alarm\":0,"
                             "\"t_ms\":1,\"boot\":\"watchdog\",\"dropped\":4294967295}", buf);
    s.signal = HW_SIG_OFF;
    TEST_ASSERT_TRUE(mqtt_format_status(buf, sizeof buf, &s));
    TEST_ASSERT_NOT_NULL(strstr(buf, "\"signal\":\"OFF\""));
}

/* 8. t_ms 超過 32 位元（開機約 49.7 天後）仍正確 */
static void test_t_ms_64bit(void)
{
    TEST_ASSERT_TRUE(mqtt_format_event(buf, sizeof buf, EV_IR_EXIT, ST_IDLE, 5000000000000ULL));
    TEST_ASSERT_EQUAL_STRING("{\"type\":\"IR_EXIT\",\"state\":\"IDLE\",\"t_ms\":5000000000}", buf);
}

/* 9. 緩衝區剛好放得下（含 '\0'）為 true；少一個位元組為 false 且為空字串 */
static void test_buffer_boundary(void)
{
    const char *want = "{\"type\":\"CLEAR\",\"state\":\"MONITOR\",\"t_ms\":42}";
    const size_t n = strlen(want) + 1;
    TEST_ASSERT_TRUE(mqtt_format_event(buf, n, EV_CLEAR, ST_MONITOR, 42000));
    TEST_ASSERT_EQUAL_STRING(want, buf);
    memset(buf, 'x', sizeof buf);
    TEST_ASSERT_FALSE(mqtt_format_event(buf, n - 1, EV_CLEAR, ST_MONITOR, 42000));
    TEST_ASSERT_EQUAL_STRING("", buf);

    const mqtt_status_t s = {ST_MONITOR, 90, HW_SIG_RED, true, 0, false, 0};
    memset(buf, 'x', sizeof buf);
    TEST_ASSERT_FALSE(mqtt_format_status(buf, 20, &s));
    TEST_ASSERT_EQUAL_STRING("", buf);
    memset(buf, 'x', sizeof buf);
    TEST_ASSERT_FALSE(mqtt_format_boot(buf, 10, ST_IDLE, 0, false));
    TEST_ASSERT_EQUAL_STRING("", buf);
    memset(buf, 'x', sizeof buf);
    TEST_ASSERT_FALSE(mqtt_format_timer(buf, 10, ST_IDLE, 0));
    TEST_ASSERT_EQUAL_STRING("", buf);
}

/* 10. 長度 0 或 NULL：回傳 false，不寫入 */
static void test_zero_length_or_null(void)
{
    TEST_ASSERT_FALSE(mqtt_format_event(buf, 0, EV_CLEAR, ST_IDLE, 0));
    TEST_ASSERT_EQUAL_CHAR('x', buf[0]);
    TEST_ASSERT_FALSE(mqtt_format_event(NULL, 10, EV_CLEAR, ST_IDLE, 0));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_event_exact);
    RUN_TEST(test_event_names_match_evt);
    RUN_TEST(test_state_names_match_state);
    RUN_TEST(test_timer_exact);
    RUN_TEST(test_boot_exact);
    RUN_TEST(test_status_exact);
    RUN_TEST(test_status_variants);
    RUN_TEST(test_t_ms_64bit);
    RUN_TEST(test_buffer_boundary);
    RUN_TEST(test_zero_length_or_null);
    return UNITY_END();
}

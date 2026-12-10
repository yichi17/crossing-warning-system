/* tof_monitor 單元測試（R5.1） */
#include "unity.h"

#include "config.h"
#include "tof_monitor.h"

#define T ((uint32_t)TOF_TIMEOUT_MS)

static tof_monitor_t m;

void setUp(void)
{
    tof_monitor_reset(&m);
}

void tearDown(void) {}

/* 1. 尚未 feed 前，任何時間都不逾時 */
static void test_not_timed_out_before_first_feed(void)
{
    TEST_ASSERT_FALSE(tof_monitor_timed_out(&m, 0));
    TEST_ASSERT_FALSE(tof_monitor_timed_out(&m, T + 1));
    TEST_ASSERT_FALSE(tof_monitor_timed_out(&m, 1000000));
}

/* 2. 邊界：剛好經過 TOF_TIMEOUT_MS 不逾時 */
static void test_exactly_timeout_is_not_timed_out(void)
{
    tof_monitor_feed(&m, 1000);
    TEST_ASSERT_FALSE(tof_monitor_timed_out(&m, 1000 + T));
}

/* 3. 邊界：經過 TOF_TIMEOUT_MS + 1 逾時 */
static void test_timeout_plus_one_is_timed_out(void)
{
    tof_monitor_feed(&m, 1000);
    TEST_ASSERT_TRUE(tof_monitor_timed_out(&m, 1000 + T + 1));
}

/* 4. 每 50 ms feed 一次、持續 10 秒，都不逾時 */
static void test_regular_feeding_never_times_out(void)
{
    for (uint32_t t = 0; t <= 10000; t += 50) {
        tof_monitor_feed(&m, t);
        TEST_ASSERT_FALSE(tof_monitor_timed_out(&m, t + 49));
    }
}

/* 5. 逾時後再 feed，恢復不逾時（不鎖住） */
static void test_feed_after_timeout_recovers(void)
{
    tof_monitor_feed(&m, 0);
    TEST_ASSERT_TRUE(tof_monitor_timed_out(&m, T + 1));
    tof_monitor_feed(&m, T + 100);
    TEST_ASSERT_FALSE(tof_monitor_timed_out(&m, T + 100));
}

/* 6. 以最後一次 feed 為準 */
static void test_latest_feed_counts(void)
{
    tof_monitor_feed(&m, 0);
    tof_monitor_feed(&m, 400);
    TEST_ASSERT_FALSE(tof_monitor_timed_out(&m, 400 + T));
    TEST_ASSERT_TRUE(tof_monitor_timed_out(&m, 400 + T + 1));
}

/* 7. 在時間 0 feed 也算開始 */
static void test_feed_at_time_zero_starts(void)
{
    tof_monitor_feed(&m, 0);
    TEST_ASSERT_TRUE(m.started);
    TEST_ASSERT_TRUE(tof_monitor_timed_out(&m, T + 1));
}

/* 8. uint32_t 溢位：跨過歸零仍正確 */
static void test_wraparound(void)
{
    const uint32_t last = 0xFFFFFF00u; /* 歸零前 256 ms */
    tof_monitor_feed(&m, last);
    TEST_ASSERT_FALSE(tof_monitor_timed_out(&m, last + 300));   /* 已歸零，經過 300 ms */
    TEST_ASSERT_FALSE(tof_monitor_timed_out(&m, last + T));     /* 邊界：剛好等於 */
    TEST_ASSERT_TRUE(tof_monitor_timed_out(&m, last + T + 1));  /* 邊界：超過 */
}

/* 9. now 早於最後一次 feed（SafetyTask 取時間後被 ObstacleTask 搶先 feed）不逾時 */
static void test_now_earlier_than_last_feed_is_not_timed_out(void)
{
    tof_monitor_feed(&m, 1002);
    TEST_ASSERT_FALSE(tof_monitor_timed_out(&m, 1000));
}

/* 10. reset 後回到尚未開始，不逾時 */
static void test_reset_returns_to_not_started(void)
{
    tof_monitor_feed(&m, 0);
    TEST_ASSERT_TRUE(tof_monitor_timed_out(&m, T + 1));
    tof_monitor_reset(&m);
    TEST_ASSERT_FALSE(m.started);
    TEST_ASSERT_FALSE(tof_monitor_timed_out(&m, T + 1));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_not_timed_out_before_first_feed);
    RUN_TEST(test_exactly_timeout_is_not_timed_out);
    RUN_TEST(test_timeout_plus_one_is_timed_out);
    RUN_TEST(test_regular_feeding_never_times_out);
    RUN_TEST(test_feed_after_timeout_recovers);
    RUN_TEST(test_latest_feed_counts);
    RUN_TEST(test_feed_at_time_zero_starts);
    RUN_TEST(test_wraparound);
    RUN_TEST(test_now_earlier_than_last_feed_is_not_timed_out);
    RUN_TEST(test_reset_returns_to_not_started);
    return UNITY_END();
}

/* safety_policy 單元測試 — T12：ToF 逾時投遞 EV_FAULT（R5.1）、心跳逾時停止餵 watchdog（R5.2）、
 * 已要求重新開機時停止餵 watchdog（picotool reboot -f） */
#include "unity.h"

#include "safety_policy.h"

static safety_policy_t p;

void setUp(void) { safety_policy_reset(&p); }
void tearDown(void) {}

/* 1. 一切正常：餵 watchdog、不投遞 */
static void test_normal_feeds_and_does_not_post(void)
{
    for (int i = 0; i < 100; i++) {
        const safety_decision_t d = safety_policy_step(&p, false, -1, false);
        TEST_ASSERT_TRUE(d.feed_watchdog);
        TEST_ASSERT_FALSE(d.post_fault);
        TEST_ASSERT_FALSE(d.stop_now);
    }
}

/* 2. ToF 逾時：投遞 EV_FAULT，並繼續餵 watchdog（不重新開機） */
static void test_tof_timeout_posts_fault_and_keeps_feeding(void)
{
    const safety_decision_t d = safety_policy_step(&p, true, -1, false);
    TEST_ASSERT_TRUE(d.post_fault);
    TEST_ASSERT_TRUE(d.feed_watchdog);
    TEST_ASSERT_FALSE(d.stop_now);
}

/* 3. 投遞成功後不再投遞；之後一直逾時也繼續餵 */
static void test_fault_posted_once(void)
{
    TEST_ASSERT_TRUE(safety_policy_step(&p, true, -1, false).post_fault);
    safety_policy_fault_posted(&p);
    for (int i = 0; i < 50; i++) {
        const safety_decision_t d = safety_policy_step(&p, true, -1, false);
        TEST_ASSERT_FALSE(d.post_fault);
        TEST_ASSERT_TRUE(d.feed_watchdog);
    }
}

/* 4. 投遞失敗（佇列滿）時下一圈重試，即使 ToF 已恢復 */
static void test_failed_post_retries_even_after_tof_recovers(void)
{
    TEST_ASSERT_TRUE(safety_policy_step(&p, true, -1, false).post_fault);
    TEST_ASSERT_TRUE(safety_policy_step(&p, false, -1, false).post_fault);
    TEST_ASSERT_TRUE(safety_policy_step(&p, false, -1, false).post_fault);
    safety_policy_fault_posted(&p);
    TEST_ASSERT_FALSE(safety_policy_step(&p, false, -1, false).post_fault);
}

/* 5. 心跳逾時：停止餵 watchdog，stop_now 只在第一次為 true */
static void test_stale_task_stops_feeding(void)
{
    safety_decision_t d = safety_policy_step(&p, false, 2, false);
    TEST_ASSERT_FALSE(d.feed_watchdog);
    TEST_ASSERT_TRUE(d.stop_now);
    TEST_ASSERT_FALSE(d.post_fault);
    d = safety_policy_step(&p, false, 2, false);
    TEST_ASSERT_FALSE(d.feed_watchdog);
    TEST_ASSERT_FALSE(d.stop_now);
}

/* 6. 停止後即使 task 恢復也不再餵 */
static void test_stop_is_latched(void)
{
    safety_policy_step(&p, false, 0, false);
    for (int i = 0; i < 50; i++) {
        const safety_decision_t d = safety_policy_step(&p, false, -1, false);
        TEST_ASSERT_FALSE(d.feed_watchdog);
        TEST_ASSERT_FALSE(d.stop_now);
    }
}

/* 7. 兩種故障同時發生：投遞 EV_FAULT（重開機前先進入 FAILSAFE）且停止餵 */
static void test_both_faults(void)
{
    const safety_decision_t d = safety_policy_step(&p, true, 4, false);
    TEST_ASSERT_TRUE(d.post_fault);
    TEST_ASSERT_FALSE(d.feed_watchdog);
    TEST_ASSERT_TRUE(d.stop_now);
}

/* 8. 編號 0 的 task 逾時也算（-1 才是正常） */
static void test_stale_id_zero_counts(void)
{
    TEST_ASSERT_FALSE(safety_policy_step(&p, false, 0, false).feed_watchdog);
}

/* 9. 已要求重新開機：不餵 watchdog，但不是故障（stop_now 不為 true、不投遞） */
static void test_reboot_request_stops_feeding_without_fatal(void)
{
    const safety_decision_t d = safety_policy_step(&p, false, -1, true);
    TEST_ASSERT_FALSE(d.feed_watchdog);
    TEST_ASSERT_FALSE(d.stop_now);
    TEST_ASSERT_FALSE(d.post_fault);
}

/* 10. 要求只出現一次也一直不餵（SDK 改掉的暫存器值之後也不會改回） */
static void test_reboot_request_is_latched(void)
{
    safety_policy_step(&p, false, -1, true);
    for (int i = 0; i < 20; i++) {
        TEST_ASSERT_FALSE(safety_policy_step(&p, false, -1, false).feed_watchdog);
    }
}

/* 11. 已要求重新開機時 ToF 逾時仍投遞 EV_FAULT */
static void test_reboot_request_does_not_block_fault(void)
{
    safety_policy_step(&p, false, -1, true);
    TEST_ASSERT_TRUE(safety_policy_step(&p, true, -1, false).post_fault);
}

/* 12. 已要求重新開機後才發生心跳逾時：仍回報一次 stop_now（送出 FATAL LOG） */
static void test_heartbeat_after_reboot_request_still_reported(void)
{
    safety_policy_step(&p, false, -1, true);
    safety_decision_t d = safety_policy_step(&p, false, 1, false);
    TEST_ASSERT_TRUE(d.stop_now);
    TEST_ASSERT_FALSE(d.feed_watchdog);
    d = safety_policy_step(&p, false, 1, false);
    TEST_ASSERT_FALSE(d.stop_now);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_normal_feeds_and_does_not_post);
    RUN_TEST(test_tof_timeout_posts_fault_and_keeps_feeding);
    RUN_TEST(test_fault_posted_once);
    RUN_TEST(test_failed_post_retries_even_after_tof_recovers);
    RUN_TEST(test_stale_task_stops_feeding);
    RUN_TEST(test_stop_is_latched);
    RUN_TEST(test_both_faults);
    RUN_TEST(test_stale_id_zero_counts);
    RUN_TEST(test_reboot_request_stops_feeding_without_fatal);
    RUN_TEST(test_reboot_request_is_latched);
    RUN_TEST(test_reboot_request_does_not_block_fault);
    RUN_TEST(test_heartbeat_after_reboot_request_still_reported);
    return UNITY_END();
}

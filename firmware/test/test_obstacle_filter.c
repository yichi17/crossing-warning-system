/* obstacle_filter 單元測試（R3.1、R3.3） */
#include "unity.h"

#include "config.h"
#include "obstacle_filter.h"

#define LOW  ((uint16_t)(OBSTACLE_THRESHOLD_MM - 1)) /* 低於門檻：算受困 */
#define HIGH ((uint16_t)(OBSTACLE_THRESHOLD_MM))     /* 剛好等於門檻：算沒有障礙 */
#define FAR  ((uint16_t)(OBSTACLE_THRESHOLD_MM * 2)) /* 明顯沒有障礙 */
#define NEAR ((uint16_t)(OBSTACLE_THRESHOLD_MM / 2)) /* 明顯受困 */

static obstacle_filter_t f;

void setUp(void)
{
    obstacle_filter_reset(&f);
}

void tearDown(void) {}

/* 餵 n 筆相同讀值，每筆都必須回 OBST_NONE */
static void feed_expect_none(uint16_t mm, int n)
{
    for (int i = 0; i < n; i++) {
        TEST_ASSERT_EQUAL_INT_MESSAGE(OBST_NONE, obstacle_filter_update(&f, mm), "預期 OBST_NONE");
    }
}

/* 讓過濾器進入「已受困」狀態 */
static void make_present(void)
{
    feed_expect_none(NEAR, OBSTACLE_CONFIRM_N - 1);
    TEST_ASSERT_EQUAL_INT(OBST_DETECTED, obstacle_filter_update(&f, NEAR));
}

/* 1. reset 後第一筆低讀值不回報 */
static void test_first_low_sample_after_reset_is_none(void)
{
    TEST_ASSERT_FALSE(f.present);
    TEST_ASSERT_EQUAL_INT(OBST_NONE, obstacle_filter_update(&f, NEAR));
}

/* 2. 連續 N-1 筆低讀值不回報，第 N 筆回 DETECTED（R3.1） */
static void test_detected_on_nth_consecutive_low_sample(void)
{
    feed_expect_none(NEAR, OBSTACLE_CONFIRM_N - 1);
    TEST_ASSERT_EQUAL_INT(OBST_DETECTED, obstacle_filter_update(&f, NEAR));
    TEST_ASSERT_TRUE(f.present);
}

/* 3. DETECTED 之後繼續低讀值，只回 NONE（只在改變時回報） */
static void test_no_repeat_detected_while_present(void)
{
    make_present();
    feed_expect_none(NEAR, 10);
    TEST_ASSERT_TRUE(f.present);
}

/* 4. 受困計數被一筆正常讀值打斷後歸零 */
static void test_low_count_resets_on_interruption(void)
{
    feed_expect_none(NEAR, OBSTACLE_CONFIRM_N - 1);
    feed_expect_none(FAR, 1);
    feed_expect_none(NEAR, OBSTACLE_CONFIRM_N - 1);
    TEST_ASSERT_EQUAL_INT(OBST_DETECTED, obstacle_filter_update(&f, NEAR));
}

/* 5. 門檻邊界：等於門檻不算受困，門檻減 1 算受困 */
static void test_threshold_boundary_for_detection(void)
{
    feed_expect_none(HIGH, OBSTACLE_CONFIRM_N * 3);
    TEST_ASSERT_FALSE(f.present);

    feed_expect_none(LOW, OBSTACLE_CONFIRM_N - 1);
    TEST_ASSERT_EQUAL_INT(OBST_DETECTED, obstacle_filter_update(&f, LOW));
}

/* 6. 已受困時，連續 N-1 筆正常讀值不回報，第 N 筆回 CLEARED（R3.3） */
static void test_cleared_on_nth_consecutive_high_sample(void)
{
    make_present();
    feed_expect_none(FAR, OBSTACLE_CONFIRM_N - 1);
    TEST_ASSERT_EQUAL_INT(OBST_CLEARED, obstacle_filter_update(&f, FAR));
    TEST_ASSERT_FALSE(f.present);
}

/* 7. 解除計數被一筆低讀值打斷後歸零 */
static void test_high_count_resets_on_interruption(void)
{
    make_present();
    feed_expect_none(FAR, OBSTACLE_CONFIRM_N - 1);
    feed_expect_none(NEAR, 1);
    feed_expect_none(FAR, OBSTACLE_CONFIRM_N - 1);
    TEST_ASSERT_EQUAL_INT(OBST_CLEARED, obstacle_filter_update(&f, FAR));
}

/* 8. 解除的邊界：等於門檻計入解除（R3.3「大於等於」），門檻減 1 不計入 */
static void test_threshold_boundary_for_clearing(void)
{
    make_present();
    feed_expect_none(LOW, OBSTACLE_CONFIRM_N * 3);
    TEST_ASSERT_TRUE(f.present);

    feed_expect_none(HIGH, OBSTACLE_CONFIRM_N - 1);
    TEST_ASSERT_EQUAL_INT(OBST_CLEARED, obstacle_filter_update(&f, HIGH));
}

/* 9. CLEARED 之後繼續正常讀值，只回 NONE */
static void test_no_repeat_cleared_while_absent(void)
{
    make_present();
    feed_expect_none(FAR, OBSTACLE_CONFIRM_N - 1);
    TEST_ASSERT_EQUAL_INT(OBST_CLEARED, obstacle_filter_update(&f, FAR));
    feed_expect_none(FAR, 10);
}

/* 10. 完整循環：受困 → 解除 → 再受困 */
static void test_full_cycle_detects_again(void)
{
    make_present();
    feed_expect_none(FAR, OBSTACLE_CONFIRM_N - 1);
    TEST_ASSERT_EQUAL_INT(OBST_CLEARED, obstacle_filter_update(&f, FAR));
    make_present();
}

/* 11. reset 清掉進行中的計數與「已受困」狀態 */
static void test_reset_clears_counts_and_presence(void)
{
    feed_expect_none(NEAR, OBSTACLE_CONFIRM_N - 1);
    obstacle_filter_reset(&f);
    feed_expect_none(NEAR, OBSTACLE_CONFIRM_N - 1); /* 若沒歸零，這裡會提早 DETECTED */
    TEST_ASSERT_EQUAL_INT(OBST_DETECTED, obstacle_filter_update(&f, NEAR));

    obstacle_filter_reset(&f);
    TEST_ASSERT_FALSE(f.present);
    TEST_ASSERT_EQUAL_UINT8(0, f.below_cnt);
    TEST_ASSERT_EQUAL_UINT8(0, f.above_cnt);
}

/* 12. 連續 300 筆低讀值（超過 uint8_t 範圍）只回報一次 DETECTED */
static void test_long_run_reports_once_without_overflow(void)
{
    int detected = 0;
    for (int i = 0; i < 300; i++) {
        obst_result_t r = obstacle_filter_update(&f, NEAR);
        TEST_ASSERT_NOT_EQUAL_INT(OBST_CLEARED, r);
        if (r == OBST_DETECTED) {
            detected++;
        }
    }
    TEST_ASSERT_EQUAL_INT(1, detected);
    TEST_ASSERT_TRUE(f.present);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_first_low_sample_after_reset_is_none);
    RUN_TEST(test_detected_on_nth_consecutive_low_sample);
    RUN_TEST(test_no_repeat_detected_while_present);
    RUN_TEST(test_low_count_resets_on_interruption);
    RUN_TEST(test_threshold_boundary_for_detection);
    RUN_TEST(test_cleared_on_nth_consecutive_high_sample);
    RUN_TEST(test_high_count_resets_on_interruption);
    RUN_TEST(test_threshold_boundary_for_clearing);
    RUN_TEST(test_no_repeat_cleared_while_absent);
    RUN_TEST(test_full_cycle_detects_again);
    RUN_TEST(test_reset_clears_counts_and_presence);
    RUN_TEST(test_long_run_reports_once_without_overflow);
    return UNITY_END();
}

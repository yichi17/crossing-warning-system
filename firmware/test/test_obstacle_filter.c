/* obstacle_filter 單元測試（R3.1、R3.3；12/20 加入遲滯區間） */
#include "unity.h"

#include "config.h"
#include "obstacle_filter.h"

#define LOW        ((uint16_t)(OBSTACLE_THRESHOLD_MM - 1)) /* 低於受困門檻：算受困 */
#define HIGH       ((uint16_t)(OBSTACLE_THRESHOLD_MM))     /* 剛好等於受困門檻：未受困時不算受困 */
#define CLEAR_LOW  ((uint16_t)(OBSTACLE_CLEAR_MM - 1))     /* 低於解除門檻：已受困時不算解除 */
#define CLEAR_AT   ((uint16_t)(OBSTACLE_CLEAR_MM))         /* 剛好等於解除門檻：算解除 */
#define MID        ((uint16_t)((OBSTACLE_THRESHOLD_MM + OBSTACLE_CLEAR_MM) / 2)) /* 遲滯區間內 */
#define FAR        ((uint16_t)(OBSTACLE_CLEAR_MM * 2))     /* 明顯沒有障礙 */
#define NEAR       ((uint16_t)(OBSTACLE_THRESHOLD_MM / 2)) /* 明顯受困 */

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

/* 8. 解除的邊界：等於解除門檻計入解除（R3.3「大於等於」），解除門檻減 1 不計入 */
static void test_threshold_boundary_for_clearing(void)
{
    make_present();
    feed_expect_none(CLEAR_LOW, OBSTACLE_CONFIRM_N * 3);
    TEST_ASSERT_TRUE(f.present);

    feed_expect_none(CLEAR_AT, OBSTACLE_CONFIRM_N - 1);
    TEST_ASSERT_EQUAL_INT(OBST_CLEARED, obstacle_filter_update(&f, CLEAR_AT));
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

/* ===== 遲滯區間（12/20）：受困 < OBSTACLE_THRESHOLD_MM，解除 >= OBSTACLE_CLEAR_MM ===== */

/* 13. 已受困時，讀值在遲滯區間（含受困門檻本身）不會解除 */
static void test_band_while_present_never_clears(void)
{
    make_present();
    feed_expect_none(HIGH, OBSTACLE_CONFIRM_N * 3);
    feed_expect_none(MID, OBSTACLE_CONFIRM_N * 3);
    feed_expect_none(CLEAR_LOW, OBSTACLE_CONFIRM_N * 3);
    TEST_ASSERT_TRUE(f.present);
}

/* 13b. 已受困時，解除計數被遲滯區間的讀值打斷後歸零 */
static void test_band_while_present_breaks_clear_count(void)
{
    make_present();
    feed_expect_none(CLEAR_AT, OBSTACLE_CONFIRM_N - 1);
    feed_expect_none(MID, 1);
    feed_expect_none(CLEAR_AT, OBSTACLE_CONFIRM_N - 1); /* 若沒歸零，這裡會提早 CLEARED */
    TEST_ASSERT_EQUAL_INT(OBST_CLEARED, obstacle_filter_update(&f, CLEAR_AT));
}

/* 14. 未受困時，遲滯區間的讀值不算受困，並打斷受困計數 */
static void test_band_while_absent_is_not_obstacle_and_breaks_count(void)
{
    feed_expect_none(MID, OBSTACLE_CONFIRM_N * 3);
    TEST_ASSERT_FALSE(f.present);
    feed_expect_none(NEAR, OBSTACLE_CONFIRM_N - 1);
    feed_expect_none(MID, 1);
    feed_expect_none(NEAR, OBSTACLE_CONFIRM_N - 1); /* 若沒歸零，這裡會提早 DETECTED */
    TEST_ASSERT_EQUAL_INT(OBST_DETECTED, obstacle_filter_update(&f, NEAR));
}

/* 15. 12/20 C 階段的情況：車先在平交道中央（已判定受困），再被拖到受困門檻附近，
 *     讀值隨雜訊（σ = 5 mm）在門檻上下跳動 → 維持受困，不會反覆解除／受困 */
/* 含連續 3 筆在門檻以上（+5 +12 +1、+18 +7 +9、+15 0 +4）與以下（-4 -2 -7、-1 -3 -6）的片段：
 * 沒有遲滯區間時會反覆解除／受困（C 階段實測 501、490、505、492… 即此情況）；全部 < 解除門檻 */
static const int16_t noise_offs[] = {-5, 5, 12, 1, -4, -2, -7, 18, 7, 9, -1, -3, -6, 15, 0, 4, -8, 11, 6, -2};

static void feed_noise(int *detected, int *cleared)
{
    for (int rep = 0; rep < 20; rep++) {
        for (unsigned i = 0; i < sizeof noise_offs / sizeof noise_offs[0]; i++) {
            obst_result_t r = obstacle_filter_update(&f, (uint16_t)(OBSTACLE_THRESHOLD_MM + noise_offs[i]));
            *detected += (r == OBST_DETECTED);
            *cleared  += (r == OBST_CLEARED);
        }
    }
}

static void test_noise_around_threshold_does_not_flap(void)
{
    int detected = 0, cleared = 0;
    make_present();
    feed_noise(&detected, &cleared);
    TEST_ASSERT_EQUAL_INT_MESSAGE(0, detected, "已受困時不應再回報 DETECTED");
    TEST_ASSERT_EQUAL_INT_MESSAGE(0, cleared, "門檻附近的雜訊不應解除受困");
    TEST_ASSERT_TRUE(f.present);
}

/* 15b. 未受困時讀值在門檻附近跳動：一旦連續 N 筆低於門檻就判定一次，之後維持受困 */
static void test_noise_from_absent_detects_once(void)
{
    int detected = 0, cleared = 0;
    feed_expect_none(HIGH, 1);
    feed_expect_none(LOW, OBSTACLE_CONFIRM_N - 1);
    TEST_ASSERT_EQUAL_INT(OBST_DETECTED, obstacle_filter_update(&f, LOW));
    feed_noise(&detected, &cleared);
    TEST_ASSERT_EQUAL_INT(0, detected);
    TEST_ASSERT_EQUAL_INT(0, cleared);
}

/* 16. 門檻值（依據：模擬器幾何掃描。會被列車撞到的玩具車，ToF 看得到時讀值最高 277；
 *     300 與 277 相距 23 mm ≈ 4.6σ；解除門檻再高 20 mm = 4σ） */
static void test_threshold_values(void)
{
    TEST_ASSERT_EQUAL_UINT(300, OBSTACLE_THRESHOLD_MM);
    TEST_ASSERT_EQUAL_UINT(320, OBSTACLE_CLEAR_MM);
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
    RUN_TEST(test_band_while_present_never_clears);
    RUN_TEST(test_band_while_present_breaks_clear_count);
    RUN_TEST(test_band_while_absent_is_not_obstacle_and_breaks_count);
    RUN_TEST(test_noise_around_threshold_does_not_flap);
    RUN_TEST(test_noise_from_absent_detects_once);
    RUN_TEST(test_threshold_values);
    return UNITY_END();
}

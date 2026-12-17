/* button_hold 單元測試 — T6a：緊急按鈕長按偵測（R4.4） */
#include "unity.h"

#include "button_hold.h"
#include "config.h"

#define L ((uint32_t)BUTTON_LONG_PRESS_MS)

static button_hold_t h;

void setUp(void) { button_hold_reset(&h); }
void tearDown(void) {}

/* 每 20 ms 輪詢一次（CrossingTask 的週期），從 from 到 to（含）；回傳觸發次數，並記錄第一次觸發的時間 */
static int poll(bool pressed, uint32_t from, uint32_t to, uint32_t *first_fire)
{
    int n = 0;
    for (uint32_t t = from;; t += 20) {
        if (t > to) {
            break;
        }
        if (button_hold_update(&h, pressed, t)) {
            if (n == 0 && first_fire) {
                *first_fire = t;
            }
            n++;
        }
        if (to - t < 20) {
            break;
        }
    }
    return n;
}

/* 1. 一直放開：不觸發 */
static void test_released_never_fires(void)
{
    TEST_ASSERT_EQUAL_INT(0, poll(false, 0, 10000, NULL));
}

/* 2. 短按（比長按時間少 20 ms）後放開：不觸發 */
static void test_short_press_does_not_fire(void)
{
    TEST_ASSERT_EQUAL_INT(0, poll(true, 1000, 1000 + L - 20, NULL));
    TEST_ASSERT_FALSE(button_hold_update(&h, false, 1000 + L));
    TEST_ASSERT_EQUAL_INT(0, poll(false, 1000 + L + 20, 5000 + L, NULL));
}

/* 3. 按住「剛好」滿長按時間的那一次輪詢觸發 */
static void test_fires_when_hold_reaches_threshold(void)
{
    TEST_ASSERT_FALSE(button_hold_update(&h, true, 1000));
    TEST_ASSERT_FALSE(button_hold_update(&h, true, 1000 + L - 1));
    TEST_ASSERT_TRUE(button_hold_update(&h, true, 1000 + L));
}

/* 4. 持續按著只觸發一次 */
static void test_fires_once_while_held(void)
{
    uint32_t first = 0;
    TEST_ASSERT_EQUAL_INT(1, poll(true, 1000, 1000 + 5 * L, &first));
    TEST_ASSERT_EQUAL_UINT32(1000 + L, first);
}

/* 5. 放開後再按住：重新計時，可以再觸發一次 */
static void test_release_rearms(void)
{
    TEST_ASSERT_EQUAL_INT(1, poll(true, 1000, 1000 + L, NULL));
    TEST_ASSERT_FALSE(button_hold_update(&h, false, 1000 + L + 20));
    uint32_t first = 0;
    TEST_ASSERT_EQUAL_INT(1, poll(true, 5000, 5000 + 2 * L, &first));
    TEST_ASSERT_EQUAL_UINT32(5000 + L, first);
}

/* 6. 中途放開一下就重新計時：兩段加起來超過長按時間也不觸發 */
static void test_interrupted_hold_restarts(void)
{
    TEST_ASSERT_EQUAL_INT(0, poll(true, 1000, 1000 + L / 2, NULL));
    TEST_ASSERT_FALSE(button_hold_update(&h, false, 1000 + L / 2 + 20));
    TEST_ASSERT_EQUAL_INT(0, poll(true, 1000 + L / 2 + 40, 1000 + L / 2 + 40 + L - 20, NULL));
}

/* 7. 計時跨過 uint32_t 溢位仍正確 */
static void test_wraparound(void)
{
    const uint32_t start = 0xFFFFFFFFu - 500u;
    TEST_ASSERT_FALSE(button_hold_update(&h, true, start));
    TEST_ASSERT_FALSE(button_hold_update(&h, true, start + L - 1));
    TEST_ASSERT_TRUE(button_hold_update(&h, true, start + L));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_released_never_fires);
    RUN_TEST(test_short_press_does_not_fire);
    RUN_TEST(test_fires_when_hold_reaches_threshold);
    RUN_TEST(test_fires_once_while_held);
    RUN_TEST(test_release_rearms);
    RUN_TEST(test_interrupted_hold_restarts);
    RUN_TEST(test_wraparound);
    return UNITY_END();
}

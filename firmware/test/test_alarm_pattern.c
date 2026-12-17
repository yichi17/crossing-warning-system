/*
 * alarm_pattern 單元測試（T11，R1.2、R1.3）
 * 警示開啟：左右交替、不同時亮，警鈴持續；警示關閉：全部關。
 */
#include "unity.h"

#include "alarm_pattern.h"

void setUp(void) {}
void tearDown(void) {}

/* 1. R1.2：phase 偶數左燈亮、奇數右燈亮；警鈴持續 */
static void test_on_alternates_left_right(void)
{
    const alarm_output_t p0 = alarm_pattern(true, 0);
    TEST_ASSERT_TRUE(p0.lamp_left);
    TEST_ASSERT_FALSE(p0.lamp_right);
    TEST_ASSERT_TRUE(p0.buzzer);

    const alarm_output_t p1 = alarm_pattern(true, 1);
    TEST_ASSERT_FALSE(p1.lamp_left);
    TEST_ASSERT_TRUE(p1.lamp_right);
    TEST_ASSERT_TRUE(p1.buzzer);
}

/* 2. R1.2：連續多個週期左右都不同時亮、也不同時滅，警鈴一直開（含 phase 溢位附近） */
static void test_on_never_both_or_neither(void)
{
    const uint32_t starts[] = {0, 1000, 0xFFFFFFF0u};
    for (unsigned s = 0; s < sizeof starts / sizeof starts[0]; s++) {
        for (uint32_t i = 0; i < 32; i++) {
            const alarm_output_t p = alarm_pattern(true, starts[s] + i);
            TEST_ASSERT_TRUE(p.lamp_left != p.lamp_right);
            TEST_ASSERT_TRUE(p.buzzer);
            const alarm_output_t q = alarm_pattern(true, starts[s] + i + 1);
            TEST_ASSERT_TRUE_MESSAGE(p.lamp_left != q.lamp_left, "相鄰兩個 phase 沒有交替");
        }
    }
}

/* 3. R1.3：警示關閉時燈與警鈴全關，不論 phase */
static void test_off_all_dark_and_silent(void)
{
    for (uint32_t i = 0; i < 4; i++) {
        const alarm_output_t p = alarm_pattern(false, i);
        TEST_ASSERT_FALSE(p.lamp_left);
        TEST_ASSERT_FALSE(p.lamp_right);
        TEST_ASSERT_FALSE(p.buzzer);
    }
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_on_alternates_left_right);
    RUN_TEST(test_on_never_both_or_neither);
    RUN_TEST(test_off_all_dark_and_silent);
    return UNITY_END();
}

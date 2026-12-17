/*
 * gate_motion 單元測試（T11，R2.3）
 * 柵欄每步移動 GATE_STEP_DEG，最後一步停在目標、不超過，兩個方向皆可。
 */
#include "unity.h"

#include "config.h"
#include "gate_motion.h"

void setUp(void) {}
void tearDown(void) {}

/* 1. 已在目標：不動 */
static void test_at_target_stays(void)
{
    TEST_ASSERT_EQUAL_UINT8(GATE_UP_DEG, gate_next_deg(GATE_UP_DEG, GATE_UP_DEG));
    TEST_ASSERT_EQUAL_UINT8(GATE_DOWN_DEG, gate_next_deg(GATE_DOWN_DEG, GATE_DOWN_DEG));
}

/* 2. 放下：每步增加 GATE_STEP_DEG */
static void test_lowering_steps_up(void)
{
    TEST_ASSERT_EQUAL_UINT8(GATE_UP_DEG + GATE_STEP_DEG, gate_next_deg(GATE_UP_DEG, GATE_DOWN_DEG));
    TEST_ASSERT_EQUAL_UINT8(45 + GATE_STEP_DEG, gate_next_deg(45, GATE_DOWN_DEG));
}

/* 3. 升起：每步減少 GATE_STEP_DEG */
static void test_raising_steps_down(void)
{
    TEST_ASSERT_EQUAL_UINT8(GATE_DOWN_DEG - GATE_STEP_DEG, gate_next_deg(GATE_DOWN_DEG, GATE_UP_DEG));
    TEST_ASSERT_EQUAL_UINT8(45 - GATE_STEP_DEG, gate_next_deg(45, GATE_UP_DEG));
}

/* 4. 剩餘距離小於一步：停在目標，不超過（兩個方向） */
static void test_last_step_does_not_overshoot(void)
{
    TEST_ASSERT_EQUAL_UINT8(90, gate_next_deg(89, 90));
    TEST_ASSERT_EQUAL_UINT8(0, gate_next_deg(1, 0));
    TEST_ASSERT_EQUAL_UINT8(0, gate_next_deg(2, 0)); /* uint8_t 不可下溢成 255 */
}

/* 5. 完整移動 0° → 90° → 0°：步數 = ceil(90 / GATE_STEP_DEG)，每步不超過 GATE_STEP_DEG、方向不反轉 */
static void test_full_travel_both_ways(void)
{
    const int expected_steps = (GATE_DOWN_DEG - GATE_UP_DEG + GATE_STEP_DEG - 1) / GATE_STEP_DEG;
    const uint8_t ends[2][2] = {{GATE_UP_DEG, GATE_DOWN_DEG}, {GATE_DOWN_DEG, GATE_UP_DEG}};
    for (int d = 0; d < 2; d++) {
        uint8_t cur = ends[d][0];
        int     steps = 0;
        while (cur != ends[d][1] && steps < 1000) {
            const uint8_t next = gate_next_deg(cur, ends[d][1]);
            const int     diff = (int)next - (int)cur;
            TEST_ASSERT_TRUE_MESSAGE(diff != 0, "沒有前進");
            TEST_ASSERT_TRUE_MESSAGE(diff <= GATE_STEP_DEG && diff >= -GATE_STEP_DEG, "一步超過 GATE_STEP_DEG");
            TEST_ASSERT_TRUE_MESSAGE((ends[d][1] > ends[d][0]) == (diff > 0), "方向錯誤");
            cur = next;
            steps++;
        }
        TEST_ASSERT_EQUAL_UINT8(ends[d][1], cur);
        TEST_ASSERT_EQUAL_INT(expected_steps, steps);
    }
}

/* 6. 移動途中目標改變（放下到一半改為升起）：立即反向 */
static void test_target_change_reverses(void)
{
    TEST_ASSERT_EQUAL_UINT8(30 - GATE_STEP_DEG, gate_next_deg(30, GATE_UP_DEG));
    TEST_ASSERT_EQUAL_UINT8(30 + GATE_STEP_DEG, gate_next_deg(30, GATE_DOWN_DEG));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_at_target_stays);
    RUN_TEST(test_lowering_steps_up);
    RUN_TEST(test_raising_steps_down);
    RUN_TEST(test_last_step_does_not_overshoot);
    RUN_TEST(test_full_travel_both_ways);
    RUN_TEST(test_target_change_reverses);
    return UNITY_END();
}

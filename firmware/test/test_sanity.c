/* 測試環境自我檢查：必定通過。若此測試失敗，代表測試環境本身有問題。 */
#include "unity.h"

void setUp(void) {}
void tearDown(void) {}

static void test_sanity_true(void)
{
    TEST_ASSERT_EQUAL_INT(2, 1 + 1);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_sanity_true);
    return UNITY_END();
}

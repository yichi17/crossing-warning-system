/* comm_backoff 單元測試 — T13：連線失敗後的重試間隔（R6.3） */
#include "unity.h"

#include "comm_backoff.h"
#include "config.h"

static comm_backoff_t b;

void setUp(void) { comm_backoff_reset(&b); }
void tearDown(void) {}

/* 1. reset 後第一次為最小值 */
static void test_first_is_min(void)
{
    TEST_ASSERT_EQUAL_UINT32(COMM_RETRY_MIN_MS, comm_backoff_next(&b));
}

/* 2. 每次加倍，到最大值後維持 */
static void test_doubles_then_caps(void)
{
    const uint32_t want[] = {1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000};
    for (unsigned i = 0; i < sizeof want / sizeof want[0]; i++) {
        TEST_ASSERT_EQUAL_UINT32(want[i], comm_backoff_next(&b));
    }
}

/* 3. 連上後 reset：回到最小值 */
static void test_reset_restarts(void)
{
    for (int i = 0; i < 10; i++) {
        comm_backoff_next(&b);
    }
    comm_backoff_reset(&b);
    TEST_ASSERT_EQUAL_UINT32(COMM_RETRY_MIN_MS, comm_backoff_next(&b));
    TEST_ASSERT_EQUAL_UINT32(2 * COMM_RETRY_MIN_MS, comm_backoff_next(&b));
}

/* 4. 長時間重試：永遠介於最小與最大值之間（不會溢位成 0） */
static void test_bounded_forever(void)
{
    for (int i = 0; i < 1000; i++) {
        const uint32_t d = comm_backoff_next(&b);
        TEST_ASSERT_TRUE(d >= COMM_RETRY_MIN_MS && d <= COMM_RETRY_MAX_MS);
    }
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_first_is_min);
    RUN_TEST(test_doubles_then_caps);
    RUN_TEST(test_reset_restarts);
    RUN_TEST(test_bounded_forever);
    return UNITY_END();
}

/* task_watch 單元測試 — T12：task 心跳逾時（R5.2） */
#include "unity.h"

#include "config.h"
#include "task_watch.h"

#define T ((uint32_t)TASK_HEARTBEAT_TIMEOUT_MS)
#define N 5 /* 與韌體相同：CrossingTask、ObstacleTask、SerialTask、GateTask、AlarmTask */

static task_watch_t w;

void setUp(void) { task_watch_init(&w, N, 1000); }
void tearDown(void) {}

static void checkin_all(uint32_t now)
{
    for (uint8_t i = 0; i < N; i++) {
        task_watch_checkin(&w, i, now);
    }
}

/* 1. init 後有一段寬限時間：剛好 T 之內都不逾時 */
static void test_grace_period_after_init(void)
{
    TEST_ASSERT_EQUAL_INT(-1, task_watch_first_stale(&w, 1000));
    TEST_ASSERT_EQUAL_INT(-1, task_watch_first_stale(&w, 1000 + T));
}

/* 2. init 後都沒回報，超過 T 時回報編號 0 */
static void test_no_checkin_is_stale(void)
{
    TEST_ASSERT_EQUAL_INT(0, task_watch_first_stale(&w, 1000 + T + 1));
}

/* 3. 回報後重新計時 */
static void test_checkin_restarts_timer(void)
{
    checkin_all(1800);
    TEST_ASSERT_EQUAL_INT(-1, task_watch_first_stale(&w, 1800 + T));
    TEST_ASSERT_EQUAL_INT(0, task_watch_first_stale(&w, 1800 + T + 1));
}

/* 4. 邊界：只有一個 task 沒回報，剛好 T 不逾時、T + 1 逾時 */
static void test_single_task_boundary(void)
{
    checkin_all(2000);
    for (uint8_t i = 0; i < N; i++) {
        if (i != 3) {
            task_watch_checkin(&w, i, 2000 + T);
        }
    }
    TEST_ASSERT_EQUAL_INT(-1, task_watch_first_stale(&w, 2000 + T));
    task_watch_checkin(&w, 0, 2000 + T + 1); /* 其他 task 持續回報 */
    task_watch_checkin(&w, 1, 2000 + T + 1);
    task_watch_checkin(&w, 2, 2000 + T + 1);
    task_watch_checkin(&w, 4, 2000 + T + 1);
    TEST_ASSERT_EQUAL_INT(3, task_watch_first_stale(&w, 2000 + T + 1));
}

/* 5. 多個 task 逾時時回傳最小的編號 */
static void test_returns_lowest_stale_id(void)
{
    const uint32_t now = 5000;
    task_watch_checkin(&w, 0, now);
    task_watch_checkin(&w, 2, now);
    task_watch_checkin(&w, 4, now); /* 1、3 停在 init 的 1000 */
    TEST_ASSERT_EQUAL_INT(1, task_watch_first_stale(&w, now));
}

/* 6. 心跳比 now 新（task 在 SafetyTask 取得時間後搶先回報）不算逾時 */
static void test_checkin_newer_than_now_is_fresh(void)
{
    checkin_all(3000);
    task_watch_checkin(&w, 2, 3005);
    TEST_ASSERT_EQUAL_INT(-1, task_watch_first_stale(&w, 3000));
}

/* 7. uint32_t 毫秒計數溢位 */
static void test_wraparound(void)
{
    const uint32_t start = 0xFFFFFFFFu - 300u;
    task_watch_init(&w, N, start);
    TEST_ASSERT_EQUAL_INT(-1, task_watch_first_stale(&w, start + T));
    TEST_ASSERT_EQUAL_INT(0, task_watch_first_stale(&w, start + T + 1));
    checkin_all(start + 500);
    TEST_ASSERT_EQUAL_INT(-1, task_watch_first_stale(&w, start + 500 + T));
    TEST_ASSERT_EQUAL_INT(0, task_watch_first_stale(&w, start + 500 + T + 1));
}

/* 8. 超出範圍的編號忽略：不會讓逾時的 task 變正常 */
static void test_out_of_range_id_ignored(void)
{
    task_watch_checkin(&w, N, 9000);
    task_watch_checkin(&w, TASK_WATCH_MAX, 9000);
    TEST_ASSERT_EQUAL_INT(0, task_watch_first_stale(&w, 9000));
}

/* 9. 沒有受監控的 task：永遠正常 */
static void test_zero_tasks_never_stale(void)
{
    task_watch_init(&w, 0, 0);
    TEST_ASSERT_EQUAL_INT(-1, task_watch_first_stale(&w, 100000));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_grace_period_after_init);
    RUN_TEST(test_no_checkin_is_stale);
    RUN_TEST(test_checkin_restarts_timer);
    RUN_TEST(test_single_task_boundary);
    RUN_TEST(test_returns_lowest_stale_id);
    RUN_TEST(test_checkin_newer_than_now_is_fresh);
    RUN_TEST(test_wraparound);
    RUN_TEST(test_out_of_range_id_ignored);
    RUN_TEST(test_zero_tasks_never_stale);
    return UNITY_END();
}

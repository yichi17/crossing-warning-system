/* comm_backoff.c — 連線失敗後的重試間隔，說明見 comm_backoff.h */
#include "comm_backoff.h"

#include "config.h"

void comm_backoff_reset(comm_backoff_t *b)
{
    b->next_ms = COMM_RETRY_MIN_MS;
}

uint32_t comm_backoff_next(comm_backoff_t *b)
{
    const uint32_t d = b->next_ms;
    /* 加倍但不超過最大值；先比較再乘，避免溢位 */
    b->next_ms = (d >= COMM_RETRY_MAX_MS / 2u) ? COMM_RETRY_MAX_MS : d * 2u;
    return d;
}

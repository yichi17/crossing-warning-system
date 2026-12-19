/*
 * comm_backoff.h — Wi-Fi／MQTT 連線失敗後的重試間隔（T13，R6.3）
 *
 * reset 後第一次 next 回傳 COMM_RETRY_MIN_MS，之後每次加倍，最多 COMM_RETRY_MAX_MS；
 * 連上後呼叫 reset。純 C（N1）。
 */
#ifndef CROSSING_COMM_BACKOFF_H
#define CROSSING_COMM_BACKOFF_H

#include <stdint.h>

typedef struct {
    uint32_t next_ms; /* 下一次 next() 回傳的等待時間 */
} comm_backoff_t;

void     comm_backoff_reset(comm_backoff_t *b);
uint32_t comm_backoff_next(comm_backoff_t *b);

#endif /* CROSSING_COMM_BACKOFF_H */

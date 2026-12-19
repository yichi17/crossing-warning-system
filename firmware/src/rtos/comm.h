/*
 * comm.h — CommTask：Wi-Fi + MQTT（T13，R6.1～R6.3），設計見 design.md 第 3 節
 *
 *   - CrossingTask 呼叫 comm_post_event()／comm_post_timer()：只放進 CommTask 的佇列、等待時間 0，
 *     佇列滿或未連線時丟棄並計數，絕不阻塞平交道功能（R6.3）。
 *   - CommTask 優先權最低、不受 SafetyTask 監控；連上 broker 後發布 crossing/event，
 *     每 COMM_STATUS_PERIOD_MS 發布 crossing/status；斷線時依 comm_backoff 重試。
 *   - 沒有 firmware/comm_secrets.h 時編譯為停用版本：所有函式都不做事，comm_status_name() 為 "disabled"。
 */
#ifndef COMM_H
#define COMM_H

#include <stdbool.h>
#include <stdint.h>

#include "crossing_fsm.h"
#include "events.h"

void comm_start(bool booted_by_watchdog); /* 排程器啟動前呼叫一次 */
void comm_cyw43_ready(void);              /* HeartbeatTask 完成 cyw43_arch_init() 後呼叫 */

void comm_post_event(event_type_t type, fsm_state_t state, uint64_t t_us); /* 處理完一個事件（R6.1） */
void comm_post_timer(fsm_state_t state, uint64_t t_us);                    /* 狀態機計時轉移 */

const char *comm_status_name(void);   /* disabled／starting／wifi_down／mqtt_down／up（LOG,alive） */
uint32_t    comm_dropped_count(void); /* 沒有發布出去的訊息數 */

#endif /* COMM_H */

/* comm.c — CommTask：Wi-Fi + MQTT（T13），說明見 comm.h */
#include "comm.h"

#include <string.h>

#include "FreeRTOS.h"
#include "pico/stdlib.h"
#include "queue.h"
#include "task.h"

#include "comm_backoff.h"
#include "config.h"
#include "mqtt_format.h"
#include "out.h"
#include "tasks.h"

typedef enum { COMM_ST_DISABLED, COMM_ST_STARTING, COMM_ST_WIFI_DOWN, COMM_ST_MQTT_DOWN, COMM_ST_UP } comm_state_t;
static const char *const STATE_NAMES[] = {"disabled", "starting", "wifi_down", "mqtt_down", "up"};

static volatile comm_state_t comm_state = COMM_ST_DISABLED;
static volatile uint32_t     dropped;

const char *comm_status_name(void) { return STATE_NAMES[comm_state]; }
uint32_t    comm_dropped_count(void) { return dropped; }

#ifndef CROSSING_COMM_ENABLED
/* ======================= 停用版本（沒有 comm_secrets.h） ======================= */

void comm_start(bool booted_by_watchdog) { (void)booted_by_watchdog; }
void comm_cyw43_ready(void) {}
void comm_post_event(event_type_t type, fsm_state_t state, uint64_t t_us) { (void)type; (void)state; (void)t_us; }
void comm_post_timer(fsm_state_t state, uint64_t t_us) { (void)state; (void)t_us; }

#else
/* ======================= 啟用版本 ======================= */

#include "lwip/apps/mqtt.h"
#include "lwip/ip_addr.h"
#include "lwip/netif.h"
#include "pico/cyw43_arch.h"

#include CROSSING_COMM_SECRETS_FILE

#ifndef COMM_WIFI_AUTH
#define COMM_WIFI_AUTH CYW43_AUTH_WPA2_AES_PSK
#endif

#define PRIO_COMM                    (tskIDLE_PRIORITY + 1) /* 最低（R6.3），不受 SafetyTask 監控 */
#define COMM_QUEUE_LEN               16
#define COMM_WIFI_TIMEOUT_MS         10000
#define COMM_MQTT_CONNECT_TIMEOUT_MS 5000
#define COMM_MQTT_KEEPALIVE_S        10
#define COMM_CLIENT_ID               "crossing-pico"
#define COMM_PAYLOAD_MAX             192

typedef enum { MSG_EVENT, MSG_TIMER } msg_kind_t;
typedef struct {
    msg_kind_t   kind;
    event_type_t type;
    fsm_state_t  state;
    uint64_t     t_us;
} comm_msg_t;

static QueueHandle_t  queue;
static TaskHandle_t   comm_task_handle;
static bool           booted_by_wd;
static mqtt_client_t *client;
static volatile bool  mqtt_conn_done, mqtt_conn_ok;

static void post(const comm_msg_t *m)
{
    if (queue == NULL) {
        return;
    }
    if (xQueueSend(queue, m, 0) != pdTRUE) { /* 等待時間 0：絕不阻塞 CrossingTask（R6.3） */
        dropped++;
    }
}

void comm_post_event(event_type_t type, fsm_state_t state, uint64_t t_us)
{
    const comm_msg_t m = {MSG_EVENT, type, state, t_us};
    post(&m);
}

void comm_post_timer(fsm_state_t state, uint64_t t_us)
{
    const comm_msg_t m = {MSG_TIMER, EV_IR_APPROACH, state, t_us};
    post(&m);
}

void comm_cyw43_ready(void)
{
    if (comm_task_handle != NULL) {
        xTaskNotifyGive(comm_task_handle);
    }
}

static void set_state(comm_state_t s)
{
    if (s != comm_state) {
        comm_state = s;
        out_log("comm,%s", STATE_NAMES[s]);
    }
}

/* ---- lwIP 呼叫一律在 cyw43_arch_lwip_begin()／end() 之間 ---- */

static void mqtt_conn_cb(mqtt_client_t *c, void *arg, mqtt_connection_status_t status)
{
    (void)c;
    (void)arg;
    mqtt_conn_ok   = (status == MQTT_CONNECT_ACCEPTED); /* 斷線時也會以非 ACCEPTED 呼叫 */
    mqtt_conn_done = true;
}

static bool wifi_link_up(void)
{
    cyw43_arch_lwip_begin();
    const int s = cyw43_tcpip_link_status(&cyw43_state, CYW43_ITF_STA);
    cyw43_arch_lwip_end();
    return s == CYW43_LINK_UP;
}

static bool mqtt_up(void)
{
    cyw43_arch_lwip_begin();
    const bool up = mqtt_client_is_connected(client) != 0;
    cyw43_arch_lwip_end();
    return up;
}

static void mqtt_close(void)
{
    cyw43_arch_lwip_begin();
    mqtt_disconnect(client);
    cyw43_arch_lwip_end();
}

static void publish(const char *topic, const char *payload)
{
    cyw43_arch_lwip_begin();
    const err_t e = mqtt_client_is_connected(client)
                        ? mqtt_publish(client, topic, payload, (u16_t)strlen(payload), 0, 0, NULL, NULL)
                        : ERR_CONN;
    cyw43_arch_lwip_end();
    if (e != ERR_OK) {
        dropped++;
    }
}

/* 未連線期間的訊息直接丟棄（不累積），避免連上時一次湧出舊資料 */
static void drain_and_drop(void)
{
    comm_msg_t m;
    while (xQueueReceive(queue, &m, 0) == pdTRUE) {
        dropped++;
    }
}

static void publish_msg(const comm_msg_t *m)
{
    char buf[COMM_PAYLOAD_MAX];
    const bool ok = (m->kind == MSG_EVENT) ? mqtt_format_event(buf, sizeof buf, m->type, m->state, m->t_us)
                                           : mqtt_format_timer(buf, sizeof buf, m->state, m->t_us);
    if (ok) {
        publish(MQTT_TOPIC_EVENT, buf);
    } else {
        dropped++;
    }
}

static void current_status(mqtt_status_t *st)
{
    out_snapshot_t s;
    out_snapshot(&s);
    st->state              = s.state_known ? s.state : ST_IDLE;
    st->gate_deg           = s.gate_deg;
    st->signal             = s.signal;
    st->alarm_on           = tasks_alarm_on();
    st->t_us               = time_us_64();
    st->booted_by_watchdog = booted_by_wd;
    st->dropped            = dropped;
}

static void publish_status(void)
{
    char          buf[COMM_PAYLOAD_MAX];
    mqtt_status_t st;
    current_status(&st);
    if (mqtt_format_status(buf, sizeof buf, &st)) {
        publish(MQTT_TOPIC_STATUS, buf);
    } else {
        dropped++;
    }
}

static void publish_boot(void)
{
    char          buf[COMM_PAYLOAD_MAX];
    mqtt_status_t st;
    current_status(&st);
    if (mqtt_format_boot(buf, sizeof buf, st.state, st.t_us, booted_by_wd)) {
        publish(MQTT_TOPIC_EVENT, buf);
    } else {
        dropped++;
    }
}

static void retry_later(comm_backoff_t *bo)
{
    drain_and_drop();
    vTaskDelay(pdMS_TO_TICKS(comm_backoff_next(bo)));
}

static void comm_task(void *arg)
{
    (void)arg;
    ulTaskNotifyTake(pdTRUE, portMAX_DELAY); /* 等 HeartbeatTask 完成 cyw43_arch_init() */
    cyw43_arch_enable_sta_mode();

    ip_addr_t broker;
    if (!ipaddr_aton(COMM_MQTT_BROKER_IP, &broker)) {
        out_log("comm,bad_broker_ip"); /* comm_secrets.h 設定錯誤：停用，不影響平交道 */
        comm_state = COMM_ST_DISABLED;
        vTaskDelete(NULL);
    }
    cyw43_arch_lwip_begin();
    client = mqtt_client_new();
    cyw43_arch_lwip_end();
    if (client == NULL) {
        out_log("comm,mqtt_client_new_failed");
        comm_state = COMM_ST_DISABLED;
        vTaskDelete(NULL);
    }

    struct mqtt_connect_client_info_t ci;
    memset(&ci, 0, sizeof ci);
    ci.client_id  = COMM_CLIENT_ID;
    ci.keep_alive = COMM_MQTT_KEEPALIVE_S;

    comm_backoff_t bo;
    comm_backoff_reset(&bo);
    bool       boot_sent   = false;
    TickType_t next_status = xTaskGetTickCount();

    for (;;) {
        if (!wifi_link_up()) {
            set_state(COMM_ST_WIFI_DOWN);
            mqtt_close();
            drain_and_drop();
            const int rc = cyw43_arch_wifi_connect_timeout_ms(COMM_WIFI_SSID, COMM_WIFI_PASSWORD, COMM_WIFI_AUTH,
                                                              COMM_WIFI_TIMEOUT_MS);
            if (rc != 0) {
                out_log("comm,wifi_fail,rc=%d", rc);
                retry_later(&bo);
                continue;
            }
            char ip[16];
            cyw43_arch_lwip_begin();
            ip4addr_ntoa_r(netif_ip4_addr(netif_default), ip, sizeof ip);
            cyw43_arch_lwip_end();
            out_log("comm,wifi_ip,%s", ip);
            comm_backoff_reset(&bo);
        }

        if (!mqtt_up()) {
            set_state(COMM_ST_MQTT_DOWN);
            drain_and_drop();
            mqtt_conn_done = false;
            mqtt_conn_ok   = false;
            cyw43_arch_lwip_begin();
            const err_t e = mqtt_client_connect(client, &broker, COMM_MQTT_BROKER_PORT, mqtt_conn_cb, NULL, &ci);
            cyw43_arch_lwip_end();
            for (int i = 0; e == ERR_OK && !mqtt_conn_done && i < COMM_MQTT_CONNECT_TIMEOUT_MS / 50; i++) {
                vTaskDelay(pdMS_TO_TICKS(50));
            }
            if (e != ERR_OK || !mqtt_conn_ok) {
                mqtt_close();
                out_log("comm,mqtt_fail,err=%d", (int)e);
                retry_later(&bo);
                continue;
            }
            comm_backoff_reset(&bo);
            set_state(COMM_ST_UP);
            if (!boot_sent) { /* 開機後第一次連上：發布 BOOT */
                publish_boot();
                boot_sent = true;
            }
            next_status = xTaskGetTickCount();
        }

        /* 已連線：等事件，最多等到下一次 status */
        const TickType_t now  = xTaskGetTickCount();
        const TickType_t wait = (int32_t)(next_status - now) > 0 ? next_status - now : 0;
        comm_msg_t       m;
        if (xQueueReceive(queue, &m, wait) == pdTRUE) {
            publish_msg(&m);
            continue;
        }
        publish_status(); /* R6.2 */
        next_status += pdMS_TO_TICKS(COMM_STATUS_PERIOD_MS);
        if ((int32_t)(next_status - xTaskGetTickCount()) <= 0) { /* 落後超過一個週期：從現在重新排 */
            next_status = xTaskGetTickCount() + pdMS_TO_TICKS(COMM_STATUS_PERIOD_MS);
        }
    }
}

void comm_start(bool booted_by_watchdog)
{
    booted_by_wd = booted_by_watchdog;
    queue        = xQueueCreate(COMM_QUEUE_LEN, sizeof(comm_msg_t));
    if (queue == NULL) {
        panic("LOG,FATAL,comm_queue");
    }
    if (xTaskCreate(comm_task, "comm", 1024, NULL, PRIO_COMM, &comm_task_handle) != pdPASS) {
        panic("LOG,FATAL,task_create,comm");
    }
    comm_state = COMM_ST_STARTING;
}

#endif /* CROSSING_COMM_ENABLED */

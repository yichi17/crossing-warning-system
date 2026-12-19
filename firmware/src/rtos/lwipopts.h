/*
 * lwipopts.h — lwIP 設定（T13：pico_cyw43_arch_lwip_sys_freertos，只用 TCP／DHCP／DNS 與 MQTT client）
 *
 * R6.3：lwIP 的 tcpip task 優先權設為 1（tskIDLE_PRIORITY + 1），低於所有平交道 task 與 SafetyTask；
 * Wi-Fi 驅動 task 的優先權由 CMake 的 CYW43_TASK_PRIORITY 設定（同為 1）。
 */
#ifndef LWIPOPTS_H
#define LWIPOPTS_H

/* ---- 作業系統：FreeRTOS（NO_SYS = 0），只用 raw API（不開 socket／netconn） ---- */
#define NO_SYS                        0
#define LWIP_SOCKET                   0
#define LWIP_NETCONN                  0
#define LWIP_TCPIP_CORE_LOCKING       1
#define LWIP_TCPIP_CORE_LOCKING_INPUT 1
#define LWIP_TIMEVAL_PRIVATE          0
#define SYS_LIGHTWEIGHT_PROT          1

#define TCPIP_THREAD_PRIO             1
#define TCPIP_THREAD_STACKSIZE        1024
#define DEFAULT_THREAD_STACKSIZE      1024
#define TCPIP_MBOX_SIZE               8
#define DEFAULT_RAW_RECVMBOX_SIZE     8
#define DEFAULT_UDP_RECVMBOX_SIZE     8
#define DEFAULT_TCP_RECVMBOX_SIZE     8
#define DEFAULT_ACCEPTMBOX_SIZE       8

/* ---- 記憶體 ---- */
#define MEM_LIBC_MALLOC               0
#define MEM_ALIGNMENT                 4
#define MEM_SIZE                      8000
#define MEMP_NUM_TCP_SEG              32
#define MEMP_NUM_ARP_QUEUE            10
#define PBUF_POOL_SIZE                24
#define MEMP_NUM_SYS_TIMEOUT          (LWIP_NUM_SYS_TIMEOUT_INTERNAL + 2) /* MQTT client 的週期計時 */

/* ---- 協定 ---- */
#define LWIP_IPV4                     1
#define LWIP_IPV6                     0
#define LWIP_ARP                      1
#define LWIP_ETHERNET                 1
#define LWIP_ICMP                     1
#define LWIP_RAW                      1
#define LWIP_UDP                      1
#define LWIP_TCP                      1
#define LWIP_DHCP                     1
#define LWIP_DNS                      1
#define LWIP_TCP_KEEPALIVE            1
#define TCP_MSS                       1460
#define TCP_WND                       (8 * TCP_MSS)
#define TCP_SND_BUF                   (8 * TCP_MSS)
#define TCP_SND_QUEUELEN              ((4 * (TCP_SND_BUF) + (TCP_MSS - 1)) / (TCP_MSS))
#define DHCP_DOES_ARP_CHECK           0
#define LWIP_DHCP_DOES_ACD_CHECK      0

/* ---- netif（cyw43 驅動需要） ---- */
#define LWIP_NETIF_STATUS_CALLBACK    1
#define LWIP_NETIF_LINK_CALLBACK      1
#define LWIP_NETIF_HOSTNAME           1
#define LWIP_NETIF_TX_SINGLE_PBUF     1
#define LWIP_CHKSUM_ALGORITHM         3

/* ---- MQTT client（lwip/apps/mqtt） ---- */
#define MQTT_OUTPUT_RINGBUF_SIZE      1024
#define MQTT_REQ_MAX_IN_FLIGHT        4

/* ---- 統計與除錯：關閉 ---- */
#define MEM_STATS                     0
#define SYS_STATS                     0
#define MEMP_STATS                    0
#define LINK_STATS                    0
#define LWIP_STATS                    0
#define LWIP_DEBUG                    0

#endif /* LWIPOPTS_H */

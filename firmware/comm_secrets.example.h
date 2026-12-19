/*
 * comm_secrets.example.h — CommTask 的 Wi-Fi 帳密與 MQTT broker 位址範本（T13）
 *
 * 使用方式：複製成 firmware/comm_secrets.h（已列在 .gitignore，不會 commit），填入實際值後重新執行
 *   cmake -S firmware -B build -DPICO_BOARD=pico2_w && cmake --build build
 * 沒有 comm_secrets.h 時編出不含網路功能的版本（CommTask 停用，LOG,alive 顯示 comm=disabled）。
 */
#ifndef COMM_SECRETS_H
#define COMM_SECRETS_H

#define COMM_WIFI_SSID        "your-hotspot-ssid"
#define COMM_WIFI_PASSWORD    "your-hotspot-password"
#define COMM_MQTT_BROKER_IP   "192.168.0.10" /* 筆電在熱點上的 IP（ipconfig getifaddr en0） */
#define COMM_MQTT_BROKER_PORT 1883

/* 熱點若為 WPA3 限定請改為 CYW43_AUTH_WPA3_WPA2_AES_PSK；預設 WPA2 */
/* #define COMM_WIFI_AUTH CYW43_AUTH_WPA2_AES_PSK */

#endif /* COMM_SECRETS_H */

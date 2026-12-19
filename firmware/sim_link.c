// sim_link.c — 模擬器 ↔ Pico 序列埠通訊實作（Pico SDK，USB CDC stdio）
#include "sim_link.h"

#include <stdio.h>
#include <string.h>
#include "pico/stdlib.h"

#define LINE_MAX 48   // 單行最大長度（不含 '\n'），超過整行丟棄

static sim_event_sink_t event_sink = NULL;

static char line_buf[LINE_MAX + 1];
static size_t line_len = 0;
static bool line_overflow = false;

// 光束上一次狀態：A、E、X；初始視為「通」（0）
static uint8_t beam_prev[3] = {0, 0, 0};

static uint32_t rx_ok = 0;
static uint32_t rx_dropped = 0;

// ---------- 小工具 ----------

// 解析純十進位無號整數；空字串、非數字、超出 max 都視為失敗
static bool parse_uint(const char *s, uint32_t max, uint32_t *out) {
    if (s == NULL || *s == '\0') return false;
    uint32_t v = 0;
    for (; *s; s++) {
        if (*s < '0' || *s > '9') return false;
        uint32_t d = (uint32_t)(*s - '0');
        if (d > max || v > (max - d) / 10) return false;   // 溢位或超出上限
        v = v * 10 + d;
    }
    *out = v;
    return true;
}

// 以 ',' 切割，最多 max_fields 欄；回傳欄位數，欄位過多回傳 -1
static int split_fields(char *s, char *fields[], int max_fields) {
    int n = 0;
    fields[n++] = s;
    for (; *s; s++) {
        if (*s == ',') {
            if (n >= max_fields) return -1;
            *s = '\0';
            fields[n++] = s + 1;
        }
    }
    return n;
}

static void emit(event_type_t type, uint32_t value) {
    if (event_sink == NULL) return;
    event_t ev = { .type = type, .value = value, .t_us = time_us_64() };
    event_sink(&ev);
}

// ---------- 各訊息處理，成功回傳 true ----------

static bool handle_ir(char *f[], int n) {
    if (n != 3 || strlen(f[1]) != 1) return false;
    int idx;
    event_type_t type;
    switch (f[1][0]) {
        case 'A': idx = 0; type = EV_IR_APPROACH; break;
        case 'E': idx = 1; type = EV_IR_ENTRY;    break;
        case 'X': idx = 2; type = EV_IR_EXIT;     break;
        default: return false;
    }
    uint32_t v;
    if (!parse_uint(f[2], 1, &v)) return false;

    // A、E：通 → 遮斷（列車到達）時產生事件；
    // X：遮斷 → 通（車尾通過、列車完全離開）時產生，柵欄才不會在列車仍在平交道上時升起
    bool fire = (idx == 2) ? (beam_prev[idx] == 1 && v == 0)
                           : (beam_prev[idx] == 0 && v == 1);
    if (fire) emit(type, 0);
    beam_prev[idx] = (uint8_t)v;
    return true;
}

static bool handle_tof(char *f[], int n) {
    uint32_t mm;
    if (n != 2 || !parse_uint(f[1], 65535, &mm)) return false;
    emit(EV_TOF_SAMPLE, mm);
    return true;
}

static bool handle_ping(char *f[], int n) {
    uint32_t seq;
    if (n != 2 || !parse_uint(f[1], 0xFFFFFFFFu, &seq)) return false;
    printf("PONG,%lu\n", (unsigned long)seq);
    return true;
}

static void process_line(char *line) {
    char *f[4];
    int n = split_fields(line, f, 4);
    bool ok = false;

    if (n > 0) {
        if      (strcmp(f[0], "IR") == 0)   ok = handle_ir(f, n);
        else if (strcmp(f[0], "TOF") == 0)  ok = handle_tof(f, n);
        else if (strcmp(f[0], "PING") == 0) ok = handle_ping(f, n);
    }

    if (ok) rx_ok++;
    else    rx_dropped++;
}

// ---------- 公開函式 ----------

void sim_link_init(sim_event_sink_t sink) {
    event_sink = sink;
    line_len = 0;
    line_overflow = false;
    memset(beam_prev, 0, sizeof beam_prev);
    rx_ok = rx_dropped = 0;
}

void sim_link_feed_char(char c) {
    if (c == '\r') return;                 // 容許 CRLF

    if (c == '\n') {
        if (line_overflow) {
            rx_dropped++;                  // 過長的行整行丟棄
        } else if (line_len > 0) {
            line_buf[line_len] = '\0';
            process_line(line_buf);
        }                                  // 空行忽略
        line_len = 0;
        line_overflow = false;
        return;
    }

    if (line_overflow) return;
    if (line_len >= LINE_MAX) {            // 超長：丟到下一個 '\n' 為止
        line_overflow = true;
        return;
    }
    line_buf[line_len++] = c;
}

void sim_link_poll(void) {
    int c;
    while ((c = getchar_timeout_us(0)) != PICO_ERROR_TIMEOUT) {
        sim_link_feed_char((char)c);
    }
}

void sim_link_send_state(const char *name) {
    printf("STATE,%s\n", name);
}

void sim_link_send_gate(uint8_t deg) {
    printf("GATE,%u\n", (unsigned)deg);
}

void sim_link_send_lamp(bool left, bool right) {
    printf("LAMP,%d,%d\n", left ? 1 : 0, right ? 1 : 0);
}

void sim_link_send_signal(hw_signal_t color) {
    const char *s = (color == HW_SIG_RED)   ? "R"
                  : (color == HW_SIG_GREEN) ? "G"
                  :                           "OFF";
    printf("SIG,%s\n", s);
}

void sim_link_send_evt(const char *name, uint64_t t_us) {
    printf("EVT,%s,%llu\n", name, (unsigned long long)t_us);
}

uint32_t sim_link_rx_ok_count(void)      { return rx_ok; }
uint32_t sim_link_rx_dropped_count(void) { return rx_dropped; }

// sim_link.h — 模擬器 ↔ Pico 序列埠通訊（B：吳柏霖）
// 協定：每筆訊息一行 ASCII，以 '\n' 結尾，欄位以 ',' 分隔；無法辨識的訊息一律丟棄。
//
// 模擬器 → Pico：IR,<A|E|X>,<0|1>   TOF,<mm>   PING,<seq>
//                IR 事件：A、E 在 0→1（遮斷）時產生；X 在 1→0（車尾通過、列車完全離開）時產生 EV_IR_EXIT
// Pico → 模擬器：STATE,<name>  GATE,<deg>  LAMP,<0|1>,<0|1>  SIG,<R|G|OFF>
//                EVT,<name>,<t_us>  PONG,<seq>
#ifndef SIM_LINK_H
#define SIM_LINK_H

#include <stdbool.h>
#include <stdint.h>
#include "events.h"
#include "hw_io.h"   // hw_signal_t

// 事件出口：sim_link 解析出事件後呼叫它。
// FreeRTOS 整合時，由 C 提供一個把事件 xQueueSend 到 CrossingTask 佇列的函式。
typedef void (*sim_event_sink_t)(const event_t *ev);

void sim_link_init(sim_event_sink_t sink);

// 讀取序列埠目前所有可用字元，處理完整的行。不會阻塞。
// 請在同一個 task（或主迴圈）中週期性呼叫，例如每 1~5 ms。
void sim_link_poll(void);

// 逐字元餵入（sim_link_poll 內部使用；也方便測試）。
void sim_link_feed_char(char c);

// ---- 輸出：狀態改變時呼叫 ----
// 注意：若多個 task 會呼叫下列函式，需由呼叫端以 mutex 保護，避免兩行訊息交錯。
void sim_link_send_state(const char *name);
void sim_link_send_gate(uint8_t deg);
void sim_link_send_lamp(bool left, bool right);
void sim_link_send_signal(hw_signal_t color);
void sim_link_send_evt(const char *name, uint64_t t_us);

// ---- 統計（除錯用）----
uint32_t sim_link_rx_ok_count(void);       // 成功解析的訊息數
uint32_t sim_link_rx_dropped_count(void);  // 被丟棄的訊息數（格式錯誤、過長）

#endif // SIM_LINK_H

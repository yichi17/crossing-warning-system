/*
 * out.h — 輸出層（R7.1），設計見 design.md 第 3 節
 *
 * 韌體中唯一驅動實體元件與寫入 USB 序列埠的地方：
 *   - 狀態類輸出（柵欄、警示燈、號誌）在同一個臨界區內同時呼叫 hw_io（實體）與
 *     sim_link（模擬器），使兩者一致，並記住目前的值供 out_resend_all() 定期重送
 *     （docs/protocol.md：狀態類訊息除了改變時送出，也要定期重送）。
 *   - 序列埠的所有輸出入（含 sim_link_poll() 內回覆的 PONG 與 LOG）共用一把 mutex，
 *     避免多個 task 的訊息交錯成同一行。
 *
 * 使用限制：
 *   - 只能在 task 中呼叫，不可在 ISR 中呼叫（N2：mutex 會阻塞）。
 *   - 排程器啟動前也可呼叫（開機時的初始輸出）：此時只有一個執行緒，不上鎖。
 *   - mutex 為非遞迴：sim_link 的事件出口（sim_link_init 註冊的 sink）在 out_serial_poll()
 *     持有 mutex 時被呼叫，sink 內不可再呼叫 out_*，只能把事件送進佇列。
 */
#ifndef OUT_H
#define OUT_H

#include <stdbool.h>
#include <stdint.h>

#include "crossing_fsm.h" /* fsm_state_t、fsm_state_name、fsm_event_name */
#include "events.h"
#include "hw_io.h"

/* 開機時、排程器啟動前呼叫一次：建立 mutex、呼叫 hw_init()（柵欄升起、燈號與警鈴關）。
 * 不送出任何序列埠訊息；sim_link_init() 由呼叫端另外呼叫（需要事件出口）。 */
void out_init(void);

/* ---- 狀態類：實體與模擬器同時更新（R7.1） ---- */
void out_state(fsm_state_t s);        /* STATE,<name>；模擬器專用，沒有實體元件 */
void out_gate(uint8_t deg);           /* hw_gate_set + GATE,<deg>；GateTask 每走一步呼叫一次 */
void out_lamp(bool left, bool right); /* hw_lamp_set + LAMP,<l>,<r>；AlarmTask 每次切換呼叫 */
void out_signal(hw_signal_t s);       /* hw_signal_set + SIG,<R|G|OFF> */
void out_buzzer(bool on);             /* 只驅動實體：協定沒有警鈴訊息，模擬器以 LAMP 是否閃爍推知（R1.2）；
                                         編譯時定義 CROSSING_MUTE_BUZZER 則一律關閉（開發用） */

/* ---- 事件與除錯 ---- */
void out_evt(event_type_t type, uint64_t t_us); /* EVT,<name>,<t_us>（R8.1）；EV_TOF_SAMPLE 不送 */
void out_log(const char *fmt, ...)              /* LOG,<文字>；換行字元改為空白，過長截斷 */
    __attribute__((format(printf, 1, 2)));

/* ---- 目前輸出值的快照（T13：CommTask 的 crossing/status） ---- */
typedef struct {
    bool        state_known; /* 尚未送過 STATE 時為 false，state 無意義 */
    fsm_state_t state;
    uint8_t     gate_deg;
    bool        lamp_left, lamp_right;
    hw_signal_t signal;
} out_snapshot_t;
void out_snapshot(out_snapshot_t *s); /* 在臨界區內複製輸出層記住的目前值；不送出任何訊息 */

/* ---- 序列埠 ---- */
void out_resend_all(void);  /* 在同一個臨界區內重送 STATE（已送過時）、GATE、LAMP、SIG 的目前值；不呼叫 hw_io */
void out_serial_poll(void); /* 持有 mutex 呼叫 sim_link_poll()，讓 PONG 也受保護 */

#endif /* OUT_H */

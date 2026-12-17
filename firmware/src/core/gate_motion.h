/*
 * gate_motion.h — 柵欄平順移動（R2.3）
 *
 * GateTask 每 GATE_STEP_MS 呼叫一次 gate_next_deg()，朝目標移動 GATE_STEP_DEG，
 * 最後一步停在目標上、不超過。純 C，可在電腦上測試（N1）。
 */
#ifndef GATE_MOTION_H
#define GATE_MOTION_H

#include <stdint.h>

/* 回傳下一步的角度；已在目標時回傳目標本身。升起、放下兩個方向皆可。 */
uint8_t gate_next_deg(uint8_t cur, uint8_t target);

#endif /* GATE_MOTION_H */

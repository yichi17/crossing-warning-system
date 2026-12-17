/* gate_motion.c — 柵欄平順移動（R2.3），說明見 gate_motion.h */
#include "gate_motion.h"

#include "config.h"

uint8_t gate_next_deg(uint8_t cur, uint8_t target)
{
    if (cur < target) {
        return (target - cur > GATE_STEP_DEG) ? (uint8_t)(cur + GATE_STEP_DEG) : target;
    }
    if (cur > target) { /* 以差值比較，避免 cur - GATE_STEP_DEG 在 uint8_t 下溢 */
        return (cur - target > GATE_STEP_DEG) ? (uint8_t)(cur - GATE_STEP_DEG) : target;
    }
    return target;
}

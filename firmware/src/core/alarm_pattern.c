/* alarm_pattern.c — 警示燈與警鈴的輸出樣式（R1.2、R1.3），說明見 alarm_pattern.h */
#include "alarm_pattern.h"

alarm_output_t alarm_pattern(bool alarm_on, uint32_t phase)
{
    alarm_output_t o = {false, false, false};
    if (alarm_on) { /* R1.2：左右交替、警鈴持續 */
        const bool left_turn = (phase % 2u) == 0u;
        o.lamp_left          = left_turn;
        o.lamp_right         = !left_turn;
        o.buzzer             = true;
    } /* R1.3：關閉時全關 */
    return o;
}

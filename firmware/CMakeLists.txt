# firmware/CMakeLists.txt — Pico 2 W 韌體建置
#
# 編譯（需設定 PICO_SDK_PATH、FREERTOS_KERNEL_PATH，PATH 中要有 arm-none-eabi-gcc）：
#   cmake -S firmware -B build -DPICO_BOARD=pico2_w && cmake --build build
# 產出：build/crossing.uf2
#
# 電腦端單元測試另見 firmware/test/CMakeLists.txt（不使用本檔）。
cmake_minimum_required(VERSION 3.13)

# 兩個 import 檔必須在 project() 之前
include(pico_sdk_import.cmake)          # 由 PICO_SDK_PATH 找到 Pico SDK
include(FreeRTOS_Kernel_import.cmake)   # 由 FREERTOS_KERNEL_PATH 找到 FreeRTOS，pico2_w 選用 RP2350_ARM_NTZ port

project(crossing C CXX ASM)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)

pico_sdk_init()

# ---- core：純 C 邏輯（與電腦端測試編譯同一批檔案，N1） ----
add_library(crossing_core STATIC
  src/core/crossing_fsm.c
  src/core/obstacle_filter.c
  src/core/tof_monitor.c
  src/core/gate_motion.c
  src/core/alarm_pattern.c
  src/core/button_hold.c
  src/core/task_watch.c
  src/core/safety_policy.c
  src/core/mqtt_format.c
  src/core/comm_backoff.c
)
target_include_directories(crossing_core PUBLIC
  ${CMAKE_CURRENT_LIST_DIR}/src/core
  ${CMAKE_CURRENT_LIST_DIR}/include  # 共用介面 events.h、hw_io.h
)
target_compile_options(crossing_core PRIVATE -Wall -Wextra -Wpedantic)

# ---- 韌體主程式 ----
add_executable(crossing
  src/rtos/main.c
  src/rtos/out.c                     # 輸出層（R7.1）
  src/rtos/tasks.c                   # 主要 tasks
  src/rtos/event_queue.c             # 事件佇列與投遞函式
  src/rtos/safety.c                  # SafetyTask 與 watchdog
  src/rtos/comm.c                    # CommTask：Wi-Fi + MQTT
  src/hal/hw_io.c                    # 實體元件驅動
  src/hal/sim_link.c                 # 模擬器序列埠通訊
)
target_include_directories(crossing PRIVATE
  ${CMAKE_CURRENT_LIST_DIR}/src/rtos # FreeRTOSConfig.h
  ${CMAKE_CURRENT_LIST_DIR}/include  # events.h、hw_io.h、sim_link.h
)
# 只對本專案的檔案開警告；SDK 與 FreeRTOS 的原始碼不受影響
set_source_files_properties(src/rtos/main.c src/rtos/out.c src/rtos/tasks.c src/rtos/event_queue.c src/rtos/safety.c src/rtos/comm.c src/hal/hw_io.c src/hal/sim_link.c
  PROPERTIES COMPILE_OPTIONS "-Wall;-Wextra")
target_link_libraries(crossing PRIVATE
  crossing_core
  pico_stdlib
  hardware_pwm                       # hw_io.c：伺服 PWM
  hardware_clocks                    # hw_io.c：clock_get_hz
  hardware_watchdog                  # safety.c、main.c
  pico_cyw43_arch_lwip_sys_freertos  # 板載 LED、Wi-Fi 與 lwIP（tcpip task 跑在 FreeRTOS 上）
  pico_lwip_mqtt                     # lwIP MQTT client
  FreeRTOS-Kernel-Heap4
)

# R6.3：Wi-Fi 驅動 task 的優先權預設為 tskIDLE_PRIORITY + 4（高於 Gate／Alarm／SafetyTask），
# 降為 1，與 lwIP tcpip task（lwipopts.h 的 TCPIP_THREAD_PRIO）同為最低
target_compile_definitions(crossing PRIVATE CYW43_TASK_PRIORITY=1)

# Wi-Fi 帳密與 broker 位址放在不 commit 的 firmware/comm_secrets.h（範本：comm_secrets.example.h）。
# 檔案不存在時編出不含網路功能的版本（CommTask 停用），平交道功能不變
# 檢查用：可用 -DCROSSING_COMM_SECRETS=<路徑> 指定其他檔案（例如以範本確認啟用版本能編譯）
set(CROSSING_COMM_SECRETS ${CMAKE_CURRENT_LIST_DIR}/comm_secrets.h CACHE FILEPATH "CommTask 的 Wi-Fi／broker 設定檔")
if(EXISTS ${CROSSING_COMM_SECRETS})
  target_compile_definitions(crossing PRIVATE CROSSING_COMM_ENABLED=1
    CROSSING_COMM_SECRETS_FILE="${CROSSING_COMM_SECRETS}")
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${CROSSING_COMM_SECRETS})
  message(STATUS "CommTask：使用 ${CROSSING_COMM_SECRETS}")
else()
  message(WARNING "找不到 firmware/comm_secrets.h：CommTask 停用（不發布 MQTT）。需要 MQTT 時複製 comm_secrets.example.h 並填入帳密")
endif()

# 開發用：桌上測試時關閉警鈴（cmake -DCROSSING_MUTE_BUZZER=ON）。預設關；Demo 與量測一律用正式版本
option(CROSSING_MUTE_BUZZER "開發用：out_buzzer() 一律關閉警鈴" OFF)
if(CROSSING_MUTE_BUZZER)
  target_compile_definitions(crossing PRIVATE CROSSING_MUTE_BUZZER=1)
  message(WARNING "CROSSING_MUTE_BUZZER=ON：警鈴已靜音，僅供開發；Demo 前請以 -DCROSSING_MUTE_BUZZER=OFF 重新設定")
endif()

# 測試用：一般開機 15 秒後 CrossingTask 停住，驗證心跳逾時 → watchdog 重新開機 → FAILSAFE（R5.2、R5.3）。
# 預設關；只在獨立的建置目錄使用：cmake -S firmware -B build-stuck -DPICO_BOARD=pico2_w -DCROSSING_TEST_STUCK_TASK=ON
option(CROSSING_TEST_STUCK_TASK "測試用：一般開機 15 秒後 CrossingTask 停住" OFF)
if(CROSSING_TEST_STUCK_TASK)
  target_compile_definitions(crossing PRIVATE CROSSING_TEST_STUCK_TASK=1)
  message(WARNING "CROSSING_TEST_STUCK_TASK=ON：開機 15 秒後會故意讓 CrossingTask 停住，僅供測試，不可用於 Demo")
endif()

pico_enable_stdio_usb(crossing 1)    # design.md 第 4 節：USB stdio 開
pico_enable_stdio_uart(crossing 0)   #                    UART stdio 關
pico_add_extra_outputs(crossing)     # 產生 crossing.uf2、.hex、.bin、.dis

# ---- 接線測試韌體：只用 hw_io，不含 FreeRTOS 與狀態機 ----
# 產出 build/crossing_hwtest.uf2；依序驅動每個元件並從 USB 序列埠說明應看到的結果
add_executable(crossing_hwtest
  src/hwtest/hwtest_main.c
  src/hal/hw_io.c
)
target_include_directories(crossing_hwtest PRIVATE ${CMAKE_CURRENT_LIST_DIR}/include)
set_source_files_properties(src/hwtest/hwtest_main.c
  PROPERTIES COMPILE_OPTIONS "-Wall;-Wextra")
target_link_libraries(crossing_hwtest PRIVATE
  pico_stdlib
  hardware_pwm
  hardware_clocks
)
pico_enable_stdio_usb(crossing_hwtest 1)
pico_enable_stdio_uart(crossing_hwtest 0)
pico_add_extra_outputs(crossing_hwtest)

# firmware/CMakeLists.txt — Pico 2 W 韌體建置（T9）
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
)
target_include_directories(crossing_core PUBLIC
  ${CMAKE_CURRENT_LIST_DIR}/src/core
  ${CMAKE_CURRENT_LIST_DIR}          # events.h、hw_io.h
)
target_compile_options(crossing_core PRIVATE -Wall -Wextra -Wpedantic)

# ---- 韌體主程式 ----
add_executable(crossing
  src/rtos/main.c
  src/rtos/out.c                     # 輸出層（R7.1）；T11 起由各 task 呼叫
  hw_io.c                            # 吳柏霖交付
  sim_link.c                         # 吳柏霖交付
)
target_include_directories(crossing PRIVATE
  ${CMAKE_CURRENT_LIST_DIR}/src/rtos # FreeRTOSConfig.h
  ${CMAKE_CURRENT_LIST_DIR}
)
# 只對本專案的檔案開警告；SDK 與 FreeRTOS 的原始碼不受影響
set_source_files_properties(src/rtos/main.c src/rtos/out.c hw_io.c sim_link.c
  PROPERTIES COMPILE_OPTIONS "-Wall;-Wextra")
target_link_libraries(crossing PRIVATE
  crossing_core
  pico_stdlib
  hardware_pwm                       # hw_io.c：伺服 PWM
  hardware_clocks                    # hw_io.c：clock_get_hz
  pico_cyw43_arch_sys_freertos       # 板載 LED 經 CYW43 控制；T13 改為 pico_cyw43_arch_lwip_sys_freertos
  FreeRTOS-Kernel-Heap4
)

# pico_cyw43_arch_sys_freertos 不設定 CYW43_LWIP，而 cyw43-driver 未設定時預設為 1（需要 lwIP）；
# T13 改用 lwip_sys_freertos 時由 SDK 設為 1，屆時移除此行
target_compile_definitions(crossing PRIVATE CYW43_LWIP=0)

pico_enable_stdio_usb(crossing 1)    # design.md 第 4 節：USB stdio 開
pico_enable_stdio_uart(crossing 0)   #                    UART stdio 關
pico_add_extra_outputs(crossing)     # 產生 crossing.uf2、.hex、.bin、.dis

# ---- 接線測試韌體（T9a）：只用 hw_io，不含 FreeRTOS 與狀態機 ----
# 產出 build/crossing_hwtest.uf2；依序驅動每個元件並從 USB 序列埠說明應看到的結果
add_executable(crossing_hwtest
  src/hwtest/hwtest_main.c
  hw_io.c
)
target_include_directories(crossing_hwtest PRIVATE ${CMAKE_CURRENT_LIST_DIR})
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

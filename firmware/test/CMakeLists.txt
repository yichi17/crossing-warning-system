# 電腦端單元測試（只用主機的 C 編譯器，不引入 Pico SDK / FreeRTOS）
#   cmake -S firmware/test -B build-host && cmake --build build-host && ctest --test-dir build-host --output-on-failure
cmake_minimum_required(VERSION 3.20)
project(crossing_host_tests C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)

include(FetchContent)
FetchContent_Declare(
  unity
  GIT_REPOSITORY https://github.com/ThrowTheSwitch/Unity.git
  GIT_TAG        v2.6.1
  GIT_SHALLOW    TRUE
)
FetchContent_MakeAvailable(unity)

enable_testing()

set(FIRMWARE_DIR ${CMAKE_CURRENT_SOURCE_DIR}/..)

# core 原始碼：新增 .c 檔時自動納入，不需修改本檔
file(GLOB CORE_SOURCES CONFIGURE_DEPENDS ${FIRMWARE_DIR}/src/core/*.c)

# 每個測試檔編成一支獨立執行檔，可用 ctest -R <名稱> 單獨執行。
# include 路徑刻意不含 Pico SDK / FreeRTOS：core 若誤用這些標頭會直接編譯失敗。
function(crossing_add_test name)
  add_executable(${name} ${CMAKE_CURRENT_SOURCE_DIR}/${name}.c ${CORE_SOURCES})
  target_include_directories(${name} PRIVATE
    ${FIRMWARE_DIR}/src/core
    ${FIRMWARE_DIR}             # 共用介面 events.h、hw_io.h
  )
  target_compile_options(${name} PRIVATE -Wall -Wextra -Wpedantic)
  target_link_libraries(${name} PRIVATE unity)
  add_test(NAME ${name} COMMAND ${name})
endfunction()

crossing_add_test(test_sanity)
crossing_add_test(test_obstacle_filter)
crossing_add_test(test_tof_monitor)
crossing_add_test(test_crossing_fsm)

# Fake-console firmware for Raspberry Pi Pico W.
# Stage J: response-aware single-port console test harness.

cmake_minimum_required(VERSION 3.13)

set(CMAKE_C_STANDARD 11)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

# == DO NOT EDIT THE FOLLOWING LINES for the Raspberry Pi Pico VS Code Extension to work ==
if(WIN32)
    set(USERHOME $ENV{USERPROFILE})
else()
    set(USERHOME $ENV{HOME})
endif()
set(sdkVersion 2.2.0)
set(toolchainVersion 14_2_Rel1)
set(picotoolVersion 2.2.0-a4)
set(picoVscode ${USERHOME}/.pico-sdk/cmake/pico-vscode.cmake)
if (EXISTS ${picoVscode})
    include(${picoVscode})
endif()
# ====================================================================================

set(PICO_BOARD pico_w CACHE STRING "Board type")

include(pico_sdk_import.cmake)

project(fake_console C CXX ASM)

pico_sdk_init()

add_executable(fake_console
    fake_console.c
)

pico_generate_pio_header(fake_console ${CMAKE_CURRENT_LIST_DIR}/joybus_cmd_tx.pio)
pico_generate_pio_header(fake_console ${CMAKE_CURRENT_LIST_DIR}/joybus_cmd_tx_stream.pio)
pico_generate_pio_header(fake_console ${CMAKE_CURRENT_LIST_DIR}/joybus_controller_reply.pio)

pico_set_program_name(fake_console "fake_console")
pico_set_program_version(fake_console "0.2")

pico_enable_stdio_uart(fake_console 0)
pico_enable_stdio_usb(fake_console 1)

target_link_libraries(fake_console
    pico_stdlib
    hardware_pio
)

target_include_directories(fake_console PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}
)

pico_add_extra_outputs(fake_console)

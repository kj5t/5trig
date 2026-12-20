cmake_minimum_required(VERSION 3.13)

# Must come before project(): sets up the Pico SDK toolchain.
include(pico_sdk_import.cmake)

project(acc_scope C CXX ASM)
set(CMAKE_C_STANDARD 11)

pico_sdk_init()

add_executable(acc_scope
    src/main.c
    src/usb_descriptors.c
)

target_include_directories(acc_scope PRIVATE src)

target_link_libraries(acc_scope PRIVATE
    pico_stdlib
    pico_unique_id
    hardware_dma
    hardware_spi
    hardware_uart
    tinyusb_device
)

# USB is driven directly through TinyUSB and UART0 is the CNT line, so
# neither may be claimed by stdio.
pico_enable_stdio_usb(acc_scope 0)
pico_enable_stdio_uart(acc_scope 0)

pico_add_extra_outputs(acc_scope)

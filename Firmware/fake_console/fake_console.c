// fake_console.c - Stage A: minimal N64 fake-console command sender.
//
// Sends Joybus command 0x00 (identify) once every 500 ms on GPIO15, using the
// console command-TX PIO. Bridge is passive in Stage A; we only verify the
// command WAVEFORM on the logic analyzer. No RX of the bridge's reply yet.
//
// BOARD: Raspberry Pi Pico W. Build with PICO_BOARD=pico_w.
//   NOTE: the Pico W onboard LED is on the CYW43 chip, NOT GPIO25. This program
//   uses NO onboard LED, so we avoid cyw43 entirely. Joybus uses a normal GPIO.
//
// Command byte is fed LEFT-JUSTIFIED: the PIO shifts out the top 8 bits
// (bits 31..24) MSB-first, so we put the command in the high byte: cmd << 24.

#include <stdio.h>
#include <stdint.h>
#include "pico/stdlib.h"
#include "pico/stdio_usb.h"
#include "hardware/pio.h"
#include "hardware/clocks.h"
#include "joybus_cmd_tx.pio.h"

#define DATA_PIN 15

#define CMD_IDENTIFY 0x00
#define CMD_RESET    0xFF
#define CMD_POLL     0x01

static PIO  pio = pio0;
static uint sm  = 0;

static void send_command(uint8_t cmd) {
    // left-justify: command occupies bits 31..24, the PIO shifts MSB-first
    pio_sm_put_blocking(pio, sm, ((uint32_t)cmd) << 24);
}

int main() {
    stdio_init_all();
    stdio_set_translate_crlf(&stdio_usb, false);

    uint offset = pio_add_program(pio, &joybus_cmd_tx_program);

    pio_gpio_init(pio, DATA_PIN);
    // External 1k pull-up holds the shared Joybus line HIGH.
    // gpio_pull_up(DATA_PIN);
    pio_sm_set_pins_with_mask(pio, sm, 0, 1u << DATA_PIN);     // preload value LOW
    pio_sm_set_pindirs_with_mask(pio, sm, 0, 1u << DATA_PIN);  // start as input (Hi-Z)

    pio_sm_config c = joybus_cmd_tx_program_get_default_config(offset);
    sm_config_set_set_pins(&c, DATA_PIN, 1);
    sm_config_set_out_shift(&c, false, false, 32); // shift LEFT (MSB first), no autopull
    sm_config_set_clkdiv(&c, (float)clock_get_hz(clk_sys) / 8000000.0f); // 8 MHz
    pio_sm_init(pio, sm, offset, &c);
    pio_sm_set_enabled(pio, sm, true);

    // Stage A -  send 0x00 every 500ms
    // uint32_t n = 0;
    // while (true) {
    //     send_command(CMD_IDENTIFY);               // 0x00 every 500 ms
    //     printf("TX cmd=0x%02X  (#%lu)\n", CMD_IDENTIFY, (unsigned long)n++);
    //     sleep_ms(500);
    // }

    // uint32_t n = 0;

    // while (true) {
    //     send_command(CMD_IDENTIFY);
    //     printf("TX cmd=0x%02X  (#%lu)\n",
    //         CMD_IDENTIFY, (unsigned long)n++);
    //     sleep_ms(500);

    //     send_command(CMD_RESET);
    //     printf("TX cmd=0x%02X  (#%lu)\n",
    //         CMD_RESET, (unsigned long)n++);
    //     sleep_ms(500);

    //     send_command(CMD_POLL);
    //     printf("TX cmd=0x%02X  (#%lu)\n",
    //         CMD_POLL, (unsigned long)n++);
    //     sleep_ms(500);
    // }

    uint32_t poll_count = 0;

    // Bridge and USB devices ko startup ka time do.
    sleep_ms(1000);

    // Real console ki tarah pehle controller identify karo.
    send_command(CMD_IDENTIFY);
    printf("TX initial identify cmd=0x00\n");

    sleep_ms(20);

    // Then controller ko approximately 60 Hz par continuously poll karo.
    while (true) {
        send_command(CMD_POLL);
        poll_count++;

        // Serial spam kam rakhne ke liye once per second print.
        if ((poll_count % 60u) == 0u) {
            printf("TX polls=%lu\n", (unsigned long)poll_count);
        }

        sleep_us(16667);   // approximately 60 polls per second
    }
}

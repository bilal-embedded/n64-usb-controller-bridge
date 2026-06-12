// joybus_waveform_test.c — Phase 2
// Sends the N64 identify reply 0x05 0x00 0x01 as joybus bits once per second.
// Verify on DSLogic against checks V1–V6.

#include "pico/stdlib.h"
#include "hardware/pio.h"
#include "hardware/clocks.h"
#include "joybus_tx.pio.h"

#define DATA_PIN 15   // GPIO15 -> DSLogic CH0, plus 1k pull-up to 3V3

int main() {
    PIO pio = pio0;
    uint sm = 0;
    uint offset = pio_add_program(pio, &joybus_tx_program);

    // Hand the pin to PIO, value LOW, direction INPUT (= released/idle HIGH)
    pio_gpio_init(pio, DATA_PIN);
    gpio_pull_up(DATA_PIN);  // weak internal backup; the external 1k does the real work
    pio_sm_set_pins_with_mask(pio, sm, 0, 1u << DATA_PIN);     // output value = LOW, forever
    pio_sm_set_pindirs_with_mask(pio, sm, 0, 1u << DATA_PIN);  // start released

    pio_sm_config c = joybus_tx_program_get_default_config(offset);
    sm_config_set_set_pins(&c, DATA_PIN, 1);          // 'set pindirs' targets our pin
    sm_config_set_out_shift(&c, false, false, 32);    // shift LEFT = MSB first, no autopull

    // SM must run at exactly 8 MHz (joybus_tx.pio assumes 1 us = 8 cycles)
    float div = (float)clock_get_hz(clk_sys) / 8000000.0f;
    sm_config_set_clkdiv(&c, div);

    pio_sm_init(pio, sm, offset, &c);
    pio_sm_set_enabled(pio, sm, true);

    while (true) {
        // 0x05 0x00 0x01 packed MSB-first into bits 31..8
        pio_sm_put_blocking(pio, sm, 0x050001u << 8);
        sleep_ms(1000);
    }
}
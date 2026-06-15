// bridge_test.c - v2: single-Pico bridge with INSTANT change reporting.
//
// Change vs v1: when port-0 state actually CHANGES, the Pico prints a
// "CHG p0=..." line immediately (not on the 1-second timer). This removes
// the misleading reporting lag and lets latency_test.py measure round-trip.
// The 1-second heartbeat now only reports counters (ok/bad), not reaction.

#include <stdio.h>
#include <string.h>
#include "pico/stdlib.h"
#include "pico/stdio_usb.h"
#include "hardware/pio.h"
#include "hardware/clocks.h"
#include "joybus_tx32.pio.h"

#define DATA_PIN 15
#define MAGIC0 'U'
#define MAGIC1 'P'
#define MSG_CONTROLLER_STATE 0x10

static uint8_t port_state[4][4];
static uint8_t rx_buf[300];
static int     rx_len = 0;
static uint32_t pkt_ok = 0, pkt_bad = 0;

static uint16_t crc16_ccitt(const uint8_t *d, int len) {
    uint16_t crc = 0xFFFF;
    for (int i = 0; i < len; i++) {
        crc ^= (uint16_t)d[i] << 8;
        for (int b = 0; b < 8; b++)
            crc = (crc & 0x8000) ? (crc << 1) ^ 0x1021 : (crc << 1);
    }
    return crc;
}

static int cobs_decode(const uint8_t *in, int len, uint8_t *out) {
    int i = 0, oi = 0;
    while (i < len) {
        uint8_t code = in[i++];
        if (code == 0 || i + code - 1 > len) return -1;
        for (int j = 1; j < code; j++) out[oi++] = in[i++];
        if (code != 0xFF && i < len) out[oi++] = 0;
    }
    return oi;
}

static void handle_frame(const uint8_t *f, int len) {
    if (len < 12 || f[0] != MAGIC0 || f[1] != MAGIC1) { pkt_bad++; return; }
    uint8_t hlen = f[3];
    if (hlen != 12 || len < hlen + 2) { pkt_bad++; return; }
    uint16_t plen = (uint16_t)f[10] | ((uint16_t)f[11] << 8);
    if (len != hlen + plen + 2) { pkt_bad++; return; }

    uint16_t rx_crc = ((uint16_t)f[len - 2] << 8) | f[len - 1];
    if (crc16_ccitt(f, len - 2) != rx_crc) { pkt_bad++; return; }

    uint8_t type = f[4];
    uint8_t port = f[7] & 0x03;

    if (type == MSG_CONTROLLER_STATE && plen == 4) {
        if (memcmp(port_state[port], &f[hlen], 4) != 0) {   // changed?
            memcpy(port_state[port], &f[hlen], 4);
            if (port == 0) {                                // instant report
                printf("CHG p0=%02X %02X %02X %02X t=%lu\n",
                       port_state[0][0], port_state[0][1],
                       port_state[0][2], port_state[0][3],
                       (unsigned long)time_us_32());
            }
        }
        pkt_ok++;
    } else {
        pkt_bad++;
    }
}

int main() {
    stdio_init_all();
    stdio_set_translate_crlf(&stdio_usb, false);

    PIO pio = pio0;
    uint sm = 0;
    uint offset = pio_add_program(pio, &joybus_tx32_program);
    pio_gpio_init(pio, DATA_PIN);
    gpio_pull_up(DATA_PIN);
    pio_sm_set_pins_with_mask(pio, sm, 0, 1u << DATA_PIN);
    pio_sm_set_pindirs_with_mask(pio, sm, 0, 1u << DATA_PIN);
    pio_sm_config c = joybus_tx32_program_get_default_config(offset);
    sm_config_set_set_pins(&c, DATA_PIN, 1);
    sm_config_set_out_shift(&c, false, false, 32);
    sm_config_set_clkdiv(&c, (float)clock_get_hz(clk_sys) / 8000000.0f);
    pio_sm_init(pio, sm, offset, &c);
    pio_sm_set_enabled(pio, sm, true);

    absolute_time_t next_status = make_timeout_time_ms(1000);
    uint32_t last_ok = 0;

    while (true) {
        int ch = getchar_timeout_us(0);
        while (ch != PICO_ERROR_TIMEOUT) {
            if (ch == 0x00) {
                uint8_t decoded[300];
                int n = cobs_decode(rx_buf, rx_len, decoded);
                if (n > 0) handle_frame(decoded, n); else pkt_bad++;
                rx_len = 0;
            } else if (rx_len < (int)sizeof(rx_buf)) {
                rx_buf[rx_len++] = (uint8_t)ch;
            } else {
                rx_len = 0; pkt_bad++;
            }
            ch = getchar_timeout_us(0);
        }

        if (pkt_ok != last_ok && !pio_sm_is_tx_fifo_full(pio, sm)) {
            last_ok = pkt_ok;
            uint32_t w = ((uint32_t)port_state[0][0] << 24) |
                         ((uint32_t)port_state[0][1] << 16) |
                         ((uint32_t)port_state[0][2] << 8)  |
                          (uint32_t)port_state[0][3];
            pio_sm_put(pio, sm, w);
        }

        if (absolute_time_diff_us(get_absolute_time(), next_status) < 0) {
            next_status = make_timeout_time_ms(1000);
            printf("hb ok=%lu bad=%lu\n", pkt_ok, pkt_bad);   // heartbeat only
        }
    }
}

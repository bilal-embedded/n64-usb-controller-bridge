// bridge_test.c - Phase 4/5-lite, single-Pico edition.
//
// PC sends COBS+CRC16 ControllerState packets over USB CDC.
// This firmware decodes them into 4 port buffers, and every time port 0
// updates it transmits the 32-bit N64 poll reply on GPIO15 as a joybus
// waveform, so the DSLogic can verify the whole pipeline end to end.
//
// NOTE for later phases: this RX/parse work is Core 0 work per the official
// architecture. The joybus side moves to Core 1 + command handling in Phase 4.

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

static uint8_t port_state[4][4];          // [port][b1,b2,x,y]
static uint8_t rx_buf[300];               // raw COBS bytes until 0x00
static int     rx_len = 0;
static uint32_t pkt_ok = 0, pkt_bad = 0;

// ---- CRC16-CCITT: poly 0x1021, init 0xFFFF (must match n64_link.py) ----
static uint16_t crc16_ccitt(const uint8_t *d, int len) {
    uint16_t crc = 0xFFFF;
    for (int i = 0; i < len; i++) {
        crc ^= (uint16_t)d[i] << 8;
        for (int b = 0; b < 8; b++)
            crc = (crc & 0x8000) ? (crc << 1) ^ 0x1021 : (crc << 1);
    }
    return crc;
}

// ---- COBS decode; returns decoded length or -1 on malformed input ----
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
    // minimum: 10 header + 2 crc
    if (len < 12 || f[0] != MAGIC0 || f[1] != MAGIC1) { pkt_bad++; return; }
    uint8_t hlen = f[3];
    uint8_t plen = f[9];
    if (len != hlen + plen + 2) { pkt_bad++; return; }

    uint16_t rx_crc = ((uint16_t)f[len - 2] << 8) | f[len - 1];
    if (crc16_ccitt(f, len - 2) != rx_crc) { pkt_bad++; return; }

    uint8_t type = f[4];
    uint8_t port = f[7] & 0x03;

    if (type == MSG_CONTROLLER_STATE && plen == 4) {
        memcpy(port_state[port], &f[hlen], 4);
        pkt_ok++;
    } else {
        pkt_bad++;
    }
}

int main() {
    stdio_init_all();
    stdio_set_translate_crlf(&stdio_usb, false);   // binary-safe (Phase 1 lesson)

    // --- PIO joybus TX on GPIO15, exactly like Phase 2 ---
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
        // ---- byte-by-byte serial RX, frames split on 0x00 ----
        int ch = getchar_timeout_us(0);
        while (ch != PICO_ERROR_TIMEOUT) {
            if (ch == 0x00) {                       // delimiter -> full frame
                uint8_t decoded[300];
                int n = cobs_decode(rx_buf, rx_len, decoded);
                if (n > 0) handle_frame(decoded, n); else pkt_bad++;
                rx_len = 0;
            } else if (rx_len < (int)sizeof(rx_buf)) {
                rx_buf[rx_len++] = (uint8_t)ch;
            } else {
                rx_len = 0; pkt_bad++;              // overflow -> resync
            }
            ch = getchar_timeout_us(0);
        }

        // ---- transmit port 0 state as a joybus burst when it updates ----
        // (at most one burst per received packet; FIFO depth absorbs 60 Hz easily)
        if (pkt_ok != last_ok && !pio_sm_is_tx_fifo_full(pio, sm)) {
            last_ok = pkt_ok;
            uint32_t w = ((uint32_t)port_state[0][0] << 24) |
                         ((uint32_t)port_state[0][1] << 16) |
                         ((uint32_t)port_state[0][2] << 8)  |
                          (uint32_t)port_state[0][3];
            pio_sm_put(pio, sm, w);
        }

        // ---- once per second: human-readable status back to the PC ----
        if (absolute_time_diff_us(get_absolute_time(), next_status) < 0) {
            next_status = make_timeout_time_ms(1000);
            printf("ok=%lu bad=%lu p0=%02X %02X %02X %02X\n",
                   pkt_ok, pkt_bad,
                   port_state[0][0], port_state[0][1],
                   port_state[0][2], port_state[0][3]);
        }
    }
}

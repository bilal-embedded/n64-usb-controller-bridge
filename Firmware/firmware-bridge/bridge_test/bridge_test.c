// bridge_test.c - v4: STRICT spec-aligned INPUT_STATE bench parser.
//
// Fixes over v3 (from review):
//   - PIO burst now fires ONLY on a real INPUT_STATE change (state_updated
//     flag), not on every valid frame. HELLO/HEARTBEAT no longer re-transmit
//     a stale waveform.
//   - Strict header validation: version, console_id, reserved flag bits.
//   - INPUT_STATE payload fully validated: connected, accessory_mode range,
//     reserved bytes must be 0.
//   - 'connected == 0' is honored: the port is treated as empty (no waveform
//     refresh, state zeroed) so it does not look like a stuck controller.
//
// SCOPE (unchanged, stated honestly): this is the INBOUND bench parser only.
// It still prints human-readable DEBUG lines (CHG / hb). It does NOT receive
// console commands, does NOT answer 0x00/0x01 on demand, and does NOT emit
// binary HELLO_RESP/HEARTBEAT_RESP/PAK frames. Those are Phase 3+ dual-core
// firmware. Nothing here proves a real N64 detects the controller.

#include <stdio.h>
#include <string.h>
#include <stdbool.h>
#include "pico/stdlib.h"
#include "pico/stdio_usb.h"
#include "hardware/pio.h"
#include "hardware/clocks.h"
#include "joybus_tx32.pio.h"

#define DATA_PIN 15

// Spec constants (must match n64_link.py)
#define MAGIC0 'U'
#define MAGIC1 'P'
#define PROTO_VERSION 0x01
#define CONSOLE_N64 0x01
#define MIN_HEADER_LEN 12
#define MSG_INPUT_STATE 0x10
#define ACC_MAX 2

static uint8_t  port_state[4][4];          // [port][buttons1, buttons2, x, y]
static bool     port_connected[4];
static uint8_t  rx_buf[300];
static int      rx_len = 0;
static uint32_t pkt_ok = 0, pkt_bad = 0;
static bool     state_updated = false;     // set ONLY on a real port-0 change

// CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, xorout 0 (matches n64_link.py)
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
    if (len < MIN_HEADER_LEN + 2)          { pkt_bad++; return; }
    if (f[0] != MAGIC0 || f[1] != MAGIC1)  { pkt_bad++; return; }
    if (f[2] != PROTO_VERSION)             { pkt_bad++; return; }   // version
    if (f[5] & 0xFE)                       { pkt_bad++; return; }   // reserved flag bits
    if (f[6] != CONSOLE_N64)               { pkt_bad++; return; }   // console_id

    uint8_t  header_len  = f[3];
    uint8_t  msg_type    = f[4];
    uint8_t  port        = f[7];
    uint16_t payload_len = (uint16_t)f[10] | ((uint16_t)f[11] << 8);

    if (header_len < MIN_HEADER_LEN)             { pkt_bad++; return; }
    if (len != header_len + payload_len + 2)     { pkt_bad++; return; }

    uint16_t rx_crc = (uint16_t)f[len - 2] | ((uint16_t)f[len - 1] << 8); // LE
    if (crc16_ccitt(f, len - 2) != rx_crc)       { pkt_bad++; return; }

    if (msg_type == MSG_INPUT_STATE) {
        if (payload_len != 8 || port >= 4)       { pkt_bad++; return; }
        const uint8_t *p = f + header_len;
        uint8_t connected = p[0];
        uint8_t accessory = p[5];
        if (connected > 1 || accessory > ACC_MAX) { pkt_bad++; return; }
        if (p[6] != 0 || p[7] != 0)               { pkt_bad++; return; }  // reserved

        pkt_ok++;   // count only valid INPUT_STATE here

        // buttons: 16-bit LE, byte0 (A/B/Z/Start/D-pad) is the HIGH byte
        uint16_t buttons16 = (uint16_t)p[1] | ((uint16_t)p[2] << 8);
        uint8_t  buttons1  = (uint8_t)(buttons16 >> 8);
        uint8_t  buttons2  = (uint8_t)(buttons16 & 0xFF);

        if (port == 0) {
            uint8_t ns[4];
            if (connected) {
                ns[0] = buttons1; ns[1] = buttons2; ns[2] = p[3]; ns[3] = p[4];
            } else {
                ns[0] = ns[1] = ns[2] = ns[3] = 0;   // empty port
            }
            if (port_connected[0] != (bool)connected ||
                memcmp(port_state[0], ns, 4) != 0) {
                port_connected[0] = connected;
                memcpy(port_state[0], ns, 4);
                state_updated = connected;           // only refresh wire if active
                printf("CHG p0=%02X %02X %02X %02X conn=%u t=%lu\n",
                       ns[0], ns[1], ns[2], ns[3], connected,
                       (unsigned long)time_us_32());
            }
        }
        return;
    }

    // Valid frame, but a type this bench parser does not service (HELLO,
    // HEARTBEAT, PAK_*). Accept it, do NOT touch the waveform.
    pkt_ok++;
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

        // Fire the waveform ONLY on a real INPUT_STATE change of an active port 0.
        if (state_updated && !pio_sm_is_tx_fifo_full(pio, sm)) {
            state_updated = false;
            uint32_t w = ((uint32_t)port_state[0][0] << 24) |
                         ((uint32_t)port_state[0][1] << 16) |
                         ((uint32_t)port_state[0][2] << 8)  |
                          (uint32_t)port_state[0][3];
            pio_sm_put(pio, sm, w);
        }

        if (absolute_time_diff_us(get_absolute_time(), next_status) < 0) {
            next_status = make_timeout_time_ms(1000);
            printf("hb ok=%lu bad=%lu\n", pkt_ok, pkt_bad);   // DEBUG only
        }
    }
}

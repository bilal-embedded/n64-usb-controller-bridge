// bridge_test.c - Stage G : single-port, Joybus service on Core 1.
//
// CHANGE vs committed baseline: the timing-critical Joybus loop (RX FIFO ->
// command dispatch -> reply) now runs on Core 1 as a bare poll loop, isolated
// from USB interrupts. Core 0 keeps the ENTIRE existing desktop path unchanged:
// USB serial, COBS, CRC, handle_frame(), shared meta_word/poll_word updates,
// and the once-per-second status print. Core ownership of Joybus is the only
// variable changed here. Committed pio_sm_init() re-arm is kept (no fast-rearm
// experiment); both PIO programs are unchanged; no diagnostics added.
//
// Shared-state safety: meta_word/poll_word are single 32-bit volatile fields;
// 32-bit aligned loads/stores are atomic on RP2040, so Core 0 writes and Core 1
// reads need no lock. Counters are 32-bit volatile, incremented on Core 1 and
// printed on Core 0 (a snapshot may be one count stale - harmless for status).

// IDENTITY STATUS BYTE (verified against real-hardware references):
//   05 00 02 = standard controller, NOTHING in the expansion slot  <-- this milestone
//   05 00 01 = standard controller, a Pak is present
//   05 00 04 = address-CRC error flag
//   These match several controller emulators and RE notes (console-protocols
//   Joybus doc, nicedude notes, brownan emulator). CONFIRM against the approved
//   project spec before final use. We advertise NO PAK (0x02) until pak
//   emulation exists, so the console will not send 0x02/0x03 commands we cannot
//   answer yet.
//
//   accessory_mode from the desktop is stored RAW for later use. It is NOT the
//   same namespace as the Joybus status byte and is deliberately NOT mapped to
//   identity status in this milestone (that conversion is Task 2B, pending the
//   spec owner's confirmation).
//
// STAGE G SCOPE:
//   - Core 0 receives and validates desktop INPUT_STATE packets.
//   - Core 0 prepares the shared meta_word and poll_word state.
//   - Core 1 runs the dedicated console-command service loop.
//   - Controller-side identity and poll replies are transmitted reactively.
//   - This milestone implements and validates one controller port.


#include <stdio.h>
#include <string.h>
#include <stdbool.h>
#include <stdint.h>
#include "pico/stdlib.h"
#include "pico/stdio_usb.h"
#include "pico/multicore.h"
#include "hardware/pio.h"
#include "hardware/clocks.h"
// #include "joybus_tx32.pio.h"
#include "joybus_cmd_rx.pio.h"
#include "joybus_reply_console.pio.h"

#define DATA_PIN 15

#define MAGIC0 'U'
#define MAGIC1 'P'
#define PROTO_VERSION 0x01
#define CONSOLE_N64 0x01
#define MIN_HEADER_LEN 12
#define MSG_INPUT_STATE 0x10
#define ACC_MAX 2
#define HOST_STATE_TIMEOUT_US 500000u

// N64 identify constants (cross-checked vs emulators/RE; confirm vs spec)
#define N64_ID0 0x05
#define N64_ID1 0x00
#define N64_STATUS_NO_PAK   0x02   // nothing in expansion slot (this milestone)
#define N64_STATUS_PAK      0x01   // a pak is present (future)

typedef struct {
    volatile uint32_t meta_word;   // [0-7]=id0 [8-15]=id1 [16-23]=status [24]=connected
    volatile uint32_t poll_word;   // [31-24]=buttons0 [23-16]=buttons1 [15-8]=stickX [7-0]=stickY
    uint8_t  accessory_mode;       // raw desktop value, stored for Task 2B
} shared_port_state_t;

static shared_port_state_t shared_state[4];

// Core 0 host-link watchdog state, one entry per future controller port.
static uint32_t host_last_update_us[4];
static uint32_t host_watchdog_disconnects[4];

// PIO handles for the single Joybus port, set up by Core 0 in main() BEFORE
// Core 1 is launched, then read by the Core 1 service loop. Core 1 never
// reconfigures these; it only services the FIFOs and re-arms RX after a reply.
static PIO  g_tx_pio;
static uint g_tx_sm;
static PIO  g_rx_pio;
static uint g_rx_sm;
static uint g_rx_offset;
static pio_sm_config g_rx_c;

static uint8_t  rx_buf[300];
static int      rx_len = 0;
static uint32_t pkt_ok = 0, pkt_bad = 0;

// Joybus service counters (incremented in the timing path; printed 1/sec).
// Watch for divergence: cmd_01 should track reply_poll, and (cmd_00+cmd_ff)
// should track reply_identity. A gap means a missed/dropped reply (the RX
// re-arm window bug we want to detect). tx_timeout counts send failures.
static volatile uint32_t jb_cmd_total      = 0;
static volatile uint32_t jb_cmd_00         = 0;
static volatile uint32_t jb_cmd_ff         = 0;
static volatile uint32_t jb_cmd_01         = 0;
static volatile uint32_t jb_reply_identity = 0;
static volatile uint32_t jb_reply_poll     = 0;
static volatile uint32_t jb_tx_timeout     = 0;
static volatile uint32_t jb_unsupported    = 0;
static volatile uint32_t jb_disconnected   = 0;
// static bool     state_updated = false;     // bench-TX trigger only (Task 3 removes)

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

// Build the identity status byte from the desktop accessory_mode.
// THIS MILESTONE: always "no pak" (0x02). The commented branches are the
// Task 2B shape, intentionally not enabled until the spec owner confirms the
// mapping AND pak command handling exists.
static uint8_t identity_status_for(uint8_t accessory_mode) {
    (void)accessory_mode;
    return N64_STATUS_NO_PAK;
    // Task 2B (pending confirmation + 0x02/0x03 support):
    //   if (accessory_mode == 1 || accessory_mode == 2) return N64_STATUS_PAK;
    //   return N64_STATUS_NO_PAK;
}

static void handle_frame(const uint8_t *f, int len) {
    if (len < MIN_HEADER_LEN + 2)          { pkt_bad++; return; }
    if (f[0] != MAGIC0 || f[1] != MAGIC1)  { pkt_bad++; return; }
    if (f[2] != PROTO_VERSION)             { pkt_bad++; return; }
    if (f[5] & 0xFE)                       { pkt_bad++; return; }
    if (f[6] != CONSOLE_N64)               { pkt_bad++; return; }

    uint8_t  header_len  = f[3];
    uint8_t  msg_type    = f[4];
    uint8_t  port        = f[7];
    uint16_t payload_len = (uint16_t)f[10] | ((uint16_t)f[11] << 8);

    if (header_len < MIN_HEADER_LEN)          { pkt_bad++; return; }
    if (len != header_len + payload_len + 2)  { pkt_bad++; return; }

    uint16_t rx_crc = (uint16_t)f[len - 2] | ((uint16_t)f[len - 1] << 8);
    if (crc16_ccitt(f, len - 2) != rx_crc)    { pkt_bad++; return; }

    if (msg_type == MSG_INPUT_STATE) {
        if (payload_len != 8 || port >= 4)    { pkt_bad++; return; }
        const uint8_t *p = f + header_len;
        uint8_t connected = p[0];
        uint8_t accessory = p[5];
        if (connected > 1 || accessory > ACC_MAX) { pkt_bad++; return; }
        if (p[6] != 0 || p[7] != 0)               { pkt_bad++; return; }

        pkt_ok++;

        // buttons: 16-bit LE, byte0 (A/B/Z/Start/D-pad) is the HIGH byte
        uint16_t buttons16 = (uint16_t)p[1] | ((uint16_t)p[2] << 8);
        uint8_t  buttons0  = (uint8_t)(buttons16 >> 8);
        uint8_t  buttons1  = (uint8_t)(buttons16 & 0xFF);
        uint8_t  stick_x   = p[3];   // raw two's-complement byte (wire-ready)
        uint8_t  stick_y   = p[4];

        // --- build the two ready words (the heart of Task 2) ---
        // Cast each stick BYTE (already uint8_t) before shifting; no sign extension.
        uint32_t pw = ((uint32_t)buttons0 << 24) |
                      ((uint32_t)buttons1 << 16) |
                      ((uint32_t)stick_x  << 8)  |
                      ((uint32_t)stick_y);

        uint8_t status = identity_status_for(accessory);
        uint32_t mw = ((uint32_t)N64_ID0)        |
                      ((uint32_t)N64_ID1  << 8)  |
                      ((uint32_t)status   << 16) |
                      ((uint32_t)(connected ? 1u : 0u) << 24);

        bool changed = shared_state[port].poll_word      != pw       ||
                       shared_state[port].meta_word      != mw       ||
                       shared_state[port].accessory_mode != accessory;

        shared_state[port].poll_word      = pw;
        shared_state[port].meta_word      = mw;
        shared_state[port].accessory_mode = accessory;

        // Any valid INPUT_STATE packet proves that the desktop host is alive.
        host_last_update_us[port] = time_us_32();

        // bench-TX trigger + debug, ONLY on an actual change (Task 3 deletes this).
        if (port == 0 && changed) {
            if (connected) {
                // state_updated = true;
                printf("CHG p0=%02X %02X %02X %02X conn=1 meta=%08lX t=%lu\n",
                       buttons0, buttons1, stick_x, stick_y,
                       (unsigned long)mw, (unsigned long)time_us_32());
            } else {
                printf("CHG p0 disconnected meta=%08lX\n", (unsigned long)mw);
            }
        }
        return;
    }

    pkt_ok++;   // valid non-INPUT_STATE frame, not serviced here
}

static void service_host_watchdog(void) {
    uint32_t now = time_us_32();

    for (uint port = 0; port < 4; port++) {
        uint32_t meta = shared_state[port].meta_word;
        bool connected = ((meta >> 24) & 0x01u) != 0;

        if (!connected) {
            continue;
        }

        uint32_t elapsed = now - host_last_update_us[port];
        if (elapsed < HOST_STATE_TIMEOUT_US) {
            continue;
        }

        // Safety ordering:
        // clear the controller state first, then mark it disconnected.
        // If Core 1 catches the transition, the worst possible reply is neutral.
        shared_state[port].poll_word = 0;
        shared_state[port].accessory_mode = 0;
        shared_state[port].meta_word = meta & 0x00FFFFFFu;

        host_watchdog_disconnects[port]++;

        if (port == 0) {
            printf("WD p0 host timeout -> disconnected\n");
        }
    }
}

static uint32_t build_identity_reply_word(uint32_t meta_word) {
    uint8_t id0    = (uint8_t)(meta_word & 0xFF);
    uint8_t id1    = (uint8_t)((meta_word >> 8) & 0xFF);
    uint8_t status = (uint8_t)((meta_word >> 16) & 0xFF);

    // Left-justified 24-bit wire order: 05 00 02
    return ((uint32_t)id0 << 24) |
           ((uint32_t)id1 << 16) |
           ((uint32_t)status << 8);
}

static bool send_joybus_reply(
    PIO tx_pio,
    uint tx_sm,
    PIO rx_pio,
    uint rx_sm,
    uint rx_offset,
    const pio_sm_config *rx_config,
    uint bit_count,
    uint32_t reply_word
) {
    // Prevent RX from decoding our own transmitted response.
    pio_sm_set_enabled(rx_pio, rx_sm, false);
    pio_sm_clear_fifos(rx_pio, rx_sm);

    // Remove any completion flag left from an earlier response.
    pio_interrupt_clear(tx_pio, 0);

    // PIO expects count-1 in bits 31..27.
    uint32_t count_word = (uint32_t)(bit_count - 1u) << 27;

    pio_sm_put_blocking(tx_pio, tx_sm, count_word);
    pio_sm_put_blocking(tx_pio, tx_sm, reply_word);

    // A 24-bit reply is about 98 us, so 500 us is a safe test timeout.
    absolute_time_t deadline = make_timeout_time_us(500);

    while (!pio_interrupt_get(tx_pio, 0)) {
        if (time_reached(deadline)) {
            // Restore RX even if TX completion was not observed.
            pio_sm_init(rx_pio, rx_sm, rx_offset, rx_config);
            pio_sm_set_enabled(rx_pio, rx_sm, true);
            return false;
        }
        tight_loop_contents();
    }

    pio_interrupt_clear(tx_pio, 0);

    // Reinitialize RX at the first instruction with clean ISR/FIFOs.
    pio_sm_init(rx_pio, rx_sm, rx_offset, rx_config);
    pio_sm_set_enabled(rx_pio, rx_sm, true);

    return true;
}

// ===================== CORE 1: Joybus real-time service =====================
// Bare, dedicated poll loop. No printf, no USB, no sleep, no allocation.
// Reads the RX FIFO, dispatches the command, and replies from the already-
// prepared aligned shared words. Each shared 32-bit field is read ONCE per
// transaction into a local. Counters (volatile) are incremented here and
// printed by Core 0. This is the only timing-critical path in the firmware.
static void core1_joybus_service(void) {
    while (true) {
        while (!pio_sm_is_rx_fifo_empty(g_rx_pio, g_rx_sm)) {
            uint32_t raw = pio_sm_get(g_rx_pio, g_rx_sm);
            uint8_t cmd = (uint8_t)(raw & 0xFF);

            jb_cmd_total++;

            if (cmd == 0x00 || cmd == 0xFF) {
                if (cmd == 0x00) jb_cmd_00++; else jb_cmd_ff++;

                uint32_t meta = shared_state[0].meta_word;   // read once
                bool connected = ((meta >> 24) & 0x01u) != 0;

                if (connected) {
                    uint32_t identity_word = build_identity_reply_word(meta);

                    bool sent = send_joybus_reply(
                        g_tx_pio, g_tx_sm, g_rx_pio, g_rx_sm,
                        g_rx_offset, &g_rx_c, 24, identity_word);

                    if (sent) jb_reply_identity++; else jb_tx_timeout++;
                } else {
                    jb_disconnected++;
                }
            } else if (cmd == 0x01) {
                jb_cmd_01++;

                uint32_t meta = shared_state[0].meta_word;   // read once
                bool connected = ((meta >> 24) & 0x01u) != 0;

                if (connected) {
                    uint32_t poll_word = shared_state[0].poll_word;  // read once

                    bool sent = send_joybus_reply(
                        g_tx_pio, g_tx_sm, g_rx_pio, g_rx_sm,
                        g_rx_offset, &g_rx_c, 32, poll_word);

                    if (sent) jb_reply_poll++; else jb_tx_timeout++;
                } else {
                    jb_disconnected++;
                }
            } else {
                jb_unsupported++;
            }
        }
        tight_loop_contents();
    }
}

int main() {
    stdio_init_all();
    stdio_set_translate_crlf(&stdio_usb, false);

    for (int i = 0; i < 4; i++) {
        shared_state[i].poll_word = 0;
        shared_state[i].meta_word = ((uint32_t)N64_ID0) |
                                    ((uint32_t)N64_ID1 << 8) |
                                    ((uint32_t)N64_STATUS_NO_PAK << 16);
        shared_state[i].accessory_mode = 0;

        host_last_update_us[i] = 0;
        host_watchdog_disconnects[i] = 0;
    }

    // PIO pio = pio0;
    // uint sm = 0;
    // uint offset = pio_add_program(pio, &joybus_tx32_program);
    // pio_gpio_init(pio, DATA_PIN);
    // gpio_pull_up(DATA_PIN);
    // pio_sm_set_pins_with_mask(pio, sm, 0, 1u << DATA_PIN);
    // pio_sm_set_pindirs_with_mask(pio, sm, 0, 1u << DATA_PIN);
    // pio_sm_config c = joybus_tx32_program_get_default_config(offset);
    // sm_config_set_set_pins(&c, DATA_PIN, 1);
    // sm_config_set_out_shift(&c, false, false, 32);
    // sm_config_set_clkdiv(&c, (float)clock_get_hz(clk_sys) / 8000000.0f);
    // pio_sm_init(pio, sm, offset, &c);
    // pio_sm_set_enabled(pio, sm, true);

    // Stage D reply transmitter.
    // PIO0 SM0 will send either 24-bit identity or 32-bit poll replies.
    PIO pio = pio0;
    uint sm = 0;
    uint offset = pio_add_program(pio, &joybus_reply_console_program);
    pio_gpio_init(pio, DATA_PIN);
    gpio_pull_up(DATA_PIN);
    pio_sm_set_pins_with_mask( pio, sm, 0, 1u << DATA_PIN);
    pio_sm_set_pindirs_with_mask(  pio, sm,  0, 1u << DATA_PIN);

    pio_sm_config c =
        joybus_reply_console_program_get_default_config(offset);

    sm_config_set_set_pins(&c, DATA_PIN, 1);

    // Shift LEFT, MSB first. Two FIFO words will later be supplied:
    // count word, followed by left-justified reply data.
    sm_config_set_out_shift(&c, false, false, 32);

    sm_config_set_clkdiv(
        &c,
        (float)clock_get_hz(clk_sys) / 8000000.0f
    );

    pio_sm_init(pio, sm, offset, &c);
    pio_sm_clear_fifos(pio, sm);
    pio_sm_set_enabled(pio, sm, true);

    g_tx_pio = pio;
    g_tx_sm  = sm;



    // Stage C: receive console commands on GPIO15.
    // Use PIO0 state machine 1; TX already uses PIO0 state machine 0.
    PIO rx_pio = pio0;
    uint rx_sm = 1;

    uint rx_offset = pio_add_program(rx_pio, &joybus_cmd_rx_program);

    pio_sm_config rx_c =
        joybus_cmd_rx_program_get_default_config(rx_offset);

    sm_config_set_in_pins(&rx_c, DATA_PIN);

    // Shift LEFT, MSB first.
    // The PIO program explicitly pushes after consuming the console stop bit.
    sm_config_set_in_shift(&rx_c, false, false, 32);

    sm_config_set_clkdiv(
        &rx_c,
        (float)clock_get_hz(clk_sys) / 8000000.0f
    );

    pio_sm_set_consecutive_pindirs(
        rx_pio,
        rx_sm,
        DATA_PIN,
        1,
        false
    );

    pio_sm_init(rx_pio, rx_sm, rx_offset, &rx_c);
    pio_sm_clear_fifos(rx_pio, rx_sm);
    pio_sm_set_enabled(rx_pio, rx_sm, true);

    g_rx_pio    = rx_pio;
    g_rx_sm     = rx_sm;
    g_rx_offset = rx_offset;
    g_rx_c      = rx_c;

    printf("Joybus RX ready on GPIO%d\n", DATA_PIN);

    // All shared state and both PIO state machines are now fully initialized.
    // Hand the timing-critical Joybus service to Core 1 as a bare poll loop.
    multicore_launch_core1(core1_joybus_service);
    printf("Core 1 Joybus service launched\n");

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

        service_host_watchdog();

        // NOTE: the Joybus RX->dispatch->reply service loop now runs on Core 1
        // (core1_joybus_service). Core 0 here owns ONLY the USB/desktop path
        // and the once-per-second status print.

        if (absolute_time_diff_us(get_absolute_time(), next_status) < 0) {
            next_status = make_timeout_time_ms(1000);
            printf("hb ok=%lu bad=%lu wd0=%lu\n",
                    (unsigned long)pkt_ok,
                    (unsigned long)pkt_bad,
                    (unsigned long)host_watchdog_disconnects[0]);
            printf("jb total=%lu  00=%lu ff=%lu 01=%lu  id_reply=%lu poll_reply=%lu  "
                   "timeout=%lu unsup=%lu disc=%lu\n",
                   (unsigned long)jb_cmd_total,
                   (unsigned long)jb_cmd_00,
                   (unsigned long)jb_cmd_ff,
                   (unsigned long)jb_cmd_01,
                   (unsigned long)jb_reply_identity,
                   (unsigned long)jb_reply_poll,
                   (unsigned long)jb_tx_timeout,
                   (unsigned long)jb_unsupported,
                   (unsigned long)jb_disconnected);
        }
    }
}

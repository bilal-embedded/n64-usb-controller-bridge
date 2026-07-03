// fake_console.c - Stage J2: response-aware single-port N64 console test.
//
// BOARD: Raspberry Pi Pico W
// SHARED JOYBUS LINE: GPIO15 with an external pull-up and common ground.
//
// Automatic hot-plug profile:
//   - Send 0x00 identify while SEARCHING.
//   - After a valid 05 00 xx reply, poll with 0x01 at approximately 60 Hz.
//   - After three consecutive missing poll replies, return to SEARCHING.
//   - Retry 0x00 every 500 ms until the controller responds again.
//
// The 500 ms identify retry interval and three-miss threshold are bench-test
// policies. They are not claimed as universal timing used by every N64 title.

#include <stdio.h>
#include <stdbool.h>
#include <stdint.h>

#include "pico/stdlib.h"
#include "pico/stdio_usb.h"
#include "hardware/pio.h"
#include "hardware/clocks.h"
#include "hardware/sync.h"

#include "joybus_cmd_tx.pio.h"
#include "joybus_controller_reply.pio.h"

#define DATA_PIN 15

#define CMD_IDENTIFY  0x00
#define CMD_RESET     0xFF
#define CMD_POLL      0x01
#define CMD_PAK_READ  0x02
#define CMD_PAK_WRITE 0x03

#define FIRST_IDENTIFY_DELAY_US 500000u
#define IDENTIFY_RETRY_US       500000u
#define REPLY_TIMEOUT_US            220u
#define POLL_PERIOD_US           16667u
#define MAX_MISSED_POLLS             3u

#define CONSOLE_COMMAND_SM  0u
#define CONTROLLER_REPLY_SM 1u

typedef enum {
    STATE_SEARCHING = 0,
    STATE_CONNECTED = 1
} console_state_t;

typedef struct {
    uint32_t identify_attempts;
    uint32_t identify_ok;
    uint32_t identify_invalid;
    uint32_t poll_attempts;
    uint32_t poll_ok;
    uint32_t reply_timeouts;
    uint32_t disconnect_events;
    uint32_t reconnect_events;
} console_stats_t;

static PIO pio = pio0;
static uint command_sm = CONSOLE_COMMAND_SM;
static uint reply_sm = CONTROLLER_REPLY_SM;
static uint command_offset;
static uint reply_offset;

static console_state_t state = STATE_SEARCHING;
static console_stats_t stats;

static bool automatic_mode = true;
static bool last_transaction_had_reply = false;
static bool last_poll_valid = false;
static bool has_connected_once = false;

static uint8_t consecutive_poll_misses = 0;
static uint32_t last_poll_word = 0;

static uint64_t next_identify_us;
static uint64_t next_poll_us;
static uint64_t next_status_us;

static const char *state_name(void) {
    return state == STATE_CONNECTED ? "CONNECTED" : "SEARCHING";
}

static void print_help(void) {
    printf("\nCommands:\n");
    printf("  a  toggle automatic hot-plug mode\n");
    printf("  i  send one identify/status command (0x00)\n");
    printf("  x  send one reset command (0xFF)\n");
    printf("  p  send one poll command (0x01)\n");
    printf("  r  send one Pak read command: 0x02 + address\n");
    printf("  m  run multi-address Controller Pak read test\n");
    printf("  u  run Controller Pak 0x8000 probe test\n");
    printf("  z  run multi-address Controller Pak write/readback test\n");
    printf("  w  send one Pak write command: 0x03 + address + 32 bytes\n");
    printf("  s  print status\n");
    printf("  h  print help\n\n");
}

static void print_status(void) {
    printf(
        "status state=%s auto=%u id=%lu/%lu invalid=%lu "
        "poll=%lu/%lu timeouts=%lu disconnects=%lu reconnects=%lu "
        "misses=%u last_reply=%u",
        state_name(),
        automatic_mode ? 1u : 0u,
        (unsigned long)stats.identify_ok,
        (unsigned long)stats.identify_attempts,
        (unsigned long)stats.identify_invalid,
        (unsigned long)stats.poll_ok,
        (unsigned long)stats.poll_attempts,
        (unsigned long)stats.reply_timeouts,
        (unsigned long)stats.disconnect_events,
        (unsigned long)stats.reconnect_events,
        consecutive_poll_misses,
        last_transaction_had_reply ? 1u : 0u
    );

    if (last_poll_valid) {
        printf(" last_poll=%02lX %02lX %02lX %02lX",
               (unsigned long)((last_poll_word >> 24) & 0xFFu),
               (unsigned long)((last_poll_word >> 16) & 0xFFu),
               (unsigned long)((last_poll_word >> 8) & 0xFFu),
               (unsigned long)(last_poll_word & 0xFFu));
    }

    printf("\n");
}

static void reset_reply_capture(void) {
    pio_sm_set_enabled(pio, reply_sm, false);
    pio_sm_clear_fifos(pio, reply_sm);
    pio_sm_restart(pio, reply_sm);
    pio_sm_clkdiv_restart(pio, reply_sm);
    pio_sm_exec(pio, reply_sm, pio_encode_jmp(reply_offset));
    pio_sm_set_enabled(pio, reply_sm, true);
    pio_interrupt_clear(pio, 0);
}

static void pack_command_words(
    const uint8_t *bytes,
    uint byte_count,
    uint32_t *words,
    uint *word_count
) {
    uint out_words = 0u;
    uint32_t word = 0u;
    uint bit_pos = 31u;

    for (uint i = 0u; i < byte_count; i++) {
        for (int bit = 7; bit >= 0; bit--) {
            if ((bytes[i] & (1u << bit)) != 0u) {
                word |= (1u << bit_pos);
            }

            if (bit_pos == 0u) {
                words[out_words++] = word;
                word = 0u;
                bit_pos = 31u;
            } else {
                bit_pos--;
            }
        }
    }

    if (bit_pos != 31u) {
        words[out_words++] = word;
    }

    *word_count = out_words;
}

static bool joybus_transaction_bytes(
    const uint8_t *command_bytes,
    uint command_len,
    uint expected_bits,
    uint32_t *reply_word
) {
    if (command_bytes == NULL || command_len == 0u || command_len > 35u) {
        return false;
    }

    if (expected_bits > 32u) {
        return false;
    }

    if (expected_bits > 0u && reply_word == NULL) {
        return false;
    }

    reset_reply_capture();

    pio_sm_set_enabled(pio, command_sm, false);
    pio_sm_clear_fifos(pio, command_sm);
    pio_sm_restart(pio, command_sm);
    pio_sm_clkdiv_restart(pio, command_sm);
    pio_sm_exec(pio, command_sm, pio_encode_jmp(command_offset));
    pio_interrupt_clear(pio, 0);
    pio_sm_set_enabled(pio, command_sm, true);

    if (expected_bits > 0u) {
        pio_sm_put_blocking(pio, reply_sm, expected_bits - 1u);
    }

    uint32_t words[10];
    uint word_count = 0u;
    pack_command_words(command_bytes, command_len, words, &word_count);

    pio_sm_put_blocking(pio, command_sm, (command_len * 8u) - 1u);

    for (uint i = 0u; i < word_count; i++) {
        pio_sm_put_blocking(pio, command_sm, words[i]);
    }

    uint command_time_us = (command_len * 8u * 4u) + 80u;

    if (expected_bits == 0u) {
        absolute_time_t tx_deadline = make_timeout_time_us(command_time_us);

        while (!pio_interrupt_get(pio, 0)) {
            if (time_reached(tx_deadline)) {
                last_transaction_had_reply = false;
                return false;
            }

            tight_loop_contents();
        }

        pio_interrupt_clear(pio, 0);
        last_transaction_had_reply = false;
        return true;
    }

    absolute_time_t deadline =
        make_timeout_time_us(command_time_us + REPLY_TIMEOUT_US + 300u);

    while (pio_sm_is_rx_fifo_empty(pio, reply_sm)) {
        if (time_reached(deadline)) {
            stats.reply_timeouts++;
            last_transaction_had_reply = false;
            reset_reply_capture();
            return false;
        }

        tight_loop_contents();
    }

    *reply_word = pio_sm_get(pio, reply_sm);
    last_transaction_had_reply = true;
    return true;
}

static bool joybus_transaction(
    uint8_t command,
    uint expected_bits,
    uint32_t *reply_word
) {
    return joybus_transaction_bytes(&command, 1u, expected_bits, reply_word);
}

static bool identify_once(uint8_t command, bool print_result) {
    uint32_t word = 0;
    stats.identify_attempts++;

    if (!joybus_transaction(command, 24u, &word)) {
        if (print_result) {
            printf("%s timeout\n", command == CMD_RESET ? "RESET" : "IDENTIFY");
        }
        return false;
    }

    uint8_t id0 = (uint8_t)((word >> 16) & 0xFFu);
    uint8_t id1 = (uint8_t)((word >> 8) & 0xFFu);
    uint8_t status = (uint8_t)(word & 0xFFu);

    if (id0 != 0x05u || id1 != 0x00u) {
        stats.identify_invalid++;
        if (print_result) {
            printf("%s invalid: %02X %02X %02X\n",
                   command == CMD_RESET ? "RESET" : "IDENTIFY",
                   id0, id1, status);
        }
        return false;
    }

    stats.identify_ok++;

    if (print_result) {
        printf("%s OK: %02X %02X %02X\n",
               command == CMD_RESET ? "RESET" : "IDENTIFY",
               id0, id1, status);
    }

    return true;
}

static bool poll_once(bool print_result) {
    uint32_t word = 0;
    stats.poll_attempts++;

    if (!joybus_transaction(CMD_POLL, 32u, &word)) {
        if (print_result) {
            printf("POLL timeout\n");
        }
        return false;
    }

    stats.poll_ok++;
    last_poll_word = word;
    last_poll_valid = true;

    if (print_result) {
        printf("POLL OK: %02lX %02lX %02lX %02lX\n",
               (unsigned long)((word >> 24) & 0xFFu),
               (unsigned long)((word >> 16) & 0xFFu),
               (unsigned long)((word >> 8) & 0xFFu),
               (unsigned long)(word & 0xFFu));
    }

    return true;
}


static void delay_auto_after_pak_command(void) {
    // The fake-console Pak spike currently sends 0x02/0x03 but does not
    // wait for a real Pak reply yet.
    //
    // If automatic polling resumes immediately after the long 35-byte write,
    // the bridge may still be rearming its streaming RX path and the fake
    // console can miss 3 polls in a row.
    //
    // Give the bridge a clean recovery window before normal 60 Hz polling.
    uint64_t now = time_us_64();
    consecutive_poll_misses = 0;
    next_poll_us = now + 100000u;  // 100 ms guard window
}

static uint8_t fake_console_mempak_crc8(const uint8_t *data) {
    uint8_t crc = 0u;

    for (uint i = 0u; i < 32u; i++) {
        for (uint8_t mask = 0x80u; mask != 0u; mask >>= 1u) {
            bool xor_bit = ((crc & 0x80u) != 0u) != ((data[i] & mask) != 0u);

            crc <<= 1;

            if (xor_bit) {
                crc ^= 0x85u;
            }
        }
    }

    return crc;
}

static bool joybus_transaction_pak_read(
    const uint8_t *command_bytes,
    uint command_len,
    uint8_t *reply,
    uint8_t *expected_crc_out,
    uint32_t *raw_crc_word_out
) {
    if (command_bytes == NULL || reply == NULL || command_len == 0u || command_len > 35u) {
        return false;
    }

    reset_reply_capture();

    pio_sm_set_enabled(pio, command_sm, false);
    pio_sm_clear_fifos(pio, command_sm);
    pio_sm_restart(pio, command_sm);
    pio_sm_clkdiv_restart(pio, command_sm);
    pio_sm_exec(pio, command_sm, pio_encode_jmp(command_offset));
    pio_interrupt_clear(pio, 0);
    pio_sm_set_enabled(pio, command_sm, true);

    pio_sm_put_blocking(pio, reply_sm, (33u * 8u) - 1u);

    uint32_t words[10];
    uint word_count = 0u;
    pack_command_words(command_bytes, command_len, words, &word_count);

    pio_sm_put_blocking(pio, command_sm, (command_len * 8u) - 1u);

    for (uint i = 0u; i < word_count; i++) {
        pio_sm_put_blocking(pio, command_sm, words[i]);
    }

    uint32_t rx_words[9] = {0};
    uint rx_count = 0u;

    absolute_time_t deadline = make_timeout_time_us(2500u);

    while (rx_count < 9u) {
        if (!pio_sm_is_rx_fifo_empty(pio, reply_sm)) {
            rx_words[rx_count++] = pio_sm_get(pio, reply_sm);
            continue;
        }

        if (time_reached(deadline)) {
            stats.reply_timeouts++;
            last_transaction_had_reply = false;
            reset_reply_capture();
            return false;
        }

        tight_loop_contents();
    }

    for (uint i = 0u; i < 8u; i++) {
        reply[(i * 4u) + 0u] = (uint8_t)((rx_words[i] >> 24) & 0xFFu);
        reply[(i * 4u) + 1u] = (uint8_t)((rx_words[i] >> 16) & 0xFFu);
        reply[(i * 4u) + 2u] = (uint8_t)((rx_words[i] >> 8) & 0xFFu);
        reply[(i * 4u) + 3u] = (uint8_t)(rx_words[i] & 0xFFu);
    }

    uint32_t raw_crc_word = rx_words[8];
    uint8_t crc_low = (uint8_t)(raw_crc_word & 0xFFu);
    uint8_t crc_high = (uint8_t)((raw_crc_word >> 24) & 0xFFu);
    uint8_t expected_crc = fake_console_mempak_crc8(reply);

    // Existing short-reply alignment suggests the low byte is correct.
    // If this platform/Pio shift config puts the partial byte high, use it only
    // when it matches the expected CRC and low byte does not.
    uint8_t received_crc = crc_low;

    if (crc_low != expected_crc && crc_high == expected_crc) {
        received_crc = crc_high;
    }

    reply[32] = received_crc;

    if (expected_crc_out != NULL) {
        *expected_crc_out = expected_crc;
    }

    if (raw_crc_word_out != NULL) {
        *raw_crc_word_out = raw_crc_word;
    }

    last_transaction_had_reply = true;
    return true;
}

static void pak_read_test_once(void) {
    uint8_t cmd[3] = {
        CMD_PAK_READ,
        0x00u,
        0x00u,
    };

    uint8_t reply[33] = {0};
    uint8_t expected_crc = 0u;
    uint32_t raw_crc_word = 0u;

    printf("PAK READ PIO TX: 02 00 00\n");

    bool ok = joybus_transaction_pak_read(
        cmd,
        sizeof(cmd),
        reply,
        &expected_crc,
        &raw_crc_word
    );

    delay_auto_after_pak_command();

    if (!ok) {
        printf("PAK READ timeout\n");
        printf("PAK READ command sent; AUTO poll delayed 100 ms\n");
        return;
    }

    printf("PAK READ DATA:");
    for (uint i = 0u; i < 32u; i++) {
        printf(" %02X", reply[i]);
    }
    printf("\n");

    printf("PAK READ CRC: %02X\n", reply[32]);

    if (reply[32] != expected_crc) {
        printf(
            "PAK READ CRC WARNING: expected %02X raw_crc_word=%08lX\n",
            expected_crc,
            (unsigned long)raw_crc_word
        );
    }

    printf("PAK READ command sent; AUTO poll delayed 100 ms\n");
}

static uint8_t fake_console_address_crc(uint16_t address) {
    static const uint8_t checksum_table[11] = {
        0x01u, // bit 15
        0x1Au, // bit 14
        0x0Du, // bit 13
        0x1Cu, // bit 12
        0x0Eu, // bit 11
        0x07u, // bit 10
        0x19u, // bit 9
        0x16u, // bit 8
        0x0Bu, // bit 7
        0x1Fu, // bit 6
        0x15u, // bit 5
    };

    uint8_t checksum = 0u;

    for (uint i = 0u; i < 11u; i++) {
        uint bit = 15u - i;

        if ((address & (1u << bit)) != 0u) {
            checksum ^= checksum_table[i];
        }
    }

    return checksum & 0x1Fu;
}

static void pak_read_addr_test(uint16_t block_addr) {
    uint16_t aligned = (uint16_t)(block_addr & 0xFFE0u);
    uint16_t tx_addr =
        (uint16_t)(aligned | fake_console_address_crc(aligned));

    uint8_t cmd[3] = {
        CMD_PAK_READ,
        (uint8_t)(tx_addr >> 8),
        (uint8_t)(tx_addr & 0xFFu),
    };

    uint8_t reply[33] = {0};
    uint8_t expected_crc = 0u;
    uint32_t raw_crc_word = 0u;

    uint8_t expected_byte = (uint8_t)((aligned / 32u) & 0xFFu);

    printf(
        "PAK READ ADDR %04X TX: 02 %02X %02X | expected byte %02X\n",
        aligned,
        cmd[1],
        cmd[2],
        expected_byte
    );

    bool ok = joybus_transaction_pak_read(
        cmd,
        sizeof(cmd),
        reply,
        &expected_crc,
        &raw_crc_word
    );

    delay_auto_after_pak_command();

    if (!ok) {
        printf("  FAIL: timeout\n");
        return;
    }

    printf("  DATA:");
    for (uint i = 0u; i < 32u; i++) {
        printf(" %02X", reply[i]);
    }
    printf("\n");

    printf(
        "  CRC: %02X expected %02X raw=%08lX\n",
        reply[32],
        expected_crc,
        (unsigned long)raw_crc_word
    );

    bool data_ok = true;
    for (uint i = 0u; i < 32u; i++) {
        if (reply[i] != expected_byte) {
            data_ok = false;
            break;
        }
    }

    bool crc_ok = reply[32] == expected_crc;

    if (data_ok && crc_ok) {
        printf("  PASS\n");
    } else {
        printf(
            "  FAIL: data_ok=%u crc_ok=%u\n",
            data_ok ? 1u : 0u,
            crc_ok ? 1u : 0u
        );
    }
}

static void pak_multi_address_read_test(void) {
    printf("\n===== MULTI-ADDRESS CONTROLLER PAK READ TEST =====\n");
    printf("Use Port1_BlockPattern.mpk loaded to Pico first.\n\n");

    pak_read_addr_test(0x0000u);  // block 0    -> 00
    pak_read_addr_test(0x0020u);  // block 1    -> 01
    pak_read_addr_test(0x0100u);  // block 8    -> 08
    pak_read_addr_test(0x0200u);  // block 16   -> 10
    pak_read_addr_test(0x0400u);  // block 32   -> 20
    pak_read_addr_test(0x7FE0u);  // block 1023 -> FF

    printf("===== END MULTI-ADDRESS TEST =====\n\n");
}

static bool pak_read_expect_byte(uint16_t block_addr, uint8_t expected_byte) {
    uint16_t aligned = (uint16_t)(block_addr & 0xFFE0u);
    uint16_t tx_addr =
        (uint16_t)(aligned | fake_console_address_crc(aligned));

    uint8_t cmd[3] = {
        CMD_PAK_READ,
        (uint8_t)(tx_addr >> 8),
        (uint8_t)(tx_addr & 0xFFu),
    };

    uint8_t reply[33] = {0};
    uint8_t expected_crc = 0u;
    uint32_t raw_crc_word = 0u;

    bool ok = joybus_transaction_pak_read(
        cmd,
        sizeof(cmd),
        reply,
        &expected_crc,
        &raw_crc_word
    );

    delay_auto_after_pak_command();

    if (!ok) {
        printf("  READBACK FAIL: timeout at %04X\n", aligned);
        return false;
    }

    bool data_ok = true;
    for (uint i = 0u; i < 32u; i++) {
        if (reply[i] != expected_byte) {
            data_ok = false;
            break;
        }
    }

    bool crc_ok = reply[32] == expected_crc;

    printf(
        "  READBACK %04X: first=%02X crc=%02X expected_crc=%02X raw=%08lX %s\n",
        aligned,
        reply[0],
        reply[32],
        expected_crc,
        (unsigned long)raw_crc_word,
        (data_ok && crc_ok) ? "PASS" : "FAIL"
    );

    if (!data_ok || !crc_ok) {
        printf("  DATA:");
        for (uint i = 0u; i < 32u; i++) {
            printf(" %02X", reply[i]);
        }
        printf("\n");
    }

    return data_ok && crc_ok;
}

static void pak_write_addr_test(uint16_t block_addr, uint8_t fill_byte) {
    uint16_t aligned = (uint16_t)(block_addr & 0xFFE0u);
    uint16_t tx_addr =
        (uint16_t)(aligned | fake_console_address_crc(aligned));

    uint8_t cmd[35];
    cmd[0] = CMD_PAK_WRITE;
    cmd[1] = (uint8_t)(tx_addr >> 8);
    cmd[2] = (uint8_t)(tx_addr & 0xFFu);

    for (uint i = 0u; i < 32u; i++) {
        cmd[3u + i] = fill_byte;
    }

    uint8_t expected_ack = fake_console_mempak_crc8(&cmd[3]);
    uint32_t ack_word = 0u;

    printf(
        "PAK WRITE ADDR %04X TX: 03 %02X %02X + 32x%02X | expected ACK %02X\n",
        aligned,
        cmd[1],
        cmd[2],
        fill_byte,
        expected_ack
    );

    bool ack_ok = joybus_transaction_bytes(cmd, sizeof(cmd), 8u, &ack_word);
    delay_auto_after_pak_command();

    if (!ack_ok) {
        printf("  WRITE FAIL: ACK timeout\n");
        return;
    }

    uint8_t received_ack = (uint8_t)(ack_word & 0xFFu);

    printf(
        "  WRITE ACK: %02X expected %02X %s\n",
        received_ack,
        expected_ack,
        (received_ack == expected_ack) ? "PASS" : "FAIL"
    );

    // Give the bridge core handling pending writes a short window before readback.
    sleep_ms(10);

    bool readback_ok = pak_read_expect_byte(aligned, fill_byte);

    if (received_ack == expected_ack && readback_ok) {
        printf("  WRITE+READBACK PASS\n");
    } else {
        printf("  WRITE+READBACK FAIL\n");
    }
}

static void pak_multi_address_write_test(void) {
    printf("\n===== MULTI-ADDRESS CONTROLLER PAK WRITE/READBACK TEST =====\n");
    printf("This modifies the Pak image currently loaded in Pico RAM.\n");
    printf("Do not click Save from Pico unless you intentionally want to save these test bytes.\n\n");

    pak_write_addr_test(0x0060u, 0xA3u);  // block 3
    pak_write_addr_test(0x0120u, 0xB4u);  // block 9
    pak_write_addr_test(0x07E0u, 0xC5u);  // block 63
    pak_write_addr_test(0x7FC0u, 0xD6u);  // block 1022

    printf("===== END MULTI-ADDRESS WRITE/READBACK TEST =====\n\n");
}

static void pak_probe_8000_test(void) {
    uint16_t aligned = 0x8000u;
    uint16_t tx_addr =
        (uint16_t)(aligned | fake_console_address_crc(aligned));

    uint8_t write_cmd[35];
    write_cmd[0] = CMD_PAK_WRITE;
    write_cmd[1] = (uint8_t)(tx_addr >> 8);
    write_cmd[2] = (uint8_t)(tx_addr & 0xFFu);

    for (uint i = 0u; i < 32u; i++) {
        write_cmd[3u + i] = 0xFEu;
    }

    uint8_t expected_write_crc = fake_console_mempak_crc8(&write_cmd[3]);

    printf("\n===== CONTROLLER PAK 0x8000 PROBE TEST =====\n");
    printf(
        "PAK PROBE WRITE TX: 03 %02X %02X + 32xFE | expected ACK %02X\n",
        write_cmd[1],
        write_cmd[2],
        expected_write_crc
    );

    uint32_t ack_word = 0u;
    bool ack_ok = joybus_transaction_bytes(
        write_cmd,
        sizeof(write_cmd),
        8u,
        &ack_word
    );

    delay_auto_after_pak_command();

    uint8_t ack_low = (uint8_t)(ack_word & 0xFFu);
    uint8_t ack_high = (uint8_t)((ack_word >> 24) & 0xFFu);
    uint8_t ack = ack_low;

    if (ack_low != expected_write_crc && ack_high == expected_write_crc) {
        ack = ack_high;
    }

    if (!ack_ok) {
        printf("  WRITE FAIL: ACK timeout\n");
    } else {
        printf(
            "  WRITE ACK: %02X expected %02X raw=%08lX %s\n",
            ack,
            expected_write_crc,
            (unsigned long)ack_word,
            ack == expected_write_crc ? "PASS" : "FAIL"
        );
    }

    uint8_t read_cmd[3] = {
        CMD_PAK_READ,
        (uint8_t)(tx_addr >> 8),
        (uint8_t)(tx_addr & 0xFFu),
    };

    uint8_t reply[33] = {0};
    uint8_t expected_read_crc = 0u;
    uint32_t raw_crc_word = 0u;

    printf(
        "PAK PROBE READ TX: 02 %02X %02X | expected 32x00 + CRC 00\n",
        read_cmd[1],
        read_cmd[2]
    );

    bool read_ok = joybus_transaction_pak_read(
        read_cmd,
        sizeof(read_cmd),
        reply,
        &expected_read_crc,
        &raw_crc_word
    );

    delay_auto_after_pak_command();

    bool zeros_ok = true;

    if (!read_ok) {
        printf("  READ FAIL: timeout\n");
    } else {
        printf("  DATA:");
        for (uint i = 0u; i < 32u; i++) {
            printf(" %02X", reply[i]);
            if (reply[i] != 0x00u) {
                zeros_ok = false;
            }
        }
        printf("\n");
        printf(
            "  CRC: %02X expected 00 raw=%08lX\n",
            reply[32],
            (unsigned long)raw_crc_word
        );
    }

    uint16_t block0_addr = fake_console_address_crc(0x0000u);
    uint8_t block0_cmd[3] = {
        CMD_PAK_READ,
        (uint8_t)(block0_addr >> 8),
        (uint8_t)(block0_addr & 0xFFu),
    };
    uint8_t block0_reply[33] = {0};
    uint8_t block0_expected_crc = 0u;
    uint32_t block0_raw_crc = 0u;

    bool block0_ok = joybus_transaction_pak_read(
        block0_cmd,
        sizeof(block0_cmd),
        block0_reply,
        &block0_expected_crc,
        &block0_raw_crc
    );

    delay_auto_after_pak_command();

    bool block0_was_not_overwritten_by_probe = true;

    if (!block0_ok) {
        printf("  BLOCK0 CHECK FAIL: timeout\n");
        block0_was_not_overwritten_by_probe = false;
    } else {
        bool block0_all_fe = true;
        for (uint i = 0u; i < 32u; i++) {
            if (block0_reply[i] != 0xFEu) {
                block0_all_fe = false;
                break;
            }
        }
        block0_was_not_overwritten_by_probe = !block0_all_fe;
        printf(
            "  BLOCK0 NOT 32xFE: %s\n",
            block0_was_not_overwritten_by_probe ? "PASS" : "FAIL"
        );
    }

    bool crc_ok = read_ok && reply[32] == 0x00u && expected_read_crc == 0x00u;
    bool pass = ack_ok && ack == expected_write_crc && read_ok && zeros_ok &&
        crc_ok && block0_was_not_overwritten_by_probe;

    printf("  PROBE RESULT: %s\n", pass ? "PASS" : "FAIL");
    printf("===== END CONTROLLER PAK 0x8000 PROBE TEST =====\n\n");
}

static void pak_write_test_once(void) {
    uint8_t cmd[35];
    cmd[0] = CMD_PAK_WRITE;
    cmd[1] = 0x00u;
    cmd[2] = 0x00u;

    for (uint i = 0u; i < 32u; i++) {
        cmd[3u + i] = (uint8_t)i;
    }

    printf("PAK WRITE PIO TX: 03 00 00 + 32 data bytes\n");

    uint32_t ack_word = 0u;
    bool ack_ok = joybus_transaction_bytes(cmd, sizeof(cmd), 8u, &ack_word);

    delay_auto_after_pak_command();

    if (ack_ok) {
        printf("PAK WRITE ACK: %02lX\n", (unsigned long)(ack_word & 0xFFu));
    } else {
        printf("PAK WRITE ACK timeout\n");
    }

    printf("PAK WRITE command sent; AUTO poll delayed 100 ms\n");
}

static void enter_searching(uint64_t now, const char *reason, bool count_disconnect) {
    if (count_disconnect && state == STATE_CONNECTED) {
        stats.disconnect_events++;
    }

    state = STATE_SEARCHING;
    consecutive_poll_misses = 0;
    next_identify_us = now + IDENTIFY_RETRY_US;

    printf("STATE SEARCHING");
    if (reason != NULL) {
        printf(" (%s)", reason);
    }
    printf("\n");
}

static void enter_connected(uint64_t now) {
    if (has_connected_once) {
        stats.reconnect_events++;
    } else {
        has_connected_once = true;
    }

    state = STATE_CONNECTED;
    consecutive_poll_misses = 0;
    next_poll_us = now + POLL_PERIOD_US;
    printf("STATE CONNECTED\n");
}

static void restart_automatic_mode(uint64_t now) {
    consecutive_poll_misses = 0;
    last_transaction_had_reply = false;
    state = STATE_SEARCHING;
    next_identify_us = now;
    next_poll_us = now + POLL_PERIOD_US;
    printf("AUTO profile restarted\n");
}

static void service_automatic_mode(uint64_t now) {
    if (!automatic_mode) {
        return;
    }

    if (state == STATE_SEARCHING) {
        if (now < next_identify_us) {
            return;
        }

        bool identified = identify_once(CMD_IDENTIFY, true);
        now = time_us_64();

        if (identified) {
            enter_connected(now);
        } else {
            next_identify_us = now + IDENTIFY_RETRY_US;
        }
        return;
    }

    if (now < next_poll_us) {
        return;
    }

    bool poll_ok = poll_once(false);
    now = time_us_64();

    if (poll_ok) {
        consecutive_poll_misses = 0;
    } else {
        consecutive_poll_misses++;

        if (consecutive_poll_misses >= MAX_MISSED_POLLS) {
            enter_searching(now, "three poll replies missed", true);
            return;
        }
    }

    do {
        next_poll_us += POLL_PERIOD_US;
    } while (next_poll_us <= now);
}

static void service_terminal(void) {
    int ch = getchar_timeout_us(0);

    while (ch != PICO_ERROR_TIMEOUT) {
        switch (ch) {
            case 'a':
            case 'A':
                automatic_mode = !automatic_mode;
                printf("AUTO %s\n", automatic_mode ? "ON" : "OFF");
                if (automatic_mode) {
                    restart_automatic_mode(time_us_64());
                }
                break;

            case 'i':
            case 'I':
                (void)identify_once(CMD_IDENTIFY, true);
                break;

            case 'x':
            case 'X':
                (void)identify_once(CMD_RESET, true);
                break;

            case 'p':
            case 'P':
                (void)poll_once(true);
                break;

            case 'r':
            case 'R':
                pak_read_test_once();
                break;

            case 'm':
            case 'M':
                pak_multi_address_read_test();
                break;

            case 'z':
            case 'Z':
                pak_multi_address_write_test();
                break;

            case 'w':
            case 'W':
                pak_write_test_once();
                break;

            case 'u':
            case 'U':
                pak_probe_8000_test();
                break;

            case 's':
            case 'S':
                print_status();
                break;

            case 'h':
            case 'H':
            case '?':
                print_help();
                break;

            case ' ':
            case '\t':
            case '\r':
            case '\n':
                break;

            default:
                // Ignore control-key bytes such as Ctrl+A and Ctrl+C.
                if (ch >= 32 && ch <= 126) {
                    printf("Unknown command '%c'. Press h for help.\n", (char)ch);
                }
                break;
        }

        ch = getchar_timeout_us(0);
    }
}

int main(void) {
    stdio_init_all();
    stdio_set_translate_crlf(&stdio_usb, false);

    command_offset = pio_add_program(pio, &joybus_cmd_tx_program);
    reply_offset = pio_add_program(pio, &joybus_controller_reply_program);

    pio_gpio_init(pio, DATA_PIN);

    pio_sm_set_pins_with_mask(pio, command_sm, 0, 1u << DATA_PIN);
    pio_sm_set_pindirs_with_mask(pio, command_sm, 0, 1u << DATA_PIN);

    pio_sm_config command_config =
        joybus_cmd_tx_program_get_default_config(command_offset);
    sm_config_set_set_pins(&command_config, DATA_PIN, 1);
    sm_config_set_out_shift(&command_config, false, true, 32);
    sm_config_set_fifo_join(&command_config, PIO_FIFO_JOIN_TX);
    sm_config_set_clkdiv(
        &command_config,
        (float)clock_get_hz(clk_sys) / 8000000.0f
    );
    pio_sm_init(pio, command_sm, command_offset, &command_config);
    pio_sm_set_enabled(pio, command_sm, true);

    pio_sm_config reply_config =
        joybus_controller_reply_program_get_default_config(reply_offset);
    sm_config_set_in_pins(&reply_config, DATA_PIN);
    sm_config_set_in_shift(&reply_config, false, true, 32);
    sm_config_set_clkdiv(
        &reply_config,
        (float)clock_get_hz(clk_sys) / 8000000.0f
    );
    pio_sm_init(pio, reply_sm, reply_offset, &reply_config);
    pio_sm_set_enabled(pio, reply_sm, true);

    printf("\nN64 fake console - response-aware hot-plug test\n");
    printf("GPIO%d, automatic hot-plug mode enabled\n", DATA_PIN);
    print_help();

    uint64_t now = time_us_64();

    next_identify_us = FIRST_IDENTIFY_DELAY_US;
    next_poll_us = now + POLL_PERIOD_US;
    next_status_us = now + 1000000u;

    while (true) {
        service_terminal();

        now = time_us_64();
        service_automatic_mode(now);

        now = time_us_64();
        if (now >= next_status_us) {
            print_status();
            next_status_us = now + 1000000u;
        }

        tight_loop_contents();
    }
}

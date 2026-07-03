// bridge_test.c - RC2 four-port client-test firmware.
//
// Proven Joybus timing architecture is intentionally retained:
//   - PIO0 SM0: controller-side reply transmitter
//   - PIO0 SM1: console-command receiver
//   - Core 1: dedicated bare-poll Joybus service
//   - Core 0: bidirectional binary USB protocol and shared-state updates
//
// Current bridge protocol additions:
//   - HELLO / HELLO_RESP
//   - HEARTBEAT / HEARTBEAT_RESP
//   - ERROR responses for valid but unsupported/invalid requests
//   - Binary-only USB stream (no printf text mixed with COBS packets)
//   - Core 1 interrupt disable and RP2040 bus-priority configuration
//   - Explicit aligned two-word shared state and memory barriers
//   - Existing host watchdog retained
//
// RC2 exposes all four physical Joybus bindings. HELLO_RESP reports
// port_count=4 so the desktop GUI can enable all four N64 port cards.

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "pico/stdlib.h"
#include "pico/stdio_usb.h"
#include "pico/multicore.h"

#include "hardware/clocks.h"
#include "hardware/irq.h"
#include "hardware/pio.h"
#include "hardware/sync.h"
#include "hardware/regs/busctrl.h"
#include "hardware/structs/bus_ctrl.h"

#include "joybus_cmd_rx.pio.h"
#include "joybus_cmd_rx_stream.pio.h"
#include "joybus_reply_console.pio.h"

#define PORT1_DATA_PIN 15u
#define PORT2_DATA_PIN 14u
#define PORT3_DATA_PIN 13u
#define PORT4_DATA_PIN 12u


typedef struct {
    PIO tx_pio;
    uint tx_sm;
    PIO rx_pio;
    uint rx_sm;
    uint data_pin;
} joybus_port_binding_t;

typedef enum {
    JOYBUS_PORT_LISTENING = 0,
    JOYBUS_PORT_SENDING = 1,
} joybus_port_service_state_t;

typedef enum {
    JOYBUS_REPLY_NONE = 0,
    JOYBUS_REPLY_IDENTITY = 1,
    JOYBUS_REPLY_POLL = 2,
} joybus_reply_kind_t;

typedef struct {
    PIO tx_pio;
    uint tx_sm;
    PIO rx_pio;
    uint rx_sm;
    uint rx_offset;
    joybus_port_service_state_t service_state;
    joybus_reply_kind_t reply_kind;
    absolute_time_t tx_deadline;
} joybus_port_runtime_t;

static const joybus_port_binding_t JOYBUS_PORT_BINDINGS[4] = {
    {pio0, 0u, pio0, 1u, PORT1_DATA_PIN},
    {pio0, 2u, pio0, 3u, PORT2_DATA_PIN},
    {pio1, 0u, pio1, 1u, PORT3_DATA_PIN},
    {pio1, 2u, pio1, 3u, PORT4_DATA_PIN},
};

#define MAGIC0 'U'
#define MAGIC1 'P'
#define PROTO_VERSION 0x01
#define MIN_HEADER_LEN 12u
#define CONSOLE_N64 0x01
#define PORT_GLOBAL 0xFF
#define IMPLEMENTED_PORT_COUNT 4u

// RC2 has four physical Joybus bindings.
//
// IMPORTANT: IMPLEMENTED_PORT_COUNT must match the initialized physical
// Joybus RX/TX SM and GPIO port-index bindings.

_Static_assert(
    IMPLEMENTED_PORT_COUNT == 4u,
    "RC2 expects all four Joybus ports to be implemented"
);
_Static_assert(
    sizeof(JOYBUS_PORT_BINDINGS) / sizeof(JOYBUS_PORT_BINDINGS[0]) == 4u,
    "Expected exactly four Joybus port bindings"
);

#define FW_VERSION_MAJOR 0u
#define FW_VERSION_MINOR 2u

#define FLAG_ACK_REQUESTED 0x01u
#define ALLOWED_FLAGS FLAG_ACK_REQUESTED

#define MSG_HELLO             0x01u
#define MSG_HELLO_RESP        0x81u
#define MSG_HEARTBEAT         0x02u
#define MSG_HEARTBEAT_RESP    0x82u
#define MSG_INPUT_STATE       0x10u

#define MSG_PAK_MOUNT         0x20u
#define MSG_PAK_UPLOAD_CHUNK  0x21u
#define MSG_PAK_DIRTY_REQUEST 0x22u
#define MSG_PAK_DIRTY_CHUNK   0x23u
#define MSG_PAK_FLUSH_ACK     0x24u

#define MSG_ERROR             0x7Fu

// Current firmware capability bits. These are firmware-defined until a future spec revision
// assigns a formal capability-bit table.
#define CAP_BASIC_CONTROLLER (1u << 0)
#define CAP_HOST_WATCHDOG    (1u << 1)
#define CAP_CONTROLLER_PAK   (1u << 2)
#define CURRENT_CAPABILITIES (CAP_BASIC_CONTROLLER | CAP_HOST_WATCHDOG | CAP_CONTROLLER_PAK)

#define ACC_NONE           0u
#define ACC_CONTROLLER_PAK 1u
#define ACC_RUMBLE_PAK     2u

#define HOST_STATE_TIMEOUT_US 500000u

#define MEMPAK_SIZE_BYTES 32768u
#define MEMPAK_BLOCK_SIZE 32u
#define MEMPAK_BLOCK_COUNT (MEMPAK_SIZE_BYTES / MEMPAK_BLOCK_SIZE)
#define MEMPAK_DIRTY_MAP_BYTES (MEMPAK_BLOCK_COUNT / 8u)
#define PAK_READ_REPLY_BYTES 33u
#define PAK_ADDRESS_CRC_MASK 0x001Fu
#define PAK_ADDRESS_DATA_MASK 0xFFE0u

#define RX_STREAM_CAPACITY 300u
#define MAX_RAW_FRAME 300u
#define MAX_ENCODED_FRAME 304u

#define N64_ID0 0x05u
#define N64_ID1 0x00u

#define N64_STATUS_PAK_INSERTED 0x01u
#define N64_STATUS_NO_PAK       0x02u
#define N64_STATUS_PAK_CHANGED  0x03u

#define JOYBUS_CMD_INFO      0x00u
#define JOYBUS_CMD_POLL      0x01u
#define JOYBUS_CMD_PAK_READ  0x02u
#define JOYBUS_CMD_PAK_WRITE 0x03u
#define JOYBUS_CMD_RESET     0xFFu

// HEARTBEAT_RESP per-port status bits.
#define PORT_STATUS_CONNECTED      (1u << 0)
#define PORT_STATUS_PAK_MOUNTED    (1u << 1)
#define PORT_STATUS_PAK_DIRTY      (1u << 2)
#define PORT_STATUS_RUMBLE_ACTIVE  (1u << 3)

typedef enum {
    ERR_UNSUPPORTED_VERSION = 1,
    ERR_INVALID_FLAGS = 2,
    ERR_INVALID_CONSOLE = 3,
    ERR_INVALID_PORT = 4,
    ERR_INVALID_PAYLOAD_LENGTH = 5,
    ERR_INVALID_PAYLOAD = 6,
    ERR_UNSUPPORTED_MESSAGE = 7,
    ERR_UNSUPPORTED_FEATURE = 8,
    ERR_INVALID_HEADER = 9,
} protocol_error_code_t;

// ERROR payload is a firmware extension because the supplied spec names ERROR but
// does not define its payload:
//   byte 0 = protocol_error_code_t
//   byte 1 = offending msg_type
//   byte 2 = detail
//   byte 3 = reserved (0)
typedef struct {
    volatile uint32_t meta_word;
    volatile uint32_t poll_word;
} __attribute__((aligned(4))) shared_port_state_t;

_Static_assert(sizeof(shared_port_state_t) == 8, "shared state must be two words");
_Static_assert(_Alignof(shared_port_state_t) >= 4, "shared state must be aligned");
_Static_assert(MEMPAK_SIZE_BYTES == 32768u, "Controller Pak image must be 32 KB");
_Static_assert(MEMPAK_BLOCK_SIZE == 32u, "Controller Pak block size must be 32 bytes");
_Static_assert(MEMPAK_BLOCK_COUNT == 1024u, "Controller Pak must have 1024 blocks");
_Static_assert(MEMPAK_DIRTY_MAP_BYTES == 128u, "Controller Pak dirty map must be 128 bytes");
_Static_assert(PAK_READ_REPLY_BYTES == 33u, "Controller Pak read reply must be 33 bytes");

static shared_port_state_t shared_state[4] __attribute__((aligned(4)));

static uint32_t host_last_update_us[4];
static uint32_t host_watchdog_disconnects[4];

static joybus_port_runtime_t joybus_runtime[4];

// Controller Pak live RAM state.
// The desktop owns persistent .mpk files. The Pico owns the live SRAM copy
// used by real-time Joybus Pak read/write commands.
static uint8_t mempak[IMPLEMENTED_PORT_COUNT][MEMPAK_SIZE_BYTES]
    __attribute__((aligned(4)));
static const uint8_t mempak_zero_block[MEMPAK_BLOCK_SIZE]
    __attribute__((aligned(4))) = {0};
static uint8_t pak_dirty_map[IMPLEMENTED_PORT_COUNT][MEMPAK_DIRTY_MAP_BYTES]
    __attribute__((aligned(4)));
static uint8_t pak_response_buffer[IMPLEMENTED_PORT_COUNT][PAK_READ_REPLY_BYTES]
    __attribute__((aligned(4)));

// Word-sized state is used so Core 0/Core 1 can later exchange Pak status
// using aligned 32-bit reads/writes.
static volatile uint32_t pak_mounted_word[IMPLEMENTED_PORT_COUNT];
// Incremented each time a Controller Pak is newly mounted. Core 1 compares
// this against pak_seen_generation to report status 0x03 once without
// clearing a cross-core flag.
static volatile uint32_t pak_mount_generation[IMPLEMENTED_PORT_COUNT];
static volatile uint32_t pak_seen_generation[IMPLEMENTED_PORT_COUNT];
static volatile uint32_t pak_dirty_count[IMPLEMENTED_PORT_COUNT];

typedef struct {
    volatile uint32_t valid;
    uint16_t address;
    uint8_t data[MEMPAK_BLOCK_SIZE];
} pending_pak_write_t;

static pending_pak_write_t pending_pak_write[IMPLEMENTED_PORT_COUNT]
    __attribute__((aligned(4)));

static volatile uint32_t jb_pak_read_rx = 0;
static volatile uint32_t jb_pak_write_rx = 0;
static volatile uint32_t jb_pak_write_queue = 0;
static volatile uint32_t jb_pak_write_drop = 0;
static volatile uint32_t jb_pak_write_commit = 0;
static volatile uint32_t jb_pak_rx_timeout = 0;
static volatile uint32_t jb_pak_addr_crc_bad = 0;

static uint8_t rx_stream[RX_STREAM_CAPACITY];
static uint rx_stream_len = 0;

static uint32_t pkt_ok = 0;
static uint32_t pkt_bad = 0;

static volatile uint32_t jb_cmd_total = 0;
static volatile uint32_t jb_cmd_00 = 0;
static volatile uint32_t jb_cmd_ff = 0;
static volatile uint32_t jb_cmd_01 = 0;
static volatile uint32_t jb_reply_identity = 0;
static volatile uint32_t jb_reply_poll = 0;
static volatile uint32_t jb_tx_timeout = 0;
static volatile uint32_t jb_unsupported = 0;
static volatile uint32_t jb_disconnected = 0;

static bool pak_port_valid(uint port) {
    return port < IMPLEMENTED_PORT_COUNT;
}


static void mark_pak_dirty_chunk(uint port, uint16_t offset) {
    if (!pak_port_valid(port)) {
        return;
    }

    uint block = offset / MEMPAK_BLOCK_SIZE;
    if (block >= MEMPAK_BLOCK_COUNT) {
        return;
    }

    uint byte_index = block / 8u;
    uint bit_index = block % 8u;
    uint8_t mask = (uint8_t)(1u << bit_index);

    if ((pak_dirty_map[port][byte_index] & mask) == 0u) {
        pak_dirty_map[port][byte_index] |= mask;
        pak_dirty_count[port]++;
    }
}

static bool pak_is_mounted(uint port) {
    return pak_port_valid(port) && pak_mounted_word[port] != 0u;
}


static bool pak_has_dirty_chunks(uint port) {
    return pak_port_valid(port) && pak_dirty_count[port] != 0u;
}

static void clear_pak_port_state(uint port) {
    if (!pak_port_valid(port)) {
        return;
    }

    memset(mempak[port], 0, sizeof(mempak[port]));
    memset(pak_dirty_map[port], 0, sizeof(pak_dirty_map[port]));
    memset(pak_response_buffer[port], 0, sizeof(pak_response_buffer[port]));

    __dmb();
    pak_mounted_word[port] = 0u;
    pak_seen_generation[port] = pak_mount_generation[port];
    pak_dirty_count[port] = 0u;
}

static void init_pak_state(void) {
    for (uint port = 0; port < IMPLEMENTED_PORT_COUNT; port++) {
        clear_pak_port_state(port);
    }
}

static void mount_controller_pak(uint port) {
    if (!pak_port_valid(port)) {
        return;
    }

    // A new mount starts from a clean RAM image. The desktop must upload
    // the full 32 KB .mpk image using PAK_UPLOAD_CHUNK messages.
    clear_pak_port_state(port);

    pak_mount_generation[port]++;
    __dmb();
    pak_mounted_word[port] = 1u;
}

static bool pak_upload_chunk(
    uint port,
    uint16_t offset,
    const uint8_t *data,
    uint8_t length
) {
    if (!pak_port_valid(port) || data == NULL) {
        return false;
    }

    if (!pak_is_mounted(port)) {
        return false;
    }

    if (length != MEMPAK_BLOCK_SIZE) {
        return false;
    }

    if ((offset & (MEMPAK_BLOCK_SIZE - 1u)) != 0u) {
        return false;
    }

    if ((uint32_t)offset + length > MEMPAK_SIZE_BYTES) {
        return false;
    }

    memcpy(&mempak[port][offset], data, length);

    // Uploading from desktop defines the clean baseline. Dirty bits are only
    // for later N64-side writes, not for initial desktop uploads.
    return true;
}

static uint16_t crc16_ccitt(const uint8_t *data, uint len) {
    uint16_t crc = 0xFFFFu;
    for (uint i = 0; i < len; i++) {
        crc ^= (uint16_t)data[i] << 8;
        for (uint bit = 0; bit < 8; bit++) {
            crc = (crc & 0x8000u)
                ? (uint16_t)((crc << 1) ^ 0x1021u)
                : (uint16_t)(crc << 1);
        }
    }
    return crc;
}

static uint8_t mempak_data_crc8(const uint8_t *data) {
    // N64 Controller Pak data CRC:
    // seed = 0x00, polynomial = 0x85, over exactly 32 bytes.
    uint8_t crc = 0u;

    for (uint i = 0; i < MEMPAK_BLOCK_SIZE; i++) {
        crc ^= data[i];

        for (uint bit = 0; bit < 8u; bit++) {
            if ((crc & 0x80u) != 0u) {
                crc = (uint8_t)((crc << 1) ^ 0x85u);
            } else {
                crc = (uint8_t)(crc << 1);
            }
        }
    }

    return crc;
}

static uint8_t mempak_address_checksum(uint16_t address) {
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

    for (uint i = 0; i < 11u; i++) {
        uint bit = 15u - i;
        if ((address & (1u << bit)) != 0u) {
            checksum ^= checksum_table[i];
        }
    }

    return checksum & 0x1Fu;
}

static bool mempak_address_crc_valid(uint16_t address) {
    uint8_t provided_crc = (uint8_t)(address & PAK_ADDRESS_CRC_MASK);
    uint8_t expected_crc = mempak_address_checksum(address);
    return provided_crc == expected_crc;
}

static uint16_t mempak_aligned_offset(uint16_t address) {
    return (uint16_t)(address & PAK_ADDRESS_DATA_MASK);
}



static void service_pending_pak_writes(void) {
    for (uint port = 0; port < IMPLEMENTED_PORT_COUNT; port++) {
        if (pending_pak_write[port].valid == 0u) {
            continue;
        }

        __dmb();

        uint16_t pak_address = pending_pak_write[port].address;
        uint8_t data[MEMPAK_BLOCK_SIZE];
        memcpy(data, pending_pak_write[port].data, MEMPAK_BLOCK_SIZE);

        if (!mempak_address_crc_valid(pak_address)) {
            jb_pak_addr_crc_bad++;
        }

        uint16_t offset = mempak_aligned_offset(pak_address);

        if ((uint32_t)offset + MEMPAK_BLOCK_SIZE <= MEMPAK_SIZE_BYTES) {
            if (!pak_is_mounted(port)) {
                // Do not clear the entire Pak image from the Joybus timing path.
                // Mount here on Core 0 only and mark a newly changed Pak so
                // the next Info/Reset handshake reports status 0x03 once.
                pak_mount_generation[port]++;
                __dmb();
                pak_mounted_word[port] = 1u;
            }

            memcpy(&mempak[port][offset], data, MEMPAK_BLOCK_SIZE);
            mark_pak_dirty_chunk(port, offset);
            __dmb();
            jb_pak_write_commit++;
        }

        pending_pak_write[port].valid = 0u;
    }
}

static int cobs_decode(
    const uint8_t *input,
    uint input_len,
    uint8_t *output,
    uint output_capacity
) {
    uint input_index = 0;
    uint output_index = 0;

    while (input_index < input_len) {
        uint8_t code = input[input_index++];

        if (code == 0u) {
            return -1;
        }

        uint copy_count = (uint)code - 1u;
        if (input_index + copy_count > input_len) {
            return -1;
        }
        if (output_index + copy_count > output_capacity) {
            return -1;
        }
        for (uint i = 0; i < copy_count; i++) {
            if (output_index >= output_capacity) {
                return -1;
            }
            output[output_index++] = input[input_index++];
        }

        if (code != 0xFFu && input_index < input_len) {
            if (output_index >= output_capacity) {
                return -1;
            }
            output[output_index++] = 0u;
        }
    }

    return (int)output_index;
}

static int cobs_encode(
    const uint8_t *input,
    uint input_len,
    uint8_t *output,
    uint output_capacity
) {
    if (output_capacity == 0u) {
        return -1;
    }

    uint read_index = 0;
    uint write_index = 1;
    uint code_index = 0;
    uint8_t code = 1;

    while (read_index < input_len) {
        uint8_t byte = input[read_index++];

        if (byte == 0u) {
            if (code_index >= output_capacity) {
                return -1;
            }
            output[code_index] = code;
            code_index = write_index++;
            code = 1;

            if (write_index > output_capacity) {
                return -1;
            }
            continue;
        }

        if (write_index >= output_capacity) {
            return -1;
        }

        output[write_index++] = byte;
        code++;

        if (code == 0xFFu) {
            if (code_index >= output_capacity) {
                return -1;
            }
            output[code_index] = code;
            code_index = write_index++;
            code = 1;

            if (write_index > output_capacity) {
                return -1;
            }
        }
    }

    if (code_index >= output_capacity) {
        return -1;
    }

    output[code_index] = code;
    return (int)write_index;
}

static bool send_protocol_frame(
    uint8_t msg_type,
    uint8_t port,
    uint16_t seq,
    const uint8_t *payload,
    uint16_t payload_len
) {
    if ((uint)MIN_HEADER_LEN + payload_len + 2u > MAX_RAW_FRAME) {
        return false;
    }

    uint8_t raw[MAX_RAW_FRAME];
    uint8_t encoded[MAX_ENCODED_FRAME];

    raw[0] = MAGIC0;
    raw[1] = MAGIC1;
    raw[2] = PROTO_VERSION;
    raw[3] = MIN_HEADER_LEN;
    raw[4] = msg_type;
    raw[5] = 0u;
    raw[6] = CONSOLE_N64;
    raw[7] = port;
    raw[8] = (uint8_t)(seq & 0xFFu);
    raw[9] = (uint8_t)(seq >> 8);
    raw[10] = (uint8_t)(payload_len & 0xFFu);
    raw[11] = (uint8_t)(payload_len >> 8);

    if (payload_len > 0u && payload != NULL) {
        memcpy(raw + MIN_HEADER_LEN, payload, payload_len);
    }

    uint raw_without_crc = MIN_HEADER_LEN + payload_len;
    uint16_t crc = crc16_ccitt(raw, raw_without_crc);
    raw[raw_without_crc] = (uint8_t)(crc & 0xFFu);
    raw[raw_without_crc + 1u] = (uint8_t)(crc >> 8);

    int encoded_len = cobs_encode(
        raw,
        raw_without_crc + 2u,
        encoded,
        sizeof(encoded)
    );

    if (encoded_len <= 0) {
        return false;
    }

    for (int i = 0; i < encoded_len; i++) {
        putchar_raw(encoded[i]);
    }
    putchar_raw(0);
    stdio_flush();
    return true;
}

static void send_error(
    uint16_t seq,
    uint8_t port,
    uint8_t offending_msg_type,
    protocol_error_code_t code,
    uint8_t detail
) {
    uint8_t payload[4] = {
        (uint8_t)code,
        offending_msg_type,
        detail,
        0u,
    };
    (void)send_protocol_frame(MSG_ERROR, port, seq, payload, sizeof(payload));
}

static void send_hello_response(uint16_t seq) {
    uint32_t capabilities = CURRENT_CAPABILITIES;
    uint8_t payload[8] = {
        FW_VERSION_MAJOR,
        FW_VERSION_MINOR,
        CONSOLE_N64,
        IMPLEMENTED_PORT_COUNT,
        (uint8_t)(capabilities & 0xFFu),
        (uint8_t)((capabilities >> 8) & 0xFFu),
        (uint8_t)((capabilities >> 16) & 0xFFu),
        (uint8_t)((capabilities >> 24) & 0xFFu),
    };

    (void)send_protocol_frame(
        MSG_HELLO_RESP,
        PORT_GLOBAL,
        seq,
        payload,
        sizeof(payload)
    );
}

static uint8_t build_port_status(uint port) {
    if (port >= IMPLEMENTED_PORT_COUNT) {
        return 0u;
    }

    uint32_t meta = shared_state[port].meta_word;
    bool connected = ((meta >> 24) & 1u) != 0u;
    uint8_t status = 0u;

    if (connected) {
        status |= PORT_STATUS_CONNECTED;
    }

    if (pak_is_mounted(port)) {
        status |= PORT_STATUS_PAK_MOUNTED;
    }

    if (pak_has_dirty_chunks(port)) {
        status |= PORT_STATUS_PAK_DIRTY;
    }

    // TODO(Rumble): OR PORT_STATUS_RUMBLE_ACTIVE from the future Rumble
    // shared state once that subsystem is implemented.
    return status;
}

static void send_heartbeat_response(uint16_t seq) {
    uint8_t payload[4] = {
        build_port_status(0),
        build_port_status(1),
        build_port_status(2),
        build_port_status(3),
    };

    (void)send_protocol_frame(
        MSG_HEARTBEAT_RESP,
        PORT_GLOBAL,
        seq,
        payload,
        sizeof(payload)
    );
}

static bool pak_dirty_block_is_set(uint port, uint block) {
    if (!pak_port_valid(port) || block >= MEMPAK_BLOCK_COUNT) {
        return false;
    }

    uint byte_index = block / 8u;
    uint bit_index = block % 8u;
    uint8_t mask = (uint8_t)(1u << bit_index);

    return (pak_dirty_map[port][byte_index] & mask) != 0u;
}

static void clear_pak_dirty_state(uint port) {
    if (!pak_port_valid(port)) {
        return;
    }

    memset(pak_dirty_map[port], 0, sizeof(pak_dirty_map[port]));
    __dmb();
    pak_dirty_count[port] = 0u;
}

static bool send_pak_dirty_chunk(
    uint port,
    uint16_t seq,
    uint16_t offset
) {
    if (!pak_port_valid(port)) {
        return false;
    }

    if ((offset & (MEMPAK_BLOCK_SIZE - 1u)) != 0u) {
        return false;
    }

    if ((uint32_t)offset + MEMPAK_BLOCK_SIZE > MEMPAK_SIZE_BYTES) {
        return false;
    }

    uint8_t payload[3u + MEMPAK_BLOCK_SIZE];

    payload[0] = (uint8_t)(offset & 0xFFu);
    payload[1] = (uint8_t)(offset >> 8);
    payload[2] = MEMPAK_BLOCK_SIZE;

    memcpy(payload + 3u, &mempak[port][offset], MEMPAK_BLOCK_SIZE);

    return send_protocol_frame(
        MSG_PAK_DIRTY_CHUNK,
        (uint8_t)port,
        seq,
        payload,
        sizeof(payload)
    );
}

static void send_pak_dirty_chunks(uint port, uint16_t seq) {
    if (!pak_port_valid(port)) {
        return;
    }

    if (!pak_is_mounted(port)) {
        return;
    }

    for (uint block = 0u; block < MEMPAK_BLOCK_COUNT; block++) {
        if (!pak_dirty_block_is_set(port, block)) {
            continue;
        }

        uint16_t offset = (uint16_t)(block * MEMPAK_BLOCK_SIZE);

        if (!send_pak_dirty_chunk(port, seq, offset)) {
            return;
        }
    }
}

static uint8_t identity_status_from_accessory(uint8_t accessory) {
    switch (accessory) {
        case ACC_CONTROLLER_PAK:
            return N64_STATUS_PAK_INSERTED;

        case ACC_NONE:
        default:
            return N64_STATUS_NO_PAK;
    }
}

static uint32_t build_meta_word(
    bool connected,
    uint8_t accessory
) {
    uint8_t identity_status =
        identity_status_from_accessory(accessory);

    return ((uint32_t)N64_ID0) |
           ((uint32_t)N64_ID1 << 8) |
           ((uint32_t)identity_status << 16) |
           ((uint32_t)(connected ? 1u : 0u) << 24);
}

static void publish_port_state(
    uint port,
    bool connected,
    uint32_t poll_word,
    uint8_t new_accessory_mode
) {
    // Publish payload first and connected state last. Core 1 reads connected
    // and identity status from meta_word before consuming poll_word.
    uint8_t effective_accessory =
        connected ? new_accessory_mode : ACC_NONE;

    shared_state[port].poll_word = connected ? poll_word : 0u;
    __dmb();
    shared_state[port].meta_word =
        build_meta_word(connected, effective_accessory);
}

static void handle_valid_frame(const uint8_t *frame, uint len) {
    uint8_t version = frame[2];
    uint8_t header_len = frame[3];
    uint8_t msg_type = frame[4];
    uint8_t flags = frame[5];
    uint8_t console_id = frame[6];
    uint8_t port = frame[7];
    uint16_t seq = (uint16_t)frame[8] | ((uint16_t)frame[9] << 8);
    uint16_t payload_len =
        (uint16_t)frame[10] | ((uint16_t)frame[11] << 8);

    if (version != PROTO_VERSION) {
        pkt_bad++;
        send_error(
            seq,
            port,
            msg_type,
            ERR_UNSUPPORTED_VERSION,
            version
        );
        return;
    }

    if (header_len != MIN_HEADER_LEN) {
        pkt_bad++;
        send_error(
            seq,
            port,
            msg_type,
            ERR_INVALID_HEADER,
            header_len
        );
        return;
    }

    if ((flags & (uint8_t)~ALLOWED_FLAGS) != 0u) {
        pkt_bad++;
        send_error(seq, port, msg_type, ERR_INVALID_FLAGS, flags);
        return;
    }

    if (console_id != CONSOLE_N64) {
        pkt_bad++;
        send_error(
            seq,
            port,
            msg_type,
            ERR_INVALID_CONSOLE,
            console_id
        );
        return;
    }

    const uint8_t *payload = frame + MIN_HEADER_LEN;
    (void)len;

    switch (msg_type) {
        case MSG_HELLO:
            if (port != PORT_GLOBAL) {
                pkt_bad++;
                send_error(seq, port, msg_type, ERR_INVALID_PORT, port);
                return;
            }
            if (payload_len != 0u) {
                pkt_bad++;
                send_error(
                    seq,
                    port,
                    msg_type,
                    ERR_INVALID_PAYLOAD_LENGTH,
                    (uint8_t)payload_len
                );
                return;
            }

            pkt_ok++;
            send_hello_response(seq);
            return;

        case MSG_HEARTBEAT:
            if (port != PORT_GLOBAL) {
                pkt_bad++;
                send_error(seq, port, msg_type, ERR_INVALID_PORT, port);
                return;
            }
            if (payload_len != 0u) {
                pkt_bad++;
                send_error(
                    seq,
                    port,
                    msg_type,
                    ERR_INVALID_PAYLOAD_LENGTH,
                    (uint8_t)payload_len
                );
                return;
            }

            pkt_ok++;
            send_heartbeat_response(seq);
            return;

        case MSG_INPUT_STATE: {
            if (port >= IMPLEMENTED_PORT_COUNT) {
                pkt_bad++;
                send_error(seq, port, msg_type, ERR_INVALID_PORT, port);
                return;
            }
            if (payload_len != 8u) {
                pkt_bad++;
                send_error(
                    seq,
                    port,
                    msg_type,
                    ERR_INVALID_PAYLOAD_LENGTH,
                    (uint8_t)payload_len
                );
                return;
            }

            uint8_t connected = payload[0];
            uint8_t accessory = payload[5];

            if (connected > 1u || payload[6] != 0u || payload[7] != 0u) {
                pkt_bad++;
                send_error(seq, port, msg_type, ERR_INVALID_PAYLOAD, 0u);
                return;
            }

            if (accessory == ACC_CONTROLLER_PAK) {
                if (connected != 0u && !pak_is_mounted(port)) {
                    pkt_bad++;
                    send_error(
                        seq,
                        port,
                        msg_type,
                        ERR_INVALID_PAYLOAD,
                        accessory
                    );
                    return;
                }
            } else if (accessory != ACC_NONE) {
                pkt_bad++;
                send_error(
                    seq,
                    port,
                    msg_type,
                    ERR_UNSUPPORTED_FEATURE,
                    accessory
                );
                return;
            }

            uint16_t buttons16 =
                (uint16_t)payload[1] |
                ((uint16_t)payload[2] << 8);

            uint8_t buttons0 = (uint8_t)(buttons16 >> 8);
            uint8_t buttons1 = (uint8_t)(buttons16 & 0xFFu);
            uint8_t stick_x = payload[3];
            uint8_t stick_y = payload[4];

            uint32_t poll_word =
                ((uint32_t)buttons0 << 24) |
                ((uint32_t)buttons1 << 16) |
                ((uint32_t)stick_x << 8) |
                (uint32_t)stick_y;

            publish_port_state(
                port,
                connected != 0u,
                poll_word,
                accessory
            );

            host_last_update_us[port] = time_us_32();
            pkt_ok++;
            return;
        }

        case MSG_PAK_MOUNT:
            if (port >= IMPLEMENTED_PORT_COUNT) {
                pkt_bad++;
                send_error(seq, port, msg_type, ERR_INVALID_PORT, port);
                return;
            }

            if (payload_len != 0u) {
                pkt_bad++;
                send_error(
                    seq,
                    port,
                    msg_type,
                    ERR_INVALID_PAYLOAD_LENGTH,
                    (uint8_t)payload_len
                );
                return;
            }

            mount_controller_pak(port);
            pkt_ok++;
            return;

        case MSG_PAK_UPLOAD_CHUNK: {
            if (port >= IMPLEMENTED_PORT_COUNT) {
                pkt_bad++;
                send_error(seq, port, msg_type, ERR_INVALID_PORT, port);
                return;
            }

            if (payload_len < 3u) {
                pkt_bad++;
                send_error(
                    seq,
                    port,
                    msg_type,
                    ERR_INVALID_PAYLOAD_LENGTH,
                    (uint8_t)payload_len
                );
                return;
            }

            uint16_t pak_offset =
                (uint16_t)payload[0] |
                ((uint16_t)payload[1] << 8);
            uint8_t chunk_len = payload[2];

            if (payload_len != (uint16_t)(3u + chunk_len)) {
                pkt_bad++;
                send_error(
                    seq,
                    port,
                    msg_type,
                    ERR_INVALID_PAYLOAD_LENGTH,
                    (uint8_t)payload_len
                );
                return;
            }

            if (!pak_upload_chunk(
                    port,
                    pak_offset,
                    payload + 3u,
                    chunk_len
                )) {
                pkt_bad++;
                send_error(seq, port, msg_type, ERR_INVALID_PAYLOAD, 0u);
                return;
            }

            pkt_ok++;
            return;
        }

        case MSG_PAK_DIRTY_REQUEST:
            if (port >= IMPLEMENTED_PORT_COUNT) {
                pkt_bad++;
                send_error(seq, port, msg_type, ERR_INVALID_PORT, port);
                return;
            }

            if (payload_len != 0u) {
                pkt_bad++;
                send_error(
                    seq,
                    port,
                    msg_type,
                    ERR_INVALID_PAYLOAD_LENGTH,
                    (uint8_t)payload_len
                );
                return;
            }

            pkt_ok++;
            send_pak_dirty_chunks(port, seq);
            return;

        case MSG_PAK_FLUSH_ACK:
            if (port >= IMPLEMENTED_PORT_COUNT) {
                pkt_bad++;
                send_error(seq, port, msg_type, ERR_INVALID_PORT, port);
                return;
            }

            if (payload_len != 0u) {
                pkt_bad++;
                send_error(
                    seq,
                    port,
                    msg_type,
                    ERR_INVALID_PAYLOAD_LENGTH,
                    (uint8_t)payload_len
                );
                return;
            }

            clear_pak_dirty_state(port);
            pkt_ok++;
            return;

        default:
            pkt_bad++;
            send_error(
                seq,
                port,
                msg_type,
                ERR_UNSUPPORTED_MESSAGE,
                msg_type
            );
            return;
    }
}

static void process_decoded_frame(const uint8_t *frame, uint len) {
    if (len < MIN_HEADER_LEN + 2u) {
        pkt_bad++;
        return;
    }

    if (frame[0] != MAGIC0 || frame[1] != MAGIC1) {
        pkt_bad++;
        return;
    }

    // Validate CRC before trusting header metadata enough to send an ERROR.
    // CRC-invalid noise is still dropped silently because its sequence and
    // message fields cannot be trusted.
    uint16_t received_crc =
        (uint16_t)frame[len - 2u] |
        ((uint16_t)frame[len - 1u] << 8);

    if (crc16_ccitt(frame, len - 2u) != received_crc) {
        pkt_bad++;
        return;
    }

    uint8_t header_len = frame[3];
    if (header_len != MIN_HEADER_LEN) {
        uint8_t msg_type = frame[4];
        uint8_t port = frame[7];
        uint16_t seq =
            (uint16_t)frame[8] | ((uint16_t)frame[9] << 8);

        pkt_bad++;
        send_error(
            seq,
            port,
            msg_type,
            ERR_INVALID_HEADER,
            header_len
        );
        return;
    }

    uint16_t payload_len =
        (uint16_t)frame[10] | ((uint16_t)frame[11] << 8);

    if (len != (uint)header_len + payload_len + 2u) {
        pkt_bad++;
        return;
    }

    handle_valid_frame(frame, len);
}

static void service_usb_receive(void) {
    int ch = getchar_timeout_us(0);

    while (ch != PICO_ERROR_TIMEOUT) {
        if (ch == 0) {
            if (rx_stream_len > 0u) {
                uint8_t decoded[MAX_RAW_FRAME];
                int decoded_len = cobs_decode(
                    rx_stream,
                    rx_stream_len,
                    decoded,
                    sizeof(decoded)
                );

                if (decoded_len > 0) {
                    process_decoded_frame(decoded, (uint)decoded_len);
                } else {
                    pkt_bad++;
                }
            }

            rx_stream_len = 0u;
        } else if (rx_stream_len < sizeof(rx_stream)) {
            rx_stream[rx_stream_len++] = (uint8_t)ch;
        } else {
            rx_stream_len = 0u;
            pkt_bad++;
        }

        ch = getchar_timeout_us(0);
    }
}

static void service_host_watchdog(void) {
    uint32_t now = time_us_32();

    for (uint port = 0; port < IMPLEMENTED_PORT_COUNT; port++) {
        uint32_t meta = shared_state[port].meta_word;
        bool connected = ((meta >> 24) & 1u) != 0u;

        if (!connected) {
            continue;
        }

        if ((uint32_t)(now - host_last_update_us[port]) <
            HOST_STATE_TIMEOUT_US) {
            continue;
        }

        publish_port_state(port, false, 0u, ACC_NONE);
        host_watchdog_disconnects[port]++;
    }
}

static uint32_t build_identity_reply_word(uint32_t meta_word) {
    uint8_t id0 = (uint8_t)(meta_word & 0xFFu);
    uint8_t id1 = (uint8_t)((meta_word >> 8) & 0xFFu);
    uint8_t status = (uint8_t)((meta_word >> 16) & 0xFFu);

    return ((uint32_t)id0 << 24) |
           ((uint32_t)id1 << 16) |
           ((uint32_t)status << 8);
}

static void rearm_rx_sm(
    PIO rx_pio,
    uint rx_sm,
    uint rx_offset
) {
    pio_sm_clear_fifos(rx_pio, rx_sm);
    pio_sm_restart(rx_pio, rx_sm);
    pio_sm_clkdiv_restart(rx_pio, rx_sm);
    pio_sm_exec(rx_pio, rx_sm, pio_encode_jmp(rx_offset));
    pio_sm_set_enabled(rx_pio, rx_sm, true);
}

static void pause_rx_sm(
    PIO rx_pio,
    uint rx_sm
) {
    pio_sm_set_enabled(rx_pio, rx_sm, false);
    pio_sm_clear_fifos(rx_pio, rx_sm);
}

static void wait_one_byte_command_stop_guard(void) {
    // The streaming RX PIO pushes the command byte immediately after the
    // 8 command bits. For one-byte Joybus commands, the console still has
    // a final stop pulse after the command byte.
    //
    // Wait briefly before replying so the first controller reply bit is not
    // sampled as idle-high by the fake console / N64.
    //
    // Future Pak 0x02/0x03 support must drain the remaining command bytes
    // first, then apply the appropriate final stop/reply timing.
    busy_wait_us(4);
}

static bool drain_joybus_extra_bytes(
    joybus_port_runtime_t *runtime,
    uint8_t *out,
    uint count,
    uint timeout_us
) {
    if (runtime == NULL || out == NULL) {
        return false;
    }

    uint received = 0u;
    absolute_time_t deadline = make_timeout_time_us(timeout_us);

    while (received < count) {
        if (!pio_sm_is_rx_fifo_empty(runtime->rx_pio, runtime->rx_sm)) {
            uint32_t raw = pio_sm_get(runtime->rx_pio, runtime->rx_sm);
            out[received++] = (uint8_t)(raw & 0xFFu);
            continue;
        }

        if (time_reached(deadline)) {
            return false;
        }

        tight_loop_contents();
    }

    return true;
}


static void queue_pak_write_from_joybus(
    uint port,
    uint16_t address,
    const uint8_t *data
) {
    if (port >= IMPLEMENTED_PORT_COUNT || data == NULL) {
        return;
    }

    if (pending_pak_write[port].valid != 0u) {
        jb_pak_write_drop++;
        return;
    }

    pending_pak_write[port].address = address;
    memcpy(pending_pak_write[port].data, data, MEMPAK_BLOCK_SIZE);

    __dmb();
    pending_pak_write[port].valid = 1u;
    jb_pak_write_queue++;
}


static void finish_joybus_reply(
    joybus_port_runtime_t *runtime,
    bool success
) {
    if (success) {
        if (runtime->reply_kind == JOYBUS_REPLY_IDENTITY) {
            jb_reply_identity++;
        } else if (runtime->reply_kind == JOYBUS_REPLY_POLL) {
            jb_reply_poll++;
        }
    } else {
        jb_tx_timeout++;
    }

    pio_interrupt_clear(runtime->tx_pio, runtime->tx_sm);

    // Safety: if a TX timeout ever happens, do not leave stale reply
    // words in the TX FIFO before the next Joybus command on this port.
    pio_sm_clear_fifos(runtime->tx_pio, runtime->tx_sm);

    rearm_rx_sm(runtime->rx_pio, runtime->rx_sm, runtime->rx_offset);

    runtime->reply_kind = JOYBUS_REPLY_NONE;
    runtime->service_state = JOYBUS_PORT_LISTENING;
}

static void service_joybus_tx_completion(
    joybus_port_runtime_t *runtime
) {
    if (runtime->service_state != JOYBUS_PORT_SENDING) {
        return;
    }

    if (pio_interrupt_get(runtime->tx_pio, runtime->tx_sm)) {
        finish_joybus_reply(runtime, true);
        return;
    }

    if (time_reached(runtime->tx_deadline)) {
        finish_joybus_reply(runtime, false);
        return;
    }
}

static void start_joybus_reply(
    joybus_port_runtime_t *runtime,
    uint bit_count,
    uint32_t reply_word,
    joybus_reply_kind_t reply_kind
) {
    pio_sm_set_enabled(runtime->rx_pio, runtime->rx_sm, false);
    pio_sm_clear_fifos(runtime->rx_pio, runtime->rx_sm);
    pio_interrupt_clear(runtime->tx_pio, runtime->tx_sm);

    uint32_t count_word = (uint32_t)(bit_count - 1u);
    pio_sm_put_blocking(runtime->tx_pio, runtime->tx_sm, count_word);
    pio_sm_put_blocking(runtime->tx_pio, runtime->tx_sm, reply_word);

    runtime->reply_kind = reply_kind;
    runtime->tx_deadline = make_timeout_time_us(500);
    runtime->service_state = JOYBUS_PORT_SENDING;
}


static void start_joybus_reply_bytes(
    joybus_port_runtime_t *runtime,
    const uint8_t *data,
    uint byte_count,
    joybus_reply_kind_t reply_kind
) {
    if (runtime == NULL || data == NULL || byte_count == 0u) {
        return;
    }

    uint bit_count = byte_count * 8u;

    pio_sm_set_enabled(runtime->rx_pio, runtime->rx_sm, false);
    pio_sm_clear_fifos(runtime->rx_pio, runtime->rx_sm);
    pio_interrupt_clear(runtime->tx_pio, runtime->tx_sm);
    pio_sm_clear_fifos(runtime->tx_pio, runtime->tx_sm);

    pio_sm_put_blocking(runtime->tx_pio, runtime->tx_sm, bit_count - 1u);

    for (uint index = 0u; index < byte_count; index += 4u) {
        uint32_t word = 0u;

        for (uint j = 0u; j < 4u; j++) {
            word <<= 8;

            if ((index + j) < byte_count) {
                word |= data[index + j];
            }
        }

        pio_sm_put_blocking(runtime->tx_pio, runtime->tx_sm, word);
    }

    runtime->reply_kind = reply_kind;
    runtime->tx_deadline = make_timeout_time_us(2500);
    runtime->service_state = JOYBUS_PORT_SENDING;
}

static void start_pak_read_reply_fast(
    joybus_port_runtime_t *runtime,
    const uint8_t *data
) {
    if (runtime == NULL) {
        return;
    }

    pio_sm_set_enabled(runtime->rx_pio, runtime->rx_sm, false);
    pio_sm_clear_fifos(runtime->rx_pio, runtime->rx_sm);
    pio_interrupt_clear(runtime->tx_pio, runtime->tx_sm);
    pio_sm_clear_fifos(runtime->tx_pio, runtime->tx_sm);

    runtime->reply_kind = JOYBUS_REPLY_NONE;
    runtime->tx_deadline = make_timeout_time_us(2500);
    runtime->service_state = JOYBUS_PORT_SENDING;

    // Start Pak READ reply as early as possible.
    pio_sm_put_blocking(
        runtime->tx_pio,
        runtime->tx_sm,
        (PAK_READ_REPLY_BYTES * 8u) - 1u
    );

    // Push first 32 data bytes as 8 words.
    // If data == NULL, reply is 32 zero bytes.
    for (uint index = 0u; index < MEMPAK_BLOCK_SIZE; index += 4u) {
        uint32_t word = 0u;

        for (uint j = 0u; j < 4u; j++) {
            uint8_t value = data != NULL ? data[index + j] : 0u;
            word = (word << 8) | value;
        }

        pio_sm_put_blocking(runtime->tx_pio, runtime->tx_sm, word);
    }

    // Push CRC after data words are queued.
    // PIO has already started sending, so CRC work no longer delays first bit.
    uint8_t crc = data != NULL ? mempak_data_crc8(data) : 0xFFu;

    pio_sm_put_blocking(
        runtime->tx_pio,
        runtime->tx_sm,
        ((uint32_t)crc << 24)
    );
}

static void service_joybus_port(uint port_index) {
    joybus_port_runtime_t *runtime =
        &joybus_runtime[port_index];

    service_joybus_tx_completion(runtime);

    if (runtime->service_state != JOYBUS_PORT_LISTENING) {
        return;
    }

    if (pio_sm_is_rx_fifo_empty(runtime->rx_pio, runtime->rx_sm)) {
        return;
    }

    uint32_t raw = pio_sm_get(runtime->rx_pio, runtime->rx_sm);
    uint8_t cmd = (uint8_t)(raw & 0xFFu);

    jb_cmd_total++;

    if (cmd == JOYBUS_CMD_PAK_READ || cmd == JOYBUS_CMD_PAK_WRITE) {
        uint8_t extra[34];
        uint extra_len = cmd == JOYBUS_CMD_PAK_READ ? 2u : 34u;

        bool drained = drain_joybus_extra_bytes(
            runtime,
            extra,
            extra_len,
            10000u
        );

        pause_rx_sm(runtime->rx_pio, runtime->rx_sm);

        if (!drained) {
            jb_pak_rx_timeout++;
            rearm_rx_sm(runtime->rx_pio, runtime->rx_sm, runtime->rx_offset);
            return;
        }

        if (cmd == JOYBUS_CMD_PAK_READ) {
            jb_pak_read_rx++;

            uint16_t pak_address =
                ((uint16_t)extra[0] << 8) | (uint16_t)extra[1];

            bool valid_address = mempak_address_crc_valid(pak_address);
            uint16_t offset = mempak_aligned_offset(pak_address);
            const uint8_t *read_data = NULL;

            if (valid_address && pak_is_mounted(port_index)) {
                if ((uint32_t)offset + MEMPAK_BLOCK_SIZE <= MEMPAK_SIZE_BYTES) {
                    __dmb();
                    read_data = &mempak[port_index][offset];
                } else {
                    // Mounted Controller Paks must still answer the accessory
                    // probe area (0x8000+) as present. Games such as Road Rash
                    // can write/read 0x8000 to distinguish Memory Pak from
                    // Rumble Pak. Returning data == NULL would send the
                    // no-accessory CRC (0xFF) and make those games conclude
                    // that no Pak is installed. A real Memory Pak returns
                    // 32 zero bytes with the normal data CRC (0x00).
                    read_data = mempak_zero_block;
                }
            } else if (!valid_address) {
                jb_pak_addr_crc_bad++;
            }

            // The streaming RX PIO pushes the final address byte before the
            // console stop bit has fully elapsed. Wait the stop-bit guard
            // before replying so a real PIF never sees the first accessory
            // reply bit during the console stop window.
            busy_wait_us(4);

            start_pak_read_reply_fast(runtime, read_data);
            return;
        }

        jb_pak_write_rx++;

        uint16_t pak_address =
            ((uint16_t)extra[0] << 8) | (uint16_t)extra[1];

        bool valid_address = mempak_address_crc_valid(pak_address);
        uint16_t offset = mempak_aligned_offset(pak_address);
        bool pak_mounted = pak_is_mounted(port_index);
        bool write_in_range =
            ((uint32_t)offset + MEMPAK_BLOCK_SIZE <= MEMPAK_SIZE_BYTES);
        bool write_probe_area =
            valid_address && pak_mounted && !write_in_range;
        bool write_allowed =
            valid_address && pak_mounted && write_in_range;
        bool write_ack_present =
            write_allowed || write_probe_area;

        uint8_t write_crc = mempak_data_crc8(&extra[2]);
        uint8_t ack_crc = write_ack_present
            ? write_crc
            : (uint8_t)(write_crc ^ 0xFFu);

        if (!valid_address) {
            jb_pak_addr_crc_bad++;
        }

        // Mounted high-address probe writes (0x8000+) are acknowledged like a
        // present Controller Pak but are not stored in the 32 KB Pak SRAM.
        // This matches games that probe this area to distinguish Memory Pak
        // from Rumble Pak without corrupting real save data.
        // Same final stop-bit guard as Pak reads. This replaces the old 35 us
        // write delay with a real-console-safe, faster reply start.
        busy_wait_us(4);

        start_joybus_reply(
            runtime,
            8u,
            ((uint32_t)ack_crc << 24),
            JOYBUS_REPLY_NONE
        );

        if (write_allowed) {
            queue_pak_write_from_joybus(
                port_index,
                pak_address,
                &extra[2]
            );
        }
        return;
    }

    // For the current spike, normal controller commands are still one-byte
    // commands. Pause RX immediately so the streaming RX program does not
    // accidentally sample the console stop bit as the start of another byte.
    pause_rx_sm(runtime->rx_pio, runtime->rx_sm);

    if (cmd == 0x00u || cmd == 0xFFu || cmd == 0x01u) {
        wait_one_byte_command_stop_guard();
    }

    if (cmd == 0x00u || cmd == 0xFFu) {
        if (cmd == 0x00u) {
            jb_cmd_00++;
        } else {
            jb_cmd_ff++;
        }

        uint32_t meta = shared_state[port_index].meta_word;
        __dmb();
        bool connected = ((meta >> 24) & 1u) != 0u;

        if (!connected) {
            jb_disconnected++;
            rearm_rx_sm(runtime->rx_pio, runtime->rx_sm, runtime->rx_offset);
            return;
        }

        uint32_t identity_word = build_identity_reply_word(meta);
        uint8_t identity_status =
            (uint8_t)((meta >> 16) & 0xFFu);

        if (identity_status == N64_STATUS_PAK_INSERTED) {
            __dmb();
            uint32_t mount_generation = pak_mount_generation[port_index];
            bool mounted = pak_is_mounted(port_index);
            bool newly_changed =
                mounted &&
                pak_seen_generation[port_index] != mount_generation;

            if (!mounted) {
                identity_word =
                    ((uint32_t)N64_ID0 << 24) |
                    ((uint32_t)N64_ID1 << 16) |
                    ((uint32_t)N64_STATUS_NO_PAK << 8);
            } else if (newly_changed) {
                identity_word =
                    ((uint32_t)N64_ID0 << 24) |
                    ((uint32_t)N64_ID1 << 16) |
                    ((uint32_t)N64_STATUS_PAK_CHANGED << 8);

                // Mark this mount generation as seen before starting the TX
                // reply. A later remount increments pak_mount_generation, so a
                // new 0x03 cannot be lost by clearing a shared boolean flag.
                pak_seen_generation[port_index] = mount_generation;
                __dmb();
            }
        }

        start_joybus_reply(
            runtime,
            24u,
            identity_word,
            JOYBUS_REPLY_IDENTITY
        );
        return;
    }

    if (cmd == 0x01u) {
        jb_cmd_01++;

        uint32_t meta = shared_state[port_index].meta_word;
        bool connected = ((meta >> 24) & 1u) != 0u;

        if (!connected) {
            jb_disconnected++;
            rearm_rx_sm(runtime->rx_pio, runtime->rx_sm, runtime->rx_offset);
            return;
        }

        // Pair with publish_port_state(): Core 0 publishes poll_word
        // before meta_word, then Core 1 reads meta_word before poll_word.
        __dmb();
        uint32_t poll_word = shared_state[port_index].poll_word;

        start_joybus_reply(
            runtime,
            32u,
            poll_word,
            JOYBUS_REPLY_POLL
        );
        return;
    }

    jb_unsupported++;
    rearm_rx_sm(runtime->rx_pio, runtime->rx_sm, runtime->rx_offset);
}

static void core1_joybus_service(void) {
    // Core 1 is a deterministic bare-poll service core.
    irq_set_mask_enabled(0xFFFFFFFFu, false);

    while (true) {
        for (uint port_index = 0; port_index < IMPLEMENTED_PORT_COUNT; port_index++) {
            service_joybus_port(port_index);
        }

        tight_loop_contents();
    }
}

static void init_joybus_port(
    const joybus_port_binding_t *binding,
    uint tx_offset,
    uint rx_offset
) {
    uint data_pin = binding->data_pin;

    pio_gpio_init(binding->tx_pio, data_pin);
    gpio_pull_up(data_pin);

    pio_sm_set_pins_with_mask(
        binding->tx_pio,
        binding->tx_sm,
        0u,
        1u << data_pin
    );
    pio_sm_set_pindirs_with_mask(
        binding->tx_pio,
        binding->tx_sm,
        0u,
        1u << data_pin
    );

    pio_sm_config tx_config =
        joybus_reply_console_program_get_default_config(tx_offset);

    sm_config_set_set_pins(&tx_config, data_pin, 1);
    sm_config_set_out_shift(&tx_config, false, true, 32);
    sm_config_set_fifo_join(&tx_config, PIO_FIFO_JOIN_TX);
    sm_config_set_clkdiv(
        &tx_config,
        (float)clock_get_hz(clk_sys) / 8000000.0f
    );

    pio_sm_init(
        binding->tx_pio,
        binding->tx_sm,
        tx_offset,
        &tx_config
    );
    pio_sm_clear_fifos(binding->tx_pio, binding->tx_sm);
    pio_sm_set_enabled(binding->tx_pio, binding->tx_sm, true);

    pio_sm_config rx_config =
        joybus_cmd_rx_stream_program_get_default_config(rx_offset);

    sm_config_set_in_pins(&rx_config, data_pin);
    sm_config_set_in_shift(&rx_config, false, false, 32);
    sm_config_set_clkdiv(
        &rx_config,
        (float)clock_get_hz(clk_sys) / 8000000.0f
    );

    pio_sm_set_consecutive_pindirs(
        binding->rx_pio,
        binding->rx_sm,
        data_pin,
        1,
        false
    );

    pio_sm_init(
        binding->rx_pio,
        binding->rx_sm,
        rx_offset,
        &rx_config
    );
    pio_sm_clear_fifos(binding->rx_pio, binding->rx_sm);
    pio_sm_set_enabled(binding->rx_pio, binding->rx_sm, true);

}

static void configure_bus_priority(void) {
    // PROC0 remains low. PROC1 is elevated for Joybus timing.
    bus_ctrl_hw->priority = BUSCTRL_BUS_PRIORITY_PROC1_BITS;

    while ((bus_ctrl_hw->priority_ack &
            BUSCTRL_BUS_PRIORITY_ACK_BITS) == 0u) {
        tight_loop_contents();
    }
}

int main(void) {
    stdio_init_all();
    stdio_set_translate_crlf(&stdio_usb, false);

    for (uint i = 0; i < IMPLEMENTED_PORT_COUNT; i++) {
        shared_state[i].poll_word = 0u;
        shared_state[i].meta_word =
            build_meta_word(false, ACC_NONE);
        host_last_update_us[i] = 0u;
        host_watchdog_disconnects[i] = 0u;
    }

    init_pak_state();

    uint tx_offset_pio0 =
        pio_add_program(pio0, &joybus_reply_console_program);
    uint rx_offset_pio0 =
        pio_add_program(pio0, &joybus_cmd_rx_stream_program);
    uint tx_offset_pio1 =
        pio_add_program(pio1, &joybus_reply_console_program);
    uint rx_offset_pio1 =
        pio_add_program(pio1, &joybus_cmd_rx_stream_program);

    for (uint port_index = 0; port_index < IMPLEMENTED_PORT_COUNT; port_index++) {
        const joybus_port_binding_t *binding =
            &JOYBUS_PORT_BINDINGS[port_index];

        uint tx_offset =
            binding->tx_pio == pio0 ? tx_offset_pio0 : tx_offset_pio1;
        uint rx_offset =
            binding->rx_pio == pio0 ? rx_offset_pio0 : rx_offset_pio1;

        init_joybus_port(
            binding,
            tx_offset,
            rx_offset
        );

        joybus_runtime[port_index].tx_pio = binding->tx_pio;
        joybus_runtime[port_index].tx_sm = binding->tx_sm;
        joybus_runtime[port_index].rx_pio = binding->rx_pio;
        joybus_runtime[port_index].rx_sm = binding->rx_sm;
        joybus_runtime[port_index].rx_offset = rx_offset;
        joybus_runtime[port_index].service_state = JOYBUS_PORT_LISTENING;
        joybus_runtime[port_index].reply_kind = JOYBUS_REPLY_NONE;
        joybus_runtime[port_index].tx_deadline = get_absolute_time();
    }

    configure_bus_priority();
    multicore_launch_core1(core1_joybus_service);

    while (true) {
        service_usb_receive();
        service_pending_pak_writes();
        service_host_watchdog();
        tight_loop_contents();
    }
}

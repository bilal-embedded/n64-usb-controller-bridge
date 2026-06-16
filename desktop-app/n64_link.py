"""
n64_link.py - desktop-side serial transport for the N64 USB Bridge.
Implements the official Serial Packet Format Specification (Deliverable 1).

Raw frame layout BEFORE COBS encoding (spec section 1.3):
  off 0-1    magic        'U','P'  (0x55, 0x50)
  off 2      version      0x01
  off 3      header_len   12  (excludes CRC)
  off 4      msg_type     see MSG_* below
  off 5      flags        bit0 = ACK requested; bits1-7 reserved (0)
  off 6      console_id   0x01 = N64
  off 7      port_id      0-3, or 255 = global
  off 8-9    seq          uint16 little-endian
  off 10-11  payload_len  uint16 little-endian
  off 12..   payload
  last 2     crc16        CRC16-CCITT over header+payload
On the wire: COBS(frame) + 0x00 delimiter.

ASSUMPTIONS the spec does not pin down (these MUST match the firmware byte-for-byte;
both constants are mirrored in bridge_test.c):
  - CRC16-CCITT: polynomial 0x1021, initial value 0xFFFF.
  - CRC is transmitted little-endian.
  If the official reference implementation defines these differently,
  change them in n64_link.py AND the firmware together.
"""

import struct
import serial

# --- constants (spec sections 1.4 / 1.5) ---
MAGIC = b"UP"
VERSION = 0x01
HEADER_LEN = 12

MSG_HELLO             = 0x01
MSG_HELLO_RESP        = 0x81
MSG_HEARTBEAT         = 0x02
MSG_HEARTBEAT_RESP    = 0x82
MSG_INPUT_STATE       = 0x10
MSG_PAK_MOUNT         = 0x20
MSG_PAK_UPLOAD_CHUNK  = 0x21
MSG_PAK_DIRTY_REQUEST = 0x22
MSG_PAK_DIRTY_CHUNK   = 0x23
MSG_PAK_FLUSH_ACK     = 0x24
MSG_RUMBLE_STATE      = 0x30
MSG_ERROR             = 0x7F

# backward-compatible alias (older scripts imported this name)
MSG_CONTROLLER_STATE = MSG_INPUT_STATE

CONSOLE_N64 = 0x01
PORT_GLOBAL = 255
FLAG_ACK_REQUESTED = 0x01

ACC_NONE = 0
ACC_CONTROLLER_PAK = 1
ACC_RUMBLE_PAK = 2

STICK_LIMIT = 80   # spec 1.6.1: desktop clamps to -80..+80 before transmission


def crc16_ccitt(data, crc=0xFFFF):
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def cobs_encode(data):
    out = bytearray()
    block = bytearray()
    for b in data:
        if b == 0:
            out.append(len(block) + 1)
            out += block
            block = bytearray()
        else:
            block.append(b)
            if len(block) == 254:
                out.append(0xFF)
                out += block
                block = bytearray()
    out.append(len(block) + 1)
    out += block
    return bytes(out)


def build_frame(msg_type, port, payload, seq, flags=0, console_id=CONSOLE_N64):
    """Assemble one spec frame, COBS-encode it, append the 0x00 delimiter."""
    header = struct.pack(
        "<2sBBBBBBHH",
        MAGIC, VERSION, HEADER_LEN, msg_type, flags, console_id,
        port & 0xFF, seq & 0xFFFF, len(payload) & 0xFFFF,
    )
    body = header + bytes(payload)
    crc = crc16_ccitt(body)
    frame = body + struct.pack("<H", crc)     # CRC little-endian (see ASSUMPTIONS)
    return cobs_encode(frame) + b"\x00"


def _clamp_stick(v):
    return max(-STICK_LIMIT, min(STICK_LIMIT, int(v)))


def build_input_state(connected, buttons1, buttons2, stick_x, stick_y,
                      accessory_mode=ACC_NONE):
    """8-byte INPUT_STATE payload (spec 1.6.1).

    buttons1 = N64 button byte 0 (A, B, Z, Start, D-pad)   <- A is 0x80
    buttons2 = N64 button byte 1 (L, R, C-buttons)

    The 'buttons' field is a 16-bit LITTLE-ENDIAN value. Convention: byte 0 is
    the HIGH byte (it is transmitted first / MSB-first on the N64 wire, per
    spec 2.4.2). So buttons16 = (buttons1 << 8) | buttons2, and little-endian
    serialization places buttons2 (low byte) at the lower payload offset.
    The firmware reverses this exactly.
    """
    buttons16 = ((buttons1 & 0xFF) << 8) | (buttons2 & 0xFF)
    return struct.pack(
        "<BHbbBH",
        1 if connected else 0,        # connected
        buttons16,                    # buttons, 16-bit LE
        _clamp_stick(stick_x),        # stick_x  int8
        _clamp_stick(stick_y),        # stick_y  int8
        accessory_mode & 0xFF,        # accessory_mode
        0,                            # reserved (2 bytes, must be 0)
    )


class N64Link:
    """Serial transport to the bridge Pico (USB CDC)."""

    def __init__(self, com_port):
        self.ser = serial.Serial(com_port, 115200, timeout=0)
        self.seq = 0

    def _next_seq(self):
        s = self.seq
        self.seq = (self.seq + 1) & 0xFFFF
        return s

    def send_input_state(self, port, connected, buttons1, buttons2,
                         stick_x, stick_y, accessory_mode=ACC_NONE):
        payload = build_input_state(connected, buttons1, buttons2,
                                    stick_x, stick_y, accessory_mode)
        self.ser.write(build_frame(MSG_INPUT_STATE, port, payload, self._next_seq()))

    def send_hello(self):
        self.ser.write(build_frame(MSG_HELLO, PORT_GLOBAL, b"",
                                   self._next_seq(), flags=FLAG_ACK_REQUESTED))

    # --- backward-compatible shim: existing GUI and senders call send_state ---
    def send_state(self, port, buttons1, buttons2, stick_x, stick_y):
        self.send_input_state(port, True, buttons1, buttons2, stick_x, stick_y)

    def read_debug(self):
        n = self.ser.in_waiting
        return self.ser.read(n).decode(errors="replace") if n else ""

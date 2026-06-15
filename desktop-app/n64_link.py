"""
n64_link.py - Serial protocol module: COBS framing + CRC16-CCITT.
Implements the official ChipVista N64 bridge serial spec (summary in dev plan Part F).

!!! VERIFY against the official 11-page spec document: field order, sizes,
!!! and the CRC16 init value (this file uses poly 0x1021, init 0xFFFF).
!!! If the spec differs, change THIS file - the spec wins.

Decoded frame layout used here:
  MAGIC      2B  'U' 'P'
  VERSION    1B  0x01
  HEADER_LEN 1B  12 (bytes from MAGIC through PAYLOAD_LEN)
  MSG_TYPE   1B  0x10 = ControllerState
  FLAGS      1B  0x00
  CONSOLE_ID 1B  0x01 = N64
  PORT_ID    1B  0x00..0x03
  SEQ        2B  uint16 little-endian rolling counter
  PAYLOAD_LEN 2B uint16 little-endian
  PAYLOAD    nB
  CRC16      2B  big-endian, over MAGIC..PAYLOAD

On the wire: COBS-encoded, terminated with one 0x00 delimiter byte.
"""

import serial

MSG_CONTROLLER_STATE = 0x10
CONSOLE_N64 = 0x01


def crc16_ccitt(data: bytes, crc: int = 0xFFFF) -> int:
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def cobs_encode(data: bytes) -> bytes:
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


def build_frame(msg_type: int, port: int, payload: bytes, seq: int) -> bytes:
    header = bytes([
        ord('U'), ord('P'),      # MAGIC
        0x01,                    # VERSION
        12,                      # HEADER_LEN
        msg_type,
        0x00,                    # FLAGS
        CONSOLE_N64,
        port & 0x03,
        seq & 0xFF,
        (seq >> 8) & 0xFF,
        len(payload) & 0xFF,
        (len(payload) >> 8) & 0xFF,
    ])
    body = header + payload
    crc = crc16_ccitt(body)
    frame = body + bytes([(crc >> 8) & 0xFF, crc & 0xFF])
    return cobs_encode(frame) + b'\x00'   # COBS + delimiter


class N64Link:
    """Serial transport to the bridge Pico."""

    def __init__(self, com_port: str):
        # baudrate is ignored by USB CDC but pyserial requires one
        self.ser = serial.Serial(com_port, 115200, timeout=0)
        self.seq = 0

    def send_state(self, port: int, buttons1: int, buttons2: int,
                   stick_x: int, stick_y: int):
        payload = bytes([
            buttons1 & 0xFF,
            buttons2 & 0xFF,
            stick_x & 0xFF,   # int8 -> raw byte (two's complement)
            stick_y & 0xFF,
        ])
        self.ser.write(build_frame(MSG_CONTROLLER_STATE, port, payload, self.seq))
        self.seq = (self.seq + 1) & 0xFFFF

    def read_debug(self) -> str:
        """Bridge prints human-readable status lines back; show them."""
        n = self.ser.in_waiting
        return self.ser.read(n).decode(errors="replace") if n else ""

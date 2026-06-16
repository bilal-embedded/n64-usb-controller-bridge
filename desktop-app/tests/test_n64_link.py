import pytest

import n64_link
from n64_link import (
    CONSOLE_N64,
    MSG_INPUT_STATE,
    N64Link,
    build_frame,
    build_input_state,
    cobs_encode,
    crc16_ccitt,
)


def cobs_decode(encoded: bytes) -> bytes:
    """Small test-only COBS decoder."""
    out = bytearray()
    index = 0

    while index < len(encoded):
        code = encoded[index]

        if code == 0:
            raise ValueError("COBS code byte cannot be zero")

        index += 1
        block_end = index + code - 1

        if block_end > len(encoded):
            raise ValueError("COBS block overruns input")

        out.extend(encoded[index:block_end])
        index = block_end

        if code != 0xFF and index < len(encoded):
            out.append(0)

    return bytes(out)


def decode_frame(frame: bytes) -> bytes:
    """Remove the delimiter and decode one complete COBS frame."""
    assert frame.endswith(b"\x00")

    encoded = frame[:-1]

    # A valid COBS-encoded body must not contain zero bytes.
    assert b"\x00" not in encoded

    return cobs_decode(encoded)


def test_crc16_ccitt_false_known_vector():
    assert crc16_ccitt(b"123456789") == 0x29B1


def test_crc16_changes_when_payload_changes():
    assert crc16_ccitt(b"payload-a") != crc16_ccitt(b"payload-b")


def test_cobs_empty_data_encodes_to_single_code_byte():
    assert cobs_encode(b"") == b"\x01"
    assert cobs_decode(b"\x01") == b""


def test_cobs_round_trips_data_with_zero_bytes():
    raw = b"\x00UP\x00payload\x00"

    encoded = cobs_encode(raw)

    assert b"\x00" not in encoded
    assert cobs_decode(encoded) == raw


def test_input_state_payload_layout():
    payload = build_input_state(
        connected=True,
        buttons1=0x80,
        buttons2=0x01,
        stick_x=-80,
        stick_y=80,
    )

    # connected
    # buttons2, buttons1 because the 16-bit field is little-endian
    # stick X, stick Y, accessory, reserved[2]
    assert payload == bytes([
        0x01,
        0x01,
        0x80,
        0xB0,
        0x50,
        0x00,
        0x00,
        0x00,
    ])


def test_build_frame_uses_final_12_byte_header_layout():
    payload = build_input_state(
        connected=True,
        buttons1=0x80,
        buttons2=0x00,
        stick_x=-80,
        stick_y=80,
    )

    raw = decode_frame(
        build_frame(MSG_INPUT_STATE, 2, payload, 0x1234)
    )

    body = raw[:-2]
    rx_crc = raw[-2:]

    assert body[0:2] == b"UP"
    assert body[2] == 0x01
    assert body[3] == 12
    assert body[4] == MSG_INPUT_STATE
    assert body[5] == 0x00
    assert body[6] == CONSOLE_N64
    assert body[7] == 2

    # Sequence number: uint16 little-endian.
    assert body[8:10] == bytes([0x34, 0x12])

    # Payload length: uint16 little-endian.
    assert body[10:12] == len(payload).to_bytes(2, "little")

    assert body[12:] == payload

    # CRC is transmitted little-endian.
    assert int.from_bytes(rx_crc, "little") == crc16_ccitt(body)


def test_build_frame_payload_length_is_uint16_little_endian():
    payload = bytes(range(256)) + b"\xAA\xBB\xCC\xDD"

    raw = decode_frame(
        build_frame(MSG_INPUT_STATE, 1, payload, 0)
    )

    body = raw[:-2]

    assert body[10:12] == len(payload).to_bytes(2, "little")
    assert body[12:] == payload


def test_build_frame_appends_exactly_one_packet_delimiter():
    frame = build_frame(
        MSG_INPUT_STATE,
        0,
        b"\x00\x01",
        1,
    )

    assert frame.endswith(b"\x00")
    assert frame.count(b"\x00") == 1


class FakeSerial:
    instances = []

    def __init__(self, *args, **kwargs):
        self.writes = []
        self.in_waiting = 0
        FakeSerial.instances.append(self)

    def write(self, data):
        self.writes.append(data)
        return len(data)

    def read(self, _count):
        return b""


@pytest.fixture(autouse=True)
def clear_fake_serial_instances():
    FakeSerial.instances = []


def test_send_state_serializes_current_input_state_payload(monkeypatch):
    monkeypatch.setattr(n64_link.serial, "Serial", FakeSerial)

    link = N64Link("COM_TEST")
    link.send_state(
        port=0,
        buttons1=0x80,
        buttons2=0x00,
        stick_x=-80,
        stick_y=80,
    )

    raw = decode_frame(FakeSerial.instances[0].writes[0])

    # Payload begins after the 12-byte header.
    assert raw[12:20] == bytes([
        0x01,  # connected
        0x00,  # buttons2: low byte
        0x80,  # buttons1: high byte
        0xB0,  # stick X = -80
        0x50,  # stick Y = +80
        0x00,  # accessory mode
        0x00,  # reserved
        0x00,  # reserved
    ])


def test_link_sequence_wraps_at_uint16(monkeypatch):
    monkeypatch.setattr(n64_link.serial, "Serial", FakeSerial)

    link = N64Link("COM_TEST")
    link.seq = 0xFFFF

    link.send_state(0, 0, 0, 0, 0)
    link.send_state(0, 0, 0, 0, 0)

    first = decode_frame(FakeSerial.instances[0].writes[0])
    second = decode_frame(FakeSerial.instances[0].writes[1])

    assert first[8:10] == b"\xFF\xFF"
    assert second[8:10] == b"\x00\x00"
    assert link.seq == 1
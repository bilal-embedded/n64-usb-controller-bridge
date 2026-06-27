import threading
import time

import pytest

import n64_link
from n64_link import (
    CAP_BASIC_CONTROLLER,
    CONSOLE_N64,
    MSG_ERROR,
    MSG_HEARTBEAT_RESP,
    MSG_HELLO,
    MSG_HELLO_RESP,
    MSG_INPUT_STATE,
    MSG_PAK_DIRTY_CHUNK,
    MSG_PAK_MOUNT,
    MSG_PAK_UPLOAD_CHUNK,
    MEMPAK_CHUNK_SIZE,
    MEMPAK_SIZE_BYTES,
    N64Link,
    Packet,
    build_pak_chunk_payload,
    parse_pak_dirty_chunk,
    validate_pak_image,
    ProtocolError,
    build_frame,
    build_input_state,
    cobs_decode,
    cobs_encode,
    crc16_ccitt,
    decode_wire_frame,
    parse_error,
    parse_heartbeat_response,
    parse_hello_response,
)


def test_crc16_ccitt_false_known_vector():
    assert crc16_ccitt(b"123456789") == 0x29B1


def test_cobs_round_trip_with_zero_bytes():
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


def test_build_and_decode_frame():
    payload = build_input_state(True, 0x80, 0, -80, 80)
    packet = decode_wire_frame(
        build_frame(MSG_INPUT_STATE, 2, payload, 0x1234)
    )

    assert packet.msg_type == MSG_INPUT_STATE
    assert packet.console_id == CONSOLE_N64
    assert packet.port == 2
    assert packet.seq == 0x1234
    assert packet.payload == payload


def test_parse_hello_response():
    packet = Packet(
        msg_type=MSG_HELLO_RESP,
        flags=0,
        console_id=CONSOLE_N64,
        port=0xFF,
        seq=12,
        payload=bytes([
            0,
            2,
            CONSOLE_N64,
            1,
            CAP_BASIC_CONTROLLER,
            0,
            0,
            0,
        ]),
    )

    info = parse_hello_response(packet)
    assert info.firmware_major == 0
    assert info.firmware_minor == 2
    assert info.port_count == 1
    assert info.capabilities == CAP_BASIC_CONTROLLER


def test_parse_heartbeat_response():
    packet = Packet(
        msg_type=MSG_HEARTBEAT_RESP,
        flags=0,
        console_id=CONSOLE_N64,
        port=0xFF,
        seq=1,
        payload=b"\x01\x00\x00\x00",
    )
    assert parse_heartbeat_response(packet) == (1, 0, 0, 0)


def test_parse_error_response():
    packet = Packet(
        msg_type=MSG_ERROR,
        flags=0,
        console_id=CONSOLE_N64,
        port=2,
        seq=9,
        payload=b"\x04\x10\x02\x00",
    )

    error = parse_error(packet)
    assert isinstance(error, ProtocolError)
    assert error.code == 4
    assert error.offending_msg_type == MSG_INPUT_STATE
    assert error.detail == 2


def test_parse_invalid_header_error_name():
    packet = Packet(
        msg_type=MSG_ERROR,
        flags=0,
        console_id=CONSOLE_N64,
        port=0,
        seq=0x1234,
        payload=b"\x09\x10\x0B\x00",
    )

    error = parse_error(packet)
    assert error.code == 9
    assert error.detail == 11
    assert "invalid header length" in str(error)


class SimpleFakeSerial:
    instances = []

    def __init__(self, *args, **kwargs):
        self.writes = []
        self.is_open = True
        self.in_waiting = 0
        SimpleFakeSerial.instances.append(self)

    def write(self, data):
        self.writes.append(bytes(data))
        return len(data)

    def read(self, _count):
        return b""

    def reset_input_buffer(self):
        return

    def flush(self):
        return

    def close(self):
        self.is_open = False


@pytest.fixture(autouse=True)
def clear_fake_serial_instances():
    SimpleFakeSerial.instances = []


def test_send_state_serializes_current_input_state_payload(monkeypatch):
    monkeypatch.setattr(
        n64_link.serial,
        "Serial",
        SimpleFakeSerial,
    )

    link = N64Link(
        "COM_TEST",
        perform_handshake=False,
        start_heartbeat=False,
    )
    try:
        link.send_state(0, 0x80, 0x00, -80, 80)

        packet = decode_wire_frame(
            SimpleFakeSerial.instances[0].writes[0]
        )
        assert packet.payload == bytes([
            0x01,
            0x00,
            0x80,
            0xB0,
            0x50,
            0x00,
            0x00,
            0x00,
        ])
    finally:
        link.close()


def test_sequence_wraps_at_uint16(monkeypatch):
    monkeypatch.setattr(
        n64_link.serial,
        "Serial",
        SimpleFakeSerial,
    )

    link = N64Link(
        "COM_TEST",
        perform_handshake=False,
        start_heartbeat=False,
    )
    try:
        link._seq = 0xFFFF
        link.send_state(0, 0, 0, 0, 0)
        link.send_state(0, 0, 0, 0, 0)

        first = decode_wire_frame(
            SimpleFakeSerial.instances[0].writes[0]
        )
        second = decode_wire_frame(
            SimpleFakeSerial.instances[0].writes[1]
        )

        assert first.seq == 0xFFFF
        assert second.seq == 0x0000
        assert link._seq == 1
    finally:
        link.close()


class HandshakeFakeSerial:
    def __init__(self, *args, **kwargs):
        self.is_open = True
        self._rx = bytearray()
        self._lock = threading.Lock()

    @property
    def in_waiting(self):
        with self._lock:
            return len(self._rx)

    def reset_input_buffer(self):
        with self._lock:
            self._rx.clear()

    def write(self, data):
        request = decode_wire_frame(bytes(data))

        if request.msg_type == MSG_HELLO:
            payload = bytes([
                0,
                2,
                CONSOLE_N64,
                1,
                0x03,
                0,
                0,
                0,
            ])
            response = build_frame(
                MSG_HELLO_RESP,
                0xFF,
                payload,
                request.seq,
            )
            with self._lock:
                self._rx.extend(response)

        return len(data)

    def read(self, count):
        deadline = time.monotonic() + 0.05
        while time.monotonic() < deadline:
            with self._lock:
                if self._rx:
                    count = max(1, min(count, len(self._rx)))
                    data = bytes(self._rx[:count])
                    del self._rx[:count]
                    return data
            time.sleep(0.001)
        return b""

    def cancel_read(self):
        return

    def close(self):
        self.is_open = False


def test_real_hello_handshake(monkeypatch):
    monkeypatch.setattr(
        n64_link.serial,
        "Serial",
        HandshakeFakeSerial,
    )

    link = N64Link(
        "COM_TEST",
        handshake_timeout=0.3,
        start_heartbeat=False,
    )
    try:
        assert link.port_count == 1
        assert link.capabilities == 0x03
        assert link.healthy is True
    finally:
        link.close()


def test_link_rejects_unavailable_port_after_handshake(monkeypatch):
    monkeypatch.setattr(
        n64_link.serial,
        "Serial",
        HandshakeFakeSerial,
    )

    link = N64Link(
        "COM_TEST",
        handshake_timeout=0.3,
        start_heartbeat=False,
    )
    try:
        with pytest.raises(ValueError):
            link.send_state(1, 0, 0, 0, 0)
    finally:
        link.close()


def test_pak_image_validation_accepts_32kb():
    image = bytes([0xA5]) * MEMPAK_SIZE_BYTES
    assert validate_pak_image(image) == image


def test_pak_image_validation_rejects_wrong_size():
    with pytest.raises(ValueError):
        validate_pak_image(b"\x00" * (MEMPAK_SIZE_BYTES - 1))


def test_pak_chunk_payload_layout():
    payload = build_pak_chunk_payload(0x0040, bytes(range(MEMPAK_CHUNK_SIZE)))
    assert payload[:3] == b"\x40\x00\x20"
    assert payload[3:] == bytes(range(MEMPAK_CHUNK_SIZE))


def test_parse_pak_dirty_chunk():
    data = bytes(range(MEMPAK_CHUNK_SIZE))
    packet = Packet(
        msg_type=MSG_PAK_DIRTY_CHUNK,
        flags=0,
        console_id=CONSOLE_N64,
        port=2,
        seq=99,
        payload=b"\x20\x00\x20" + data,
    )

    chunk = parse_pak_dirty_chunk(packet)
    assert chunk.port == 2
    assert chunk.offset == 0x0020
    assert chunk.data == data


def test_upload_pak_image_sends_mount_then_1024_chunks(monkeypatch):
    monkeypatch.setattr(
        n64_link.serial,
        "Serial",
        SimpleFakeSerial,
    )

    link = N64Link(
        "COM_TEST",
        perform_handshake=False,
        start_heartbeat=False,
    )
    try:
        image = bytes((index & 0xFF) for index in range(MEMPAK_SIZE_BYTES))
        link.upload_pak_image(0, image)

        writes = SimpleFakeSerial.instances[0].writes
        assert len(writes) == 1 + (MEMPAK_SIZE_BYTES // MEMPAK_CHUNK_SIZE)

        mount_packet = decode_wire_frame(writes[0])
        assert mount_packet.msg_type == MSG_PAK_MOUNT
        assert mount_packet.port == 0
        assert mount_packet.payload == b""

        first_chunk = decode_wire_frame(writes[1])
        assert first_chunk.msg_type == MSG_PAK_UPLOAD_CHUNK
        assert first_chunk.port == 0
        assert first_chunk.payload[:3] == b"\x00\x00\x20"
        assert first_chunk.payload[3:] == image[:MEMPAK_CHUNK_SIZE]

        last_chunk = decode_wire_frame(writes[-1])
        assert last_chunk.msg_type == MSG_PAK_UPLOAD_CHUNK
        assert last_chunk.port == 0
        assert last_chunk.payload[:3] == b"\xE0\x7F\x20"
        assert last_chunk.payload[3:] == image[-MEMPAK_CHUNK_SIZE:]
    finally:
        link.close()

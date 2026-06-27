"""
Bidirectional desktop transport for the N64 USB Bridge RC1.

The USB stream is binary only:
    COBS(raw_packet) + 0x00

N64Link performs a HELLO handshake before reporting the Pico as connected,
runs a background frame receiver, and periodically exchanges binary heartbeat
messages. INPUT_STATE remains one packet per controller port.
"""

from __future__ import annotations

from dataclasses import dataclass
from queue import Empty, Queue
from threading import Event, Lock, Thread, current_thread
import struct
import time
from typing import Dict, List, Optional

import serial


MAGIC = b"UP"
VERSION = 0x01
HEADER_LEN = 12

MSG_HELLO = 0x01
MSG_HELLO_RESP = 0x81
MSG_HEARTBEAT = 0x02
MSG_HEARTBEAT_RESP = 0x82
MSG_INPUT_STATE = 0x10
MSG_PAK_MOUNT = 0x20
MSG_PAK_UPLOAD_CHUNK = 0x21
MSG_PAK_DIRTY_REQUEST = 0x22
MSG_PAK_DIRTY_CHUNK = 0x23
MSG_PAK_FLUSH_ACK = 0x24
MSG_RUMBLE_STATE = 0x30
MSG_ERROR = 0x7F

MSG_CONTROLLER_STATE = MSG_INPUT_STATE

CONSOLE_N64 = 0x01
PORT_GLOBAL = 0xFF
FLAG_ACK_REQUESTED = 0x01

ACC_NONE = 0
ACC_CONTROLLER_PAK = 1
ACC_RUMBLE_PAK = 2

STICK_LIMIT = 80

CAP_BASIC_CONTROLLER = 1 << 0
CAP_HOST_WATCHDOG = 1 << 1
CAP_CONTROLLER_PAK = 1 << 2

PORT_STATUS_CONNECTED = 1 << 0
PORT_STATUS_PAK_MOUNTED = 1 << 1
PORT_STATUS_PAK_DIRTY = 1 << 2
PORT_STATUS_RUMBLE_ACTIVE = 1 << 3

MEMPAK_SIZE_BYTES = 32768
MEMPAK_CHUNK_SIZE = 32

ERROR_NAMES = {
    1: "unsupported protocol version",
    2: "invalid flags",
    3: "invalid console id",
    4: "invalid or unavailable port",
    5: "invalid payload length",
    6: "invalid payload",
    7: "unsupported message type",
    8: "unsupported feature",
    9: "invalid header length",
}


class FrameError(ValueError):
    """Raised when a received binary frame is malformed."""


class LinkError(RuntimeError):
    """Raised when the serial link or handshake fails."""


class ProtocolError(LinkError):
    """Structured ERROR response returned by the Pico."""

    def __init__(
        self,
        code: int,
        offending_msg_type: int,
        detail: int,
        seq: int,
    ):
        self.code = code
        self.offending_msg_type = offending_msg_type
        self.detail = detail
        self.seq = seq
        name = ERROR_NAMES.get(code, f"unknown error {code}")
        super().__init__(
            f"{name}; msg=0x{offending_msg_type:02X}, "
            f"detail=0x{detail:02X}, seq={seq}"
        )


@dataclass(frozen=True)
class Packet:
    msg_type: int
    flags: int
    console_id: int
    port: int
    seq: int
    payload: bytes


@dataclass(frozen=True)
class HelloInfo:
    firmware_major: int
    firmware_minor: int
    console_id: int
    port_count: int
    capabilities: int


@dataclass(frozen=True)
class PakDirtyChunk:
    port: int
    offset: int
    data: bytes


def crc16_ccitt(data: bytes, crc: int = 0xFFFF) -> int:
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def cobs_encode(data: bytes) -> bytes:
    out = bytearray()
    block = bytearray()

    for byte in data:
        if byte == 0:
            out.append(len(block) + 1)
            out.extend(block)
            block.clear()
            continue

        block.append(byte)
        if len(block) == 254:
            out.append(0xFF)
            out.extend(block)
            block.clear()

    out.append(len(block) + 1)
    out.extend(block)
    return bytes(out)


def cobs_decode(encoded: bytes) -> bytes:
    out = bytearray()
    index = 0

    while index < len(encoded):
        code = encoded[index]
        if code == 0:
            raise FrameError("COBS code byte cannot be zero")

        index += 1
        block_end = index + code - 1
        if block_end > len(encoded):
            raise FrameError("COBS block overruns input")

        out.extend(encoded[index:block_end])
        index = block_end

        if code != 0xFF and index < len(encoded):
            out.append(0)

    return bytes(out)


def build_frame(
    msg_type: int,
    port: int,
    payload: bytes,
    seq: int,
    flags: int = 0,
    console_id: int = CONSOLE_N64,
) -> bytes:
    payload = bytes(payload)
    header = struct.pack(
        "<2sBBBBBBHH",
        MAGIC,
        VERSION,
        HEADER_LEN,
        msg_type & 0xFF,
        flags & 0xFF,
        console_id & 0xFF,
        port & 0xFF,
        seq & 0xFFFF,
        len(payload) & 0xFFFF,
    )
    body = header + payload
    raw = body + struct.pack("<H", crc16_ccitt(body))
    return cobs_encode(raw) + b"\x00"


def parse_raw_frame(raw: bytes) -> Packet:
    if len(raw) < HEADER_LEN + 2:
        raise FrameError("frame too short")

    (
        magic,
        version,
        header_len,
        msg_type,
        flags,
        console_id,
        port,
        seq,
        payload_len,
    ) = struct.unpack("<2sBBBBBBHH", raw[:HEADER_LEN])

    if magic != MAGIC:
        raise FrameError("bad magic")
    if version != VERSION:
        raise FrameError(f"unsupported version {version}")
    if header_len != HEADER_LEN:
        raise FrameError(f"unsupported header length {header_len}")
    if len(raw) != header_len + payload_len + 2:
        raise FrameError("payload length does not match frame length")

    body = raw[:-2]
    received_crc = int.from_bytes(raw[-2:], "little")
    if crc16_ccitt(body) != received_crc:
        raise FrameError("CRC mismatch")

    return Packet(
        msg_type=msg_type,
        flags=flags,
        console_id=console_id,
        port=port,
        seq=seq,
        payload=raw[header_len:-2],
    )


def decode_wire_frame(wire_frame: bytes) -> Packet:
    if not wire_frame.endswith(b"\x00"):
        raise FrameError("missing packet delimiter")
    return parse_raw_frame(cobs_decode(wire_frame[:-1]))


def _clamp_stick(value: int) -> int:
    return max(-STICK_LIMIT, min(STICK_LIMIT, int(value)))


def build_input_state(
    connected: bool,
    buttons1: int,
    buttons2: int,
    stick_x: int,
    stick_y: int,
    accessory_mode: int = ACC_NONE,
) -> bytes:
    buttons16 = ((buttons1 & 0xFF) << 8) | (buttons2 & 0xFF)
    return struct.pack(
        "<BHbbBH",
        1 if connected else 0,
        buttons16,
        _clamp_stick(stick_x),
        _clamp_stick(stick_y),
        accessory_mode & 0xFF,
        0,
    )


def parse_hello_response(packet: Packet) -> HelloInfo:
    if packet.msg_type != MSG_HELLO_RESP:
        raise FrameError("not a HELLO_RESP")
    if packet.port != PORT_GLOBAL:
        raise FrameError("HELLO_RESP must be global")
    if len(packet.payload) != 8:
        raise FrameError("HELLO_RESP payload must be 8 bytes")

    major, minor, console_id, port_count, capabilities = struct.unpack(
        "<BBBBI", packet.payload
    )
    if console_id != CONSOLE_N64:
        raise FrameError(f"unexpected console id {console_id}")
    if not 1 <= port_count <= 4:
        raise FrameError(f"invalid port_count {port_count}")

    return HelloInfo(
        firmware_major=major,
        firmware_minor=minor,
        console_id=console_id,
        port_count=port_count,
        capabilities=capabilities,
    )


def parse_heartbeat_response(packet: Packet) -> tuple[int, int, int, int]:
    if packet.msg_type != MSG_HEARTBEAT_RESP:
        raise FrameError("not a HEARTBEAT_RESP")
    if packet.port != PORT_GLOBAL:
        raise FrameError("HEARTBEAT_RESP must be global")
    if len(packet.payload) != 4:
        raise FrameError("HEARTBEAT_RESP payload must be 4 bytes")
    return tuple(packet.payload)  # type: ignore[return-value]


def parse_error(packet: Packet) -> ProtocolError:
    if packet.msg_type != MSG_ERROR:
        raise FrameError("not an ERROR packet")
    if len(packet.payload) != 4:
        raise FrameError("ERROR payload must be 4 bytes")
    code, offending, detail, _reserved = packet.payload
    return ProtocolError(code, offending, detail, packet.seq)


def validate_pak_image(image: bytes) -> bytes:
    image = bytes(image)
    if len(image) != MEMPAK_SIZE_BYTES:
        raise ValueError(
            f"Controller Pak image must be exactly {MEMPAK_SIZE_BYTES} bytes "
            f"(got {len(image)})"
        )
    return image


def build_pak_chunk_payload(offset: int, chunk: bytes) -> bytes:
    chunk = bytes(chunk)

    if len(chunk) != MEMPAK_CHUNK_SIZE:
        raise ValueError(
            f"Controller Pak chunk must be {MEMPAK_CHUNK_SIZE} bytes "
            f"(got {len(chunk)})"
        )

    if offset < 0 or offset >= MEMPAK_SIZE_BYTES:
        raise ValueError(f"invalid Controller Pak offset {offset}")

    if offset % MEMPAK_CHUNK_SIZE != 0:
        raise ValueError(f"Controller Pak offset must be 32-byte aligned: {offset}")

    if offset + len(chunk) > MEMPAK_SIZE_BYTES:
        raise ValueError("Controller Pak chunk exceeds 32 KB image")

    return struct.pack("<HB", offset, len(chunk)) + chunk


def parse_pak_dirty_chunk(packet: Packet) -> PakDirtyChunk:
    if packet.msg_type != MSG_PAK_DIRTY_CHUNK:
        raise FrameError("not a PAK_DIRTY_CHUNK packet")

    if len(packet.payload) < 3:
        raise FrameError("PAK_DIRTY_CHUNK payload too short")

    offset, length = struct.unpack("<HB", packet.payload[:3])

    if len(packet.payload) != 3 + length:
        raise FrameError("PAK_DIRTY_CHUNK length does not match payload")

    if length != MEMPAK_CHUNK_SIZE:
        raise FrameError("PAK_DIRTY_CHUNK length must be 32 bytes")

    if offset % MEMPAK_CHUNK_SIZE != 0:
        raise FrameError("PAK_DIRTY_CHUNK offset must be 32-byte aligned")

    if offset + length > MEMPAK_SIZE_BYTES:
        raise FrameError("PAK_DIRTY_CHUNK exceeds 32 KB image")

    return PakDirtyChunk(
        port=packet.port,
        offset=offset,
        data=packet.payload[3:],
    )


@dataclass
class _PendingRequest:
    expected_type: int
    queue: Queue


class N64Link:
    """Thread-safe binary transport to the Bridge Pico."""

    def __init__(
        self,
        com_port: str,
        *,
        handshake_timeout: float = 1.5,
        heartbeat_interval: float = 1.0,
        perform_handshake: bool = True,
        start_heartbeat: bool = True,
    ):
        self.ser = serial.Serial(
            com_port,
            115200,
            timeout=0.05,
            write_timeout=0.5,
        )
        self.com_port = com_port

        self._seq = 0
        self._seq_lock = Lock()
        self._write_lock = Lock()
        self._pending_lock = Lock()
        self._pending: Dict[int, _PendingRequest] = {}
        self._events_lock = Lock()
        self._events: List[Packet] = []
        self._rx_buffer = bytearray()
        self._stop = Event()

        self.reader_error: Optional[str] = None
        self.hello_info: Optional[HelloInfo] = None
        self.port_status = (0, 0, 0, 0)
        self.last_heartbeat_monotonic = 0.0
        self.heartbeat_failures = 0
        self.healthy = False
        self.heartbeat_interval = heartbeat_interval

        try:
            self.ser.reset_input_buffer()
        except (AttributeError, serial.SerialException):
            pass

        self._reader_thread: Optional[Thread] = None
        if perform_handshake or start_heartbeat:
            self._reader_thread = Thread(
                target=self._reader_loop,
                name="n64-link-reader",
                daemon=True,
            )
            self._reader_thread.start()

        self._heartbeat_thread: Optional[Thread] = None

        try:
            if perform_handshake:
                self.hello_info = self._perform_handshake(handshake_timeout)
                self.healthy = True

            if start_heartbeat and perform_handshake:
                self._heartbeat_thread = Thread(
                    target=self._heartbeat_loop,
                    name="n64-link-heartbeat",
                    daemon=True,
                )
                self._heartbeat_thread.start()
        except Exception:
            self.close()
            raise

    @property
    def port_count(self) -> int:
        return self.hello_info.port_count if self.hello_info else 0

    @property
    def capabilities(self) -> int:
        return self.hello_info.capabilities if self.hello_info else 0

    def _next_seq(self) -> int:
        with self._seq_lock:
            seq = self._seq
            self._seq = (self._seq + 1) & 0xFFFF
            return seq

    def _send_wire(self, frame: bytes) -> None:
        if self._stop.is_set() or not getattr(self.ser, "is_open", True):
            raise LinkError("serial link is closed")
        with self._write_lock:
            self.ser.write(frame)

    def send_packet(
        self,
        msg_type: int,
        port: int,
        payload: bytes = b"",
        *,
        flags: int = 0,
    ) -> int:
        seq = self._next_seq()
        self._send_wire(build_frame(msg_type, port, payload, seq, flags))
        return seq

    def request(
        self,
        msg_type: int,
        response_type: int,
        *,
        port: int = PORT_GLOBAL,
        payload: bytes = b"",
        timeout: float = 1.0,
    ) -> Packet:
        seq = self._next_seq()
        pending = _PendingRequest(response_type, Queue(maxsize=1))

        with self._pending_lock:
            self._pending[seq] = pending

        try:
            self._send_wire(
                build_frame(
                    msg_type,
                    port,
                    payload,
                    seq,
                    flags=FLAG_ACK_REQUESTED,
                )
            )
            try:
                packet = pending.queue.get(timeout=timeout)
            except Empty as exc:
                raise LinkError(
                    f"timeout waiting for response to 0x{msg_type:02X}"
                ) from exc

            if isinstance(packet, Exception):
                raise packet
            if packet.msg_type == MSG_ERROR:
                raise parse_error(packet)
            if packet.msg_type != response_type:
                raise LinkError(
                    f"expected 0x{response_type:02X}, "
                    f"received 0x{packet.msg_type:02X}"
                )
            return packet
        finally:
            with self._pending_lock:
                self._pending.pop(seq, None)

    def _perform_handshake(self, timeout: float) -> HelloInfo:
        last_error: Optional[Exception] = None

        # Pico USB CDC may need a short moment after the COM port opens.
        time.sleep(0.15)

        for _attempt in range(3):
            try:
                packet = self.request(
                    MSG_HELLO,
                    MSG_HELLO_RESP,
                    timeout=timeout,
                )
                return parse_hello_response(packet)
            except (LinkError, FrameError, ProtocolError) as exc:
                last_error = exc
                time.sleep(0.15)

        raise LinkError(f"HELLO handshake failed: {last_error}")

    def _reader_loop(self) -> None:
        try:
            while not self._stop.is_set():
                try:
                    waiting = int(getattr(self.ser, "in_waiting", 0))
                    chunk = self.ser.read(waiting if waiting > 0 else 1)
                except (OSError, serial.SerialException) as exc:
                    self.reader_error = str(exc)
                    self.healthy = False
                    self._fail_pending(LinkError(f"serial read failed: {exc}"))
                    return

                if not chunk:
                    continue

                self._rx_buffer.extend(chunk)

                while True:
                    try:
                        delimiter = self._rx_buffer.index(0)
                    except ValueError:
                        break

                    encoded = bytes(self._rx_buffer[:delimiter])
                    del self._rx_buffer[: delimiter + 1]

                    if not encoded:
                        continue

                    try:
                        packet = parse_raw_frame(cobs_decode(encoded))
                    except FrameError:
                        continue

                    self._dispatch_packet(packet)
        finally:
            self.healthy = False

    def _dispatch_packet(self, packet: Packet) -> None:
        with self._pending_lock:
            pending = self._pending.get(packet.seq)

        if pending is not None and (
            packet.msg_type == pending.expected_type
            or packet.msg_type == MSG_ERROR
        ):
            try:
                pending.queue.put_nowait(packet)
            except Exception:
                pass
            return

        with self._events_lock:
            self._events.append(packet)

    def _fail_pending(self, error: Exception) -> None:
        with self._pending_lock:
            pending = list(self._pending.values())
        for item in pending:
            try:
                item.queue.put_nowait(error)
            except Exception:
                pass

    def _heartbeat_loop(self) -> None:
        while not self._stop.wait(self.heartbeat_interval):
            try:
                packet = self.request(
                    MSG_HEARTBEAT,
                    MSG_HEARTBEAT_RESP,
                    timeout=max(0.5, self.heartbeat_interval * 0.75),
                )
                self.port_status = parse_heartbeat_response(packet)
                self.last_heartbeat_monotonic = time.monotonic()
                self.heartbeat_failures = 0
                self.healthy = True
            except Exception as exc:
                self.heartbeat_failures += 1
                if self.heartbeat_failures >= 3:
                    self.healthy = False
                    self.reader_error = str(exc)

    def _check_port_supported(self, port: int) -> None:
        if self.hello_info and not 0 <= port < self.hello_info.port_count:
            raise ValueError(
                f"port {port + 1} is not supported by firmware "
                f"(port_count={self.hello_info.port_count})"
            )

    def send_input_state(
        self,
        port: int,
        connected: bool,
        buttons1: int,
        buttons2: int,
        stick_x: int,
        stick_y: int,
        accessory_mode: int = ACC_NONE,
    ) -> None:
        self._check_port_supported(port)

        payload = build_input_state(
            connected,
            buttons1,
            buttons2,
            stick_x,
            stick_y,
            accessory_mode,
        )
        self.send_packet(MSG_INPUT_STATE, port, payload)

    def mount_controller_pak(self, port: int) -> None:
        self._check_port_supported(port)
        self.send_packet(MSG_PAK_MOUNT, port, b"")

    def upload_pak_chunk(self, port: int, offset: int, chunk: bytes) -> None:
        self._check_port_supported(port)
        payload = build_pak_chunk_payload(offset, chunk)
        self.send_packet(MSG_PAK_UPLOAD_CHUNK, port, payload)

    def upload_pak_image(self, port: int, image: bytes) -> None:
        image = validate_pak_image(image)
        self.mount_controller_pak(port)

        for offset in range(0, MEMPAK_SIZE_BYTES, MEMPAK_CHUNK_SIZE):
            self.upload_pak_chunk(
                port,
                offset,
                image[offset:offset + MEMPAK_CHUNK_SIZE],
            )

            # Gentle pacing for Pico USB CDC parser during full 32KB uploads.
            if offset % 1024 == 0:
                time.sleep(0.002)

    def upload_pak_file(self, port: int, path: str) -> None:
        with open(path, "rb") as file:
            image = file.read()
        self.upload_pak_image(port, image)

    def request_pak_dirty_chunks(self, port: int) -> None:
        self._check_port_supported(port)
        self.send_packet(MSG_PAK_DIRTY_REQUEST, port, b"")

    def send_pak_flush_ack(self, port: int) -> None:
        self._check_port_supported(port)
        self.send_packet(MSG_PAK_FLUSH_ACK, port, b"")

    def collect_pak_dirty_chunks(
        self,
        port: int,
        *,
        timeout: float = 2.0,
        quiet_time: float = 0.20,
    ) -> Dict[int, bytes]:
        self._check_port_supported(port)
        self.request_pak_dirty_chunks(port)

        chunks: Dict[int, bytes] = {}
        deadline = time.monotonic() + timeout
        quiet_deadline: Optional[float] = None

        while time.monotonic() < deadline:
            for packet in self.drain_events():
                if packet.msg_type == MSG_PAK_DIRTY_CHUNK:
                    chunk = parse_pak_dirty_chunk(packet)

                    if chunk.port == port:
                        chunks[chunk.offset] = chunk.data
                        quiet_deadline = time.monotonic() + quiet_time

                elif packet.msg_type == MSG_ERROR:
                    raise parse_error(packet)

            if quiet_deadline is not None and time.monotonic() >= quiet_deadline:
                break

            time.sleep(0.02)

        return chunks

    def send_state(
        self,
        port: int,
        buttons1: int,
        buttons2: int,
        stick_x: int,
        stick_y: int,
    ) -> None:
        self.send_input_state(
            port,
            True,
            buttons1,
            buttons2,
            stick_x,
            stick_y,
        )

    def drain_events(self) -> List[Packet]:
        with self._events_lock:
            events = self._events[:]
            self._events.clear()
        return events

    def status_snapshot(self) -> dict:
        hello = self.hello_info
        return {
            "healthy": self.healthy,
            "reader_error": self.reader_error,
            "heartbeat_failures": self.heartbeat_failures,
            "port_status": self.port_status,
            "firmware_version": (
                f"{hello.firmware_major}.{hello.firmware_minor}"
                if hello
                else "unknown"
            ),
            "port_count": hello.port_count if hello else 0,
            "capabilities": hello.capabilities if hello else 0,
        }

    def read_debug(self) -> str:
        """Compatibility shim. RC1 USB output is binary-only."""
        return ""

    def close(self) -> None:
        if self._stop.is_set():
            return

        self._stop.set()
        self.healthy = False
        self._fail_pending(LinkError("serial link closed"))

        try:
            cancel_read = getattr(self.ser, "cancel_read", None)
            if callable(cancel_read):
                cancel_read()
        except Exception:
            pass

        try:
            self.ser.close()
        except Exception:
            pass

        if (
            self._reader_thread is not None
            and self._reader_thread.is_alive()
            and self._reader_thread is not current_thread()
        ):
            self._reader_thread.join(timeout=0.3)

        if (
            self._heartbeat_thread is not None
            and self._heartbeat_thread.is_alive()
        ):
            self._heartbeat_thread.join(timeout=0.3)

    def __enter__(self) -> "N64Link":
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        self.close()

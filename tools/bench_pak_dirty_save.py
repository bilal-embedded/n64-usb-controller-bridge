from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

import serial

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop-app"))

from n64_link import (  # noqa: E402
    MEMPAK_CHUNK_SIZE,
    MEMPAK_SIZE_BYTES,
    MSG_ERROR,
    MSG_PAK_DIRTY_CHUNK,
    N64Link,
    parse_error,
    parse_pak_dirty_chunk,
)


def read_for(ser: serial.Serial, seconds: float) -> str:
    end = time.monotonic() + seconds
    chunks: list[str] = []

    while time.monotonic() < end:
        data = ser.read(4096)
        if data:
            chunks.append(data.decode("utf-8", errors="replace"))
        else:
            time.sleep(0.01)

    return "".join(chunks)


def wait_fake_connected(fake: serial.Serial) -> str:
    end = time.monotonic() + 8.0
    log = ""

    while time.monotonic() < end:
        log += read_for(fake, 0.2)
        if "STATE CONNECTED" in log or "state=CONNECTED" in log:
            return log

    return log


def ensure_auto_off(fake: serial.Serial) -> str:
    log = ""

    fake.write(b"a")
    fake.flush()
    log += read_for(fake, 0.8)

    if "AUTO OFF" in log or "auto=0" in log:
        return log

    if "AUTO ON" in log:
        fake.write(b"a")
        fake.flush()
        log += read_for(fake, 0.8)

    return log


def trigger_fake_write(fake_com: str) -> str:
    print(f"Connecting fake-console on {fake_com}...")
    fake = serial.Serial(fake_com, 115200, timeout=0.05, write_timeout=0.5)

    try:
        log = wait_fake_connected(fake)
        log += ensure_auto_off(fake)

        print("Sending fake-console Pak WRITE command: w")
        fake.write(b"w")
        fake.flush()

        end = time.monotonic() + 4.0
        while time.monotonic() < end:
            log += read_for(fake, 0.2)
            if "PAK WRITE ACK:" in log:
                break

        if "PAK WRITE ACK: 33" not in log:
            raise RuntimeError("Expected PAK WRITE ACK: 33 not found.\n\n" + log)

        print("Fake-console Pak WRITE ACK OK.")
        return log
    finally:
        fake.close()


def request_dirty_chunks(
    bridge_com: str,
    port: int,
    timeout: float,
) -> dict[int, bytes]:
    print(f"Connecting Bridge on {bridge_com}...")
    link = N64Link(
        bridge_com,
        perform_handshake=True,
        start_heartbeat=False,
    )

    try:
        if link.hello_info:
            print(
                "Bridge HELLO OK: "
                f"fw={link.hello_info.firmware_major}."
                f"{link.hello_info.firmware_minor}, "
                f"ports={link.hello_info.port_count}, "
                f"cap=0x{link.hello_info.capabilities:08X}"
            )

        print(f"Requesting dirty Pak chunks for port {port + 1}...")
        link.request_pak_dirty_chunks(port)

        chunks: dict[int, bytes] = {}
        end = time.monotonic() + timeout

        while time.monotonic() < end:
            for packet in link.drain_events():
                if packet.msg_type == MSG_PAK_DIRTY_CHUNK:
                    chunk = parse_pak_dirty_chunk(packet)
                    chunks[chunk.offset] = chunk.data
                    print(
                        f"DIRTY_CHUNK port={chunk.port + 1} "
                        f"offset=0x{chunk.offset:04X} "
                        f"data={chunk.data.hex(' ').upper()}"
                    )

                elif packet.msg_type == MSG_ERROR:
                    raise parse_error(packet)

            # For this test, one write to block 0 should give offset 0.
            if 0 in chunks:
                break

            time.sleep(0.02)

        return chunks
    finally:
        link.close()


def flush_dirty(bridge_com: str, port: int) -> None:
    link = N64Link(
        bridge_com,
        perform_handshake=True,
        start_heartbeat=False,
    )

    try:
        print(f"Sending PAK_FLUSH_ACK for port {port + 1}...")
        link.send_pak_flush_ack(port)
        time.sleep(0.2)
    finally:
        link.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bridge", required=True, help="Bridge Pico COM port, e.g. COM29")
    parser.add_argument("--fake", default="COM30", help="Fake-console Pico COM port")
    parser.add_argument("--port", type=int, default=0, help="0-based port id, default 0")
    parser.add_argument(
        "--out",
        default="desktop-app/profiles/dirty_saved_test.mpk",
        help="Output .mpk file updated with dirty chunk",
    )
    args = parser.parse_args()

    if not 0 <= args.port <= 3:
        raise SystemExit("--port must be 0, 1, 2, or 3")

    # Baseline file starts as A0 pattern.
    image = bytearray(MEMPAK_SIZE_BYTES)
    for index in range(MEMPAK_SIZE_BYTES):
        image[index] = (0xA0 + index) & 0xFF

    out_path = ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(image)

    print(f"Created baseline save file: {out_path}")
    print("Baseline block 0:")
    print(" ".join(f"{byte:02X}" for byte in image[:MEMPAK_CHUNK_SIZE]))

    # We assume Pak image was already loaded to Bridge by GUI load test.
    # Now fake-console writes 00..1F to block 0.
    trigger_fake_write(args.fake)

    chunks = request_dirty_chunks(args.bridge, args.port, timeout=5.0)

    if 0 not in chunks:
        print("FAIL: no dirty chunk at offset 0 returned.")
        print(f"Received offsets: {[hex(offset) for offset in sorted(chunks)]}")
        return 1

    expected = bytes(range(MEMPAK_CHUNK_SIZE))
    actual = chunks[0]

    print("Expected dirty block 0:")
    print(" ".join(f"{byte:02X}" for byte in expected))
    print("Actual dirty block 0:")
    print(" ".join(f"{byte:02X}" for byte in actual))

    if actual != expected:
        print("FAIL: dirty chunk data does not match fake-console write pattern.")
        return 1

    image[0:MEMPAK_CHUNK_SIZE] = actual
    out_path.write_bytes(image)

    reread = out_path.read_bytes()
    if reread[:MEMPAK_CHUNK_SIZE] != expected:
        print("FAIL: saved file does not contain dirty block.")
        return 1

    flush_dirty(args.bridge, args.port)

    print("\nPASS: Pak dirty request -> dirty chunk -> saved .mpk -> flush ack verified.")
    print(f"Saved updated file: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
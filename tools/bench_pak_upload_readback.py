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
    N64Link,
)


def mempak_crc8(data: bytes) -> int:
    crc = 0

    for byte in data:
        crc ^= byte

        for _bit in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x85) & 0xFF
            else:
                crc = (crc << 1) & 0xFF

    return crc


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


def wait_for_text(
    ser: serial.Serial,
    patterns: tuple[str, ...],
    timeout: float,
) -> tuple[bool, str]:
    end = time.monotonic() + timeout
    text = ""

    while time.monotonic() < end:
        text += read_for(ser, 0.15)

        if any(pattern in text for pattern in patterns):
            return True, text

    return False, text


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

    # If no clear response, send once more and capture.
    fake.write(b"a")
    fake.flush()
    log += read_for(fake, 0.8)
    return log


def upload_pattern_to_bridge(bridge_com: str, port: int, image: bytes) -> None:
    print(f"Connecting Bridge on {bridge_com}...")
    link = N64Link(
        bridge_com,
        perform_handshake=True,
        start_heartbeat=False,
    )

    try:
        if link.hello_info is not None:
            print(
                "Bridge HELLO OK: "
                f"fw={link.hello_info.firmware_major}."
                f"{link.hello_info.firmware_minor}, "
                f"ports={link.hello_info.port_count}, "
                f"cap=0x{link.hello_info.capabilities:08X}"
            )

        print(f"Sending PAK_MOUNT for port {port + 1}...")
        link.mount_controller_pak(port)

        print("Uploading 32KB Pak image in 32-byte chunks...")
        for offset in range(0, MEMPAK_SIZE_BYTES, MEMPAK_CHUNK_SIZE):
            link.upload_pak_chunk(
                port,
                offset,
                image[offset:offset + MEMPAK_CHUNK_SIZE],
            )

            # Gentle pacing so USB CDC + Pico parser are not flooded.
            if offset % 1024 == 0:
                time.sleep(0.002)

        time.sleep(0.25)
        print("Upload complete.")
    finally:
        link.close()


def trigger_fake_read(fake_com: str) -> tuple[list[int], int, str]:
    print(f"Connecting fake-console on {fake_com}...")
    fake = serial.Serial(
        fake_com,
        115200,
        timeout=0.05,
        write_timeout=0.5,
    )

    try:
        print("Waiting for fake-console CONNECTED state...")
        connected, log = wait_for_text(
            fake,
            ("STATE CONNECTED", "state=CONNECTED"),
            timeout=8.0,
        )

        if connected:
            print("Fake-console connected.")
        else:
            print("WARNING: did not see CONNECTED text; continuing anyway.")

        log += ensure_auto_off(fake)

        print("Sending fake-console Pak READ command: r")
        fake.write(b"r")
        fake.flush()

        read_log = ""
        end = time.monotonic() + 4.0

        while time.monotonic() < end:
            read_log += read_for(fake, 0.2)

            if "PAK READ CRC:" in read_log:
                break

        log += read_log

        data_match = re.search(
            r"PAK READ DATA:((?: [0-9A-Fa-f]{2}){32})",
            log,
        )
        crc_match = re.search(
            r"PAK READ CRC: ([0-9A-Fa-f]{2})",
            log,
        )

        if not data_match:
            raise RuntimeError(
                "Could not find PAK READ DATA line in fake-console output.\n\n"
                + log
            )

        if not crc_match:
            raise RuntimeError(
                "Could not find PAK READ CRC line in fake-console output.\n\n"
                + log
            )

        data = [
            int(token, 16)
            for token in data_match.group(1).strip().split()
        ]
        crc = int(crc_match.group(1), 16)

        return data, crc, log
    finally:
        fake.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Bench test: upload a 32KB Controller Pak image over USB, "
            "then read block 0 back through fake-console Joybus."
        )
    )
    parser.add_argument(
        "--bridge",
        required=True,
        help="Bridge Pico COM port, e.g. COM29",
    )
    parser.add_argument(
        "--fake",
        default="COM30",
        help="Fake-console Pico COM port, default COM30",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Zero-based N64 port id, default 0 = Port 1",
    )
    args = parser.parse_args()

    if not 0 <= args.port <= 3:
        raise SystemExit("--port must be 0, 1, 2, or 3")

    image = bytearray(MEMPAK_SIZE_BYTES)

    # Unique pattern. Block 0 becomes A0 A1 ... BF.
    for index in range(MEMPAK_SIZE_BYTES):
        image[index] = (0xA0 + index) & 0xFF

    expected_block = bytes(image[:MEMPAK_CHUNK_SIZE])
    expected_crc = mempak_crc8(expected_block)

    print("Expected block 0:")
    print(" ".join(f"{byte:02X}" for byte in expected_block))
    print(f"Expected CRC: {expected_crc:02X}")

    upload_pattern_to_bridge(args.bridge, args.port, bytes(image))

    actual_data, actual_crc, log = trigger_fake_read(args.fake)

    actual_block = bytes(actual_data)

    print("\nFake-console output summary:")
    print("PAK READ DATA:", " ".join(f"{byte:02X}" for byte in actual_block))
    print(f"PAK READ CRC: {actual_crc:02X}")

    if actual_block != expected_block:
        print("\nFAIL: readback data does not match uploaded Pak block 0.")
        print("\nFull fake-console log:")
        print(log)
        return 1

    if actual_crc != expected_crc:
        print("\nFAIL: readback CRC does not match expected CRC.")
        print("\nFull fake-console log:")
        print(log)
        return 1

    print("\nPASS: desktop upload -> bridge RAM -> fake-console Pak READ verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
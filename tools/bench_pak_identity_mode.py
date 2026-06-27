from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

import serial

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop-app"))

from n64_link import (
    ACC_CONTROLLER_PAK,
    MEMPAK_CHUNK_SIZE,
    MEMPAK_SIZE_BYTES,
    N64Link,
)


def read_for(ser: serial.Serial, seconds: float) -> str:
    end = time.monotonic() + seconds
    chunks = []

    while time.monotonic() < end:
        data = ser.read(4096)
        if data:
            chunks.append(data.decode("utf-8", errors="replace"))
        else:
            time.sleep(0.01)

    return "".join(chunks)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bridge", required=True)
    parser.add_argument("--fake", default="COM30")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()

    image = bytes((0xA0 + i) & 0xFF for i in range(MEMPAK_SIZE_BYTES))

    print(f"Connecting Bridge on {args.bridge}...")
    link = N64Link(args.bridge, perform_handshake=True, start_heartbeat=False)

    stop = threading.Event()

    def keep_port_alive():
        while not stop.is_set():
            try:
                link.send_input_state(
                    args.port,
                    True,
                    0,
                    0,
                    0,
                    0,
                    ACC_CONTROLLER_PAK,
                )
            except Exception:
                pass
            time.sleep(0.03)

    try:
        print("Mounting/uploading Pak image...")
        link.mount_controller_pak(args.port)

        for offset in range(0, MEMPAK_SIZE_BYTES, MEMPAK_CHUNK_SIZE):
            link.upload_pak_chunk(
                args.port,
                offset,
                image[offset:offset + MEMPAK_CHUNK_SIZE],
            )
            if offset % 1024 == 0:
                time.sleep(0.002)

        print("Sending continuous INPUT_STATE with accessory=Controller Pak...")
        worker = threading.Thread(target=keep_port_alive, daemon=True)
        worker.start()
        time.sleep(0.5)

        print(f"Connecting fake-console on {args.fake}...")
        fake = serial.Serial(args.fake, 115200, timeout=0.05, write_timeout=0.5)

        try:
            log = ""
            fake.write(b"a")
            fake.flush()
            log += read_for(fake, 1.0)

            if "AUTO OFF" in log:
                fake.write(b"a")
                fake.flush()
                log += read_for(fake, 1.0)

            end = time.monotonic() + 8.0
            while time.monotonic() < end:
                log += read_for(fake, 0.2)
                if "IDENTIFY OK:" in log:
                    break

            print("\nFake-console log:")
            print(log)

            if "IDENTIFY OK: 05 00 01" in log:
                print("\nPASS: identity reports Controller Pak inserted: 05 00 01")
                return 0

            if "IDENTIFY OK: 05 00 02" in log:
                print("\nFAIL: identity still reports No Pak: 05 00 02")
                return 1

            print("\nFAIL: no successful identify response found.")
            return 1
        finally:
            fake.close()
    finally:
        stop.set()
        time.sleep(0.1)
        link.close()


if __name__ == "__main__":
    raise SystemExit(main())

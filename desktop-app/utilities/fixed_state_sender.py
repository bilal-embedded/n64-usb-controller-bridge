from pathlib import Path
import sys
import time

# Allow this subfolder script to import modules from desktop-app.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from n64_link import N64Link


def parse_u8_hex(text: str) -> int:
    """Parse one unsigned 8-bit hexadecimal value."""
    value = int(text, 16)

    if not 0 <= value <= 0xFF:
        raise ValueError(f"Byte out of range: {text}")

    return value


def parse_s8_hex(text: str) -> int:
    """Parse an 8-bit hexadecimal value as a signed integer.

    Examples:
        50 -> +80
        B0 -> -80
        FF -> -1
        00 -> 0
    """
    value = parse_u8_hex(text)

    if value >= 0x80:
        return value - 0x100

    return value


if len(sys.argv) < 6:
    print("Usage:")
    print("  py -3.13 utilities\\fixed_state_sender.py COM29 b1 b2 x y")
    print("")
    print("Examples:")
    print("  No buttons:  py -3.13 utilities\\fixed_state_sender.py COM29 00 00 00 00")
    print("  A pressed:   py -3.13 utilities\\fixed_state_sender.py COM29 80 00 00 00")
    print("  Stick right: py -3.13 utilities\\fixed_state_sender.py COM29 00 00 50 00")
    print("  Stick left:  py -3.13 utilities\\fixed_state_sender.py COM29 00 00 B0 00")
    print("  Stick up:    py -3.13 utilities\\fixed_state_sender.py COM29 00 00 00 50")
    print("  Stick down:  py -3.13 utilities\\fixed_state_sender.py COM29 00 00 00 B0")
    sys.exit(1)


try:
    port = sys.argv[1]

    # Buttons are unsigned bytes.
    b1 = parse_u8_hex(sys.argv[2])
    b2 = parse_u8_hex(sys.argv[3])

    # Stick axes are signed int8 values.
    x = parse_s8_hex(sys.argv[4])
    y = parse_s8_hex(sys.argv[5])

except ValueError as exc:
    print(f"Invalid input: {exc}")
    sys.exit(1)


link = N64Link(port)

print(
    "Sending fixed state forever: "
    f"p0={b1:02X} {b2:02X} {x & 0xFF:02X} {y & 0xFF:02X} "
    f"(x={x:+d}, y={y:+d})"
)
print("Press Ctrl+C to stop.")

try:
    while True:
        link.send_state(0, b1, b2, x, y)

        dbg = link.read_debug()
        if dbg:
            print("[pico]", dbg.strip())

        time.sleep(1 / 60)

except KeyboardInterrupt:
    print("\nStopped.")

finally:
    link.ser.close()
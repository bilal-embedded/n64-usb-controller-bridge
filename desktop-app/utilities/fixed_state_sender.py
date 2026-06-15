from pathlib import Path
import sys
import time

# Allow this subfolder script to import modules from desktop-app.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from n64_link import N64Link

if len(sys.argv) < 6:
    print("Usage:")
    print("  py -3.13 fixed_state_sender.py COM29 b1 b2 x y")
    print("")
    print("Examples:")
    print("  No buttons: py -3.13 fixed_state_sender.py COM29 00 00 00 00")
    print("  A pressed:  py -3.13 fixed_state_sender.py COM29 80 00 00 00")
    print("  W/up:       py -3.13 fixed_state_sender.py COM29 00 00 00 51")
    sys.exit(1)

port = sys.argv[1]
b1 = int(sys.argv[2], 16)
b2 = int(sys.argv[3], 16)
x  = int(sys.argv[4], 16)
y  = int(sys.argv[5], 16)

link = N64Link(port)

print(f"Sending fixed state forever: p0={b1:02X} {b2:02X} {x:02X} {y:02X}")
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
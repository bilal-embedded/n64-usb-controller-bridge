"""
latency_test.py - measures PC->Pico->PC round-trip latency (spec-exact frames).

Requires bridge_test.c v3 and runs from desktop-app/. CLOSE the GUI first -
only one program may hold the COM port. If this file lives in tests/, the
sys.path line lets it import n64_link from the parent desktop-app folder.

Round trip = PC writes a changed INPUT_STATE -> Pico processes -> Pico prints
its CHG line -> PC reads it. Includes USB in both directions, so the one-way
keypress->wire latency that matters for gaming is LOWER than these numbers.
"""

from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import time
import serial
from n64_link import build_frame, build_input_state, MSG_INPUT_STATE

if len(sys.argv) < 2:
    print("Usage: py -3.13 latency_test.py COMxx")
    sys.exit(1)

ser = serial.Serial(sys.argv[1], 115200, timeout=0.3)
time.sleep(2.0)
ser.reset_input_buffer()

states = [(0x00, 0x00), (0x80, 0x00)]   # alternate: nothing <-> A
samples = []
seq = 0

print("Measuring 200 round trips...")
for i in range(205):
    b1, b2 = states[i % 2]
    payload = build_input_state(connected=1, buttons1=b1, buttons2=b2,
                                stick_x=0, stick_y=0)
    frame = build_frame(MSG_INPUT_STATE, 0, payload, seq)
    seq = (seq + 1) & 0xFFFF

    ser.reset_input_buffer()
    t0 = time.perf_counter()
    ser.write(frame)

    line = b""
    while True:
        ch = ser.read(1)
        if not ch:
            break
        if ch == b"\n":
            break
        line += ch
    t1 = time.perf_counter()

    if line.startswith(b"CHG") and i >= 5:
        samples.append((t1 - t0) * 1000.0)
    time.sleep(0.03)

if not samples:
    print("No CHG responses. Is bridge_test.c v3 flashed? Is the GUI closed?")
    sys.exit(1)

samples.sort()
n = len(samples)
def pct(pp): return samples[min(n - 1, int(pp * n))]
print(f"\nRound-trip latency over {n} samples (milliseconds):")
print(f"  min    = {samples[0]:.2f}")
print(f"  median = {pct(0.50):.2f}")
print(f"  p95    = {pct(0.95):.2f}")
print(f"  max    = {samples[-1]:.2f}")
print("\nOne-way keypress->wire latency is LOWER than the median above.")
ser.close()

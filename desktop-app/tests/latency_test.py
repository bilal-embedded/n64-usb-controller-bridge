"""
latency_test.py - measures PC->Pico->PC round-trip latency.

Requires bridge_test.c v2 (the one that prints "CHG p0=..." on change).
CLOSE the GUI first - only this script may talk to the Pico during the test.

Run:  py -3.13 latency_test.py COM29

What it measures: time from "PC writes a changed-state packet" to "PC reads
the Pico's CHG acknowledgement". This is ROUND TRIP and includes USB latency
in BOTH directions plus the Pico's USB flush, so the real one-way
keypress->wire latency that matters for gaming is LESS than these numbers.
Treat the result as a pessimistic upper bound.
"""

from pathlib import Path
import sys
import time
import serial

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from n64_link import build_frame, MSG_CONTROLLER_STATE

if len(sys.argv) < 2:
    print("Usage: py -3.13 latency_test.py COMxx")
    sys.exit(1)

ser = serial.Serial(sys.argv[1], 115200, timeout=0.3)
time.sleep(2.0)                 # let the Pico settle after USB (re)connect
ser.reset_input_buffer()

states = [(0x00, 0, 0, 0), (0x80, 0, 0, 0)]   # alternate: nothing <-> A
samples = []
seq = 0

print("Measuring 200 round trips...")
for i in range(205):
    b1, b2, x, y = states[i % 2]
    frame = build_frame(MSG_CONTROLLER_STATE, 0, bytes([b1, b2, x & 0xFF, y & 0xFF]), seq)
    seq = (seq + 1) & 0xFFFF

    ser.reset_input_buffer()
    t0 = time.perf_counter()
    ser.write(frame)

    line = b""
    while True:
        ch = ser.read(1)
        if not ch:
            break                      # timeout
        if ch == b"\n":
            break
        line += ch
    t1 = time.perf_counter()

    if line.startswith(b"CHG") and i >= 5:    # skip 5 warmup iterations
        samples.append((t1 - t0) * 1000.0)
    time.sleep(0.03)

if not samples:
    print("No CHG responses. Is bridge_test.c v2 flashed? Is the GUI closed?")
    sys.exit(1)

samples.sort()
n = len(samples)
def pct(p): return samples[min(n - 1, int(p * n))]

print(f"\nRound-trip latency over {n} samples (milliseconds):")
print(f"  min    = {samples[0]:.2f}")
print(f"  median = {pct(0.50):.2f}")
print(f"  p95    = {pct(0.95):.2f}")
print(f"  max    = {samples[-1]:.2f}")
print("\nOne-way keypress->wire latency is LOWER than the median above.")
ser.close()

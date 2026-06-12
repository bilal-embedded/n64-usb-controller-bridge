"""
joybus_decode.py - decodes a DSView/sigrok CSV export into joybus bytes.

Turns cursor-and-eyeball verification into automated proof:
  - classifies every LOW pulse: ~1us = bit 1, ~3us = bit 0, ~2us = stop bit
  - groups bits MSB-first into bytes per burst
  - flags ANY pulse outside +/-0.30 us tolerance
  - prints pulse-width statistics (your V1/V3/V6 numbers, computed over ALL bits)

Export from DSView:  File -> Export -> CSV, CH0 enabled.
Usage:
  py -3.13 joybus_decode.py capture.csv
  py -3.13 joybus_decode.py capture.csv --rate 50000000   (if file has sample
                                          indexes instead of time in seconds)
"""

import sys
import csv

TOL = 0.30e-6          # +/- tolerance on every pulse width
IDLE_GAP = 50e-6       # HIGH longer than this = burst boundary


def load_edges(path, rate=None):
    """Return list of (time_seconds, level) transitions."""
    edges = []
    prev_level = None
    row_index = 0
    with open(path, newline="") as f:
        for raw in csv.reader(f):
            if not raw:
                continue
            try:
                t = float(raw[0])
                level = int(float(raw[-1]))
            except ValueError:
                continue  # header / comment line
            if rate:
                t = row_index / rate
            row_index += 1
            if level != prev_level:
                edges.append((t, level))
                prev_level = level
    return edges


def classify(width):
    if abs(width - 1e-6) <= TOL:
        return "1"
    if abs(width - 3e-6) <= TOL:
        return "0"
    if abs(width - 2e-6) <= TOL:
        return "S"      # controller stop bit
    return "?"


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    rate = None
    if "--rate" in sys.argv:
        rate = float(sys.argv[sys.argv.index("--rate") + 1])

    edges = load_edges(sys.argv[1], rate)
    if len(edges) < 4:
        print("No transitions found. Wrong column format? Try --rate <hz>.")
        sys.exit(1)

    # Build LOW pulses: (start, width, gap_to_next_fall)
    pulses = []
    i = 0
    while i < len(edges) - 1:
        t, lvl = edges[i]
        if lvl == 0:
            t_rise = edges[i + 1][0]
            width = t_rise - t
            gap = (edges[i + 2][0] - t_rise) if i + 2 < len(edges) else IDLE_GAP * 2
            pulses.append((t, width, gap))
            i += 2
        else:
            i += 1

    bursts, current = [], []
    for p in pulses:
        current.append(p)
        if p[2] >= IDLE_GAP:
            bursts.append(current)
            current = []
    if current:
        bursts.append(current)

    ones, zeros, stops, errors = [], [], [], []

    for bi, burst in enumerate(bursts):
        bits = ""
        for t, width, _gap in burst:
            sym = classify(width)
            if sym == "1":
                ones.append(width); bits += "1"
            elif sym == "0":
                zeros.append(width); bits += "0"
            elif sym == "S":
                stops.append(width)
            else:
                errors.append((t, width))
        data_bits = bits
        byts = [int(data_bits[i:i + 8], 2) for i in range(0, len(data_bits) - 7, 8)]
        leftover = len(data_bits) % 8
        hexs = " ".join(f"{b:02X}" for b in byts)
        print(f"Burst {bi}: {len(data_bits)} bits -> {hexs}"
              + (f"  (+{leftover} leftover bits!)" if leftover else ""))

    def stats(name, vals, target):
        if not vals:
            return
        lo, hi = min(vals) * 1e6, max(vals) * 1e6
        print(f"  {name}: n={len(vals)}  min={lo:.2f}us  max={hi:.2f}us"
              f"  (target {target}us +/-{TOL*1e6:.2f})")

    print("\nPulse statistics:")
    stats("1-bit LOW (V3)", ones, "1.0")
    stats("0-bit LOW (V1)", zeros, "3.0")
    stats("stop  LOW (V6)", stops, "2.0")

    if errors:
        print(f"\nFAIL: {len(errors)} pulse(s) outside tolerance:")
        for t, w in errors[:10]:
            print(f"  at t={t*1e6:.2f}us width={w*1e6:.2f}us")
        sys.exit(2)
    print("\nPASS: every pulse within tolerance.")


if __name__ == "__main__":
    main()

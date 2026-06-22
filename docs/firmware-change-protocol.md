# Firmware Change Protocol — N64 USB Controller Bridge

Applies to all changes to `Firmware/` (`bridge_test.c`, `fake_console.c`, and any
`*.pio`). The goal is simple: the only firmware a real Nintendo 64 has ever
accepted is the build under tag `rc1-real-n64-pass-2026-06-19`. Every change is
**unvalidated until it re-proves itself** against that baseline.

---

## Core rules

1. **No scripts edit firmware.** Never run a string-replace / `replace_once`
   patch script against `*.c` or `*.pio`. A half-applied patch on the real-time
   core is how you brick the validated baseline. Open the file, make the change
   by hand, read your own diff. Patch scripts are acceptable only for desktop
   Python, never for firmware.

2. **Branch from the tag.** One logical change per branch off
   `rc2-four-port-pak`, one commit. The `rc1-real-n64-pass-2026-06-19` tag is the
   rollback point and does not move.

3. **The baseline build is sacred.** Keep a copy of the validated
   `bridge_test.uf2` and its build settings. If anything regresses, you reflash
   the known-good `.uf2` and start over from the diff.

---

## Per-change checklist

### 1. Compile clean — zero new warnings
```
Pico extension → Clean Project → Compile Project
```
New warnings on a real-time core (uninitialized vars, implicit conversions,
alignment) are bugs, not noise. Fix before flashing.

### 2. Diff-review the timing surface
```
git diff -- Firmware/
```
Read every line. For `*.pio`, **count cycles by hand** — each `set pindirs [n]`
delay slot is microseconds on the wire (SM clock 8 MHz → 1 cycle = 0.125 µs,
1 bit cell ≈ 4 µs). If the change touches `core1_joybus_service`,
`send_joybus_reply`, or any PIO program, the cycle count is part of the diff.

### 3. Bench-test against the fake console
Flash both Picos. Watch the fake-console serial output:
```
py -3.13 -m serial.tools.miniterm COM30 115200
```
Require:
```
IDENTITY OK: 05 00 02
poll_ok increasing, misses=0
```
A change that compiles but breaks identity/poll dies here, not in a commit.

### 4. Capture the wire (timing-critical changes only)
DSLogic CH0 on the shared GPIO15 Joybus line, common ground. Compare against a
saved baseline capture:
- bit cell ≈ 4 µs
- `05 00 02` identity reply
- 32-bit poll reply
- controller stop (LOW ≈ 2 µs, then release)

If the edges moved, you changed timing — see **Hard stop**.

### 5. Commit only after compile + bench pass
```
git diff --check
git add Firmware/<changed files only>
git commit -m "<names the change>"
git push
```

---

## Hard stop — timing changes need real-console proof

Any change that alters Joybus timing is **not validated** until it passes on a
real N64 again, or at minimum fake-console + DSLogic show unchanged edge timing.
Fake-console green alone never proved real-N64 acceptance and never will.

Changes that trip this rule:
- New or modified PIO program (e.g. combined RX/TX, or the lean RX re-arm).
- The per-reply `pio_sm_init` → `clear_fifos` + `restart` + `exec(jmp)` rework.
- Four-port routing and per-port SM/GPIO bindings.
- Any Pak work (`0x02` read / `0x03` write add real per-command CPU + DMA time).

Each of these needs a fresh bench capture before you trust it.

---

## Pak phase prerequisite

The fake console currently issues only `0x00` / `0xFF` / `0x01` and accepts any
`05 00 xx` identity. It cannot send `0x02` / `0x03` or check the status byte, so
**Step 4 above is impossible for Pak until the harness is extended.** Building the
test instrument is the *first* firmware task of the Pak milestone — before the
feature itself.

---

## Validated electrical setup (replicate exactly)

Per the client Setup Guide, the configuration that passed on real hardware:

```
N64 cable plug:  Left = GND, Centre = Data, Right = 3.3 V
Per port:
  N64 GND (left)    -> Pico GND (common)
  N64 Data (centre) -> assigned Pico GPIO
  1 kΩ pull-up      -> Pico 3V3_OUT to that data line
  N64 3.3 V (right) -> NOT CONNECTED, insulated
  Pico powered from USB
```

Do **not** change the pull-up/ground topology — including connecting the N64's
own 3.3 V wire — unless a controlled real-console test proves the change.

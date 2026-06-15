"""
test_mapping_model.py - hardware-free unit tests for the mapping brain.

Run from desktop-app/:   py -3.13 test_mapping_model.py

Needs NO Pico, NO analyzer, NO gamepad. It feeds synthetic input snapshots
into MappingModel.build_state() and checks the 4-byte N64 state is correct,
including bit positions, the analog Y inversion, two's-complement negatives,
deadzone, and the +/-81 clamp.
"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mapping_model import MappingModel, STICK_MAX


def kb_snap(*keycodes):
    return {"keys": set(keycodes), "joy": {}}


def joy_snap(axes=None, buttons=None, hats=None):
    return {"keys": set(), "joy": {0: {
        "axes": axes or [], "buttons": buttons or [], "hats": hats or []}}}


def byte(v):
    return v & 0xFF


passed = failed = 0
def check(name, got, want):
    global passed, failed
    if got == want:
        passed += 1
        print(f"  PASS  {name}: {got}")
    else:
        failed += 1
        print(f"  FAIL  {name}: got {got}, want {want}")


# ---- buttons: each maps to the right byte and bit ----
m = MappingModel()
m.bindings = {"A": "kb:65", "Start": "kb:66", "L": "kb:67", "C-Right": "kb:68"}

check("A pressed -> 80 00", m.build_state(kb_snap(65))[:2], (0x80, 0x00))
check("Start pressed -> 10 00", m.build_state(kb_snap(66))[:2], (0x10, 0x00))
check("L pressed -> 00 20", m.build_state(kb_snap(67))[:2], (0x00, 0x20))
check("C-Right pressed -> 00 01", m.build_state(kb_snap(68))[:2], (0x00, 0x01))
check("nothing pressed -> 00 00", m.build_state(kb_snap())[:2], (0x00, 0x00))
check("A+Start together -> 90 00", m.build_state(kb_snap(65, 66))[:2], (0x90, 0x00))

# ---- analog stick X: full right / full left, with two's-complement byte ----
m2 = MappingModel()
m2.bindings = {"Stick X axis": "joy0:axis0"}
x_right = m2.build_state(joy_snap(axes=[1.0, 0.0]))[2]
x_left = m2.build_state(joy_snap(axes=[-1.0, 0.0]))[2]
check("stick full right -> +81", x_right, STICK_MAX)
check("stick full left  -> -81", x_left, -STICK_MAX)
check("left as byte -> 0xAF", byte(x_left), 0xAF)   # matches sweep test 6

# ---- analog Y inversion: SDL up = -1.0 must become N64 up = +81 ----
m3 = MappingModel()
m3.bindings = {"Stick Y axis": "joy0:axis1"}
y_up = m3.build_state(joy_snap(axes=[0.0, -1.0]))[3]
check("SDL up (-1) -> N64 up (+81)", y_up, STICK_MAX)

# ---- deadzone: tiny axis value reads as centered ----
y_dead = m3.build_state(joy_snap(axes=[0.0, 0.05]))[3]
check("0.05 inside deadzone -> 0", y_dead, 0)

# ---- digital stick direction via keyboard ----
m4 = MappingModel()
m4.bindings = {"Stick X+": "kb:68", "Stick Y+": "kb:87"}   # D, W
check("D held -> stick X +81", m4.build_state(kb_snap(68))[2], STICK_MAX)
check("W held -> stick Y +81", m4.build_state(kb_snap(87))[3], STICK_MAX)

# ---- clamp never exceeds +/-81 even if math overshoots ----
m5 = MappingModel()
m5.bindings = {"Stick X axis": "joy0:axis0"}
x_over = m5.build_state(joy_snap(axes=[2.0, 0.0]))[2]   # impossible 2.0, must clamp
check("over-range clamps to +81", x_over, STICK_MAX)

print(f"\n{passed} passed, {failed} failed")
if failed:
    raise SystemExit(1)
print("ALL MAPPING TESTS PASSED")

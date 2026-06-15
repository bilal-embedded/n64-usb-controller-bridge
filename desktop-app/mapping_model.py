"""
mapping_model.py - the mapping brain. No GUI code in here on purpose:
this module is unit-testable and survives any future GUI rewrite.

A binding maps a SOURCE (something on a real device) to a TARGET (an N64 control).

Source strings:
  "kb:<qt_keycode>"            keyboard key (Qt key code, captured by the GUI)
  "joy<d>:btn<n>"              joystick d, button n
  "joy<d>:axis<n>:+"           joystick d, axis n pushed positive  (digital use)
  "joy<d>:axis<n>:-"           joystick d, axis n pushed negative  (digital use)
  "joy<d>:axis<n>"             joystick d, axis n, full analog     (stick axes)
  "joy<d>:hat<n>:up|down|left|right"   D-pad direction

Targets (the rows of the GUI table):
  14 buttons: A B Z Start D-Up D-Down D-Left D-Right L R C-Up C-Down C-Left C-Right
  4 digital stick directions: Stick X+  Stick X-  Stick Y+  Stick Y-
  2 analog axes:              Stick X axis        Stick Y axis
"""
from pathlib import Path
import sys

# Allow scripts inside tests/ or utilities/ to import desktop-app modules.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import json

STICK_MAX = 81          # real-hardware clamp (dev plan A.4.4)
DEADZONE = 0.08
DIGITAL_THRESHOLD = 0.5  # analog source treated as "pressed" beyond this

N64_BUTTONS = {
    "A": (0, 0x80), "B": (0, 0x40), "Z": (0, 0x20), "Start": (0, 0x10),
    "D-Up": (0, 0x08), "D-Down": (0, 0x04), "D-Left": (0, 0x02), "D-Right": (0, 0x01),
    "L": (1, 0x20), "R": (1, 0x10),
    "C-Up": (1, 0x08), "C-Down": (1, 0x04), "C-Left": (1, 0x02), "C-Right": (1, 0x01),
}

DIGITAL_STICK = {
    "Stick X+": ("x", +1), "Stick X-": ("x", -1),
    "Stick Y+": ("y", +1), "Stick Y-": ("y", -1),
}

ANALOG_STICK = {"Stick X axis": "x", "Stick Y axis": "y"}

ALL_TARGETS = (list(N64_BUTTONS) + list(DIGITAL_STICK) + list(ANALOG_STICK))


class MappingModel:
    def __init__(self):
        self.bindings = {}      # target_name -> source string

    # ---------- profile persistence ----------
    def save(self, path):
        with open(path, "w") as f:
            json.dump({"version": 1, "bindings": self.bindings}, f, indent=2)

    def load(self, path):
        with open(path) as f:
            data = json.load(f)
        self.bindings = data.get("bindings", {})

    # ---------- source evaluation ----------
    @staticmethod
    def _digital(source, snap):
        """Is this source 'pressed' right now? snap = InputPoller snapshot."""
        try:
            if source.startswith("kb:"):
                return int(source[3:]) in snap["keys"]
            dev, rest = source.split(":", 1)
            d = snap["joy"].get(int(dev[3:]))
            if d is None:
                return False
            if rest.startswith("btn"):
                n = int(rest[3:])
                return n < len(d["buttons"]) and d["buttons"][n]
            if rest.startswith("axis"):
                body = rest[4:]
                if body.endswith("+"):
                    n = int(body[:-2]) if ":" in body else int(body[:-1])
                    return d["axes"][n] > DIGITAL_THRESHOLD
                if body.endswith("-"):
                    n = int(body[:-2]) if ":" in body else int(body[:-1])
                    return d["axes"][n] < -DIGITAL_THRESHOLD
                return False
            if rest.startswith("hat"):
                n_str, direction = rest[3:].split(":")
                hx, hy = d["hats"][int(n_str)]
                return {"up": hy == 1, "down": hy == -1,
                        "left": hx == -1, "right": hx == 1}[direction]
        except (KeyError, IndexError, ValueError):
            return False
        return False

    @staticmethod
    def _analog(source, snap):
        """Axis value -1..1 with deadzone, or 0.0."""
        try:
            dev, rest = source.split(":", 1)
            d = snap["joy"].get(int(dev[3:]))
            if d is None or not rest.startswith("axis"):
                return 0.0
            v = d["axes"][int(rest[4:])]
            return 0.0 if abs(v) < DEADZONE else v
        except (KeyError, IndexError, ValueError):
            return 0.0

    # ---------- the one function the 60 Hz loop calls ----------
    def build_state(self, snap):
        """Return (buttons1, buttons2, stick_x, stick_y) for the N64 packet."""
        b = [0, 0]
        for name, (idx, mask) in N64_BUTTONS.items():
            src = self.bindings.get(name)
            if src and self._digital(src, snap):
                b[idx] |= mask

        ax = {"x": 0.0, "y": 0.0}
        for name, axis in ANALOG_STICK.items():
            src = self.bindings.get(name)
            if src:
                v = self._analog(src, snap)
                if axis == "y":
                    v = -v   # SDL axes: down = positive; N64: up = positive
                if abs(v) > abs(ax[axis]):
                    ax[axis] = v

        dig = {"x": 0, "y": 0}
        for name, (axis, sign) in DIGITAL_STICK.items():
            src = self.bindings.get(name)
            if src and self._digital(src, snap):
                dig[axis] += sign

        out = {}
        for axis in ("x", "y"):
            analog = int(round(ax[axis] * STICK_MAX))
            digital = dig[axis] * STICK_MAX
            v = digital if abs(digital) > abs(analog) else analog
            out[axis] = max(-STICK_MAX, min(STICK_MAX, v))

        return b[0], b[1], out["x"], out["y"]

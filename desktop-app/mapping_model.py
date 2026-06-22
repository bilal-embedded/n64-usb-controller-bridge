"""
Per-port N64 mapping model.

Binding source formats:
  kb:<qt_keycode>
      Combined Qt keyboard; GUI must have focus.

  rawkbd:<device_id>:key<vkey>
      One physical Windows keyboard captured through Raw Input.

  joy<index>:btn<n>
  joy<index>:axis<n>:+
  joy<index>:axis<n>:-
  joy<index>:axis<n>
  joy<index>:hat<n>:up|down|left|right

Profiles now also store the assigned input device and enabled state. Version-1
profiles containing only bindings remain loadable.
"""

from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


STICK_MAX = 80
DEADZONE = 0.08
DIGITAL_THRESHOLD = 0.5

N64_BUTTONS = {
    "A": (0, 0x80),
    "B": (0, 0x40),
    "Z": (0, 0x20),
    "Start": (0, 0x10),
    "D-Up": (0, 0x08),
    "D-Down": (0, 0x04),
    "D-Left": (0, 0x02),
    "D-Right": (0, 0x01),
    "L": (1, 0x20),
    "R": (1, 0x10),
    "C-Up": (1, 0x08),
    "C-Down": (1, 0x04),
    "C-Left": (1, 0x02),
    "C-Right": (1, 0x01),
}

DIGITAL_STICK = {
    "Stick X+": ("x", +1),
    "Stick X-": ("x", -1),
    "Stick Y+": ("y", +1),
    "Stick Y-": ("y", -1),
}

ANALOG_STICK = {
    "Stick X axis": "x",
    "Stick Y axis": "y",
}

ALL_TARGETS = (
    list(N64_BUTTONS)
    + list(DIGITAL_STICK)
    + list(ANALOG_STICK)
)


class MappingModel:
    def __init__(
        self,
        *,
        port_id=0,
        device_id="combined-keyboard",
        enabled=True,
        accessory_mode=0,
        pak_file_path="",
    ):
        self.port_id = int(port_id)
        self.device_id = str(device_id)
        self.enabled = bool(enabled)
        self.accessory_mode = int(accessory_mode)
        self.pak_file_path = str(pak_file_path or "")
        self.bindings = {}

    @staticmethod
    def _source_device_id(source):
        """Return the logical device id encoded in a binding source."""
        if not isinstance(source, str):
            return None

        if source.startswith("kb:"):
            return "combined-keyboard"

        if source.startswith("rawkbd:"):
            try:
                _prefix, device_id, _token = source.split(":", 2)
                return device_id
            except ValueError:
                return None

        if source.startswith("joy"):
            return source.split(":", 1)[0]

        return None

    def _source_matches_assigned_device(self, source):
        """True only when a binding belongs to this port's assigned device."""
        return self._source_device_id(source) == self.device_id

    def change_device(self, device_id, *, clear_bindings=False):
        """Assign a new device and optionally clear device-specific mappings.

        Returns True when the assigned device actually changed.
        """
        new_device_id = str(device_id)
        if new_device_id == self.device_id:
            return False

        self.device_id = new_device_id
        if clear_bindings:
            self.bindings.clear()
        return True

    @staticmethod
    def _binding_sources(value):
        """Return a normalized list of binding source strings.

        RC1/RC2 compatibility:
          - Version 1/2 profiles used one string per target.
          - Version 3 profiles use a list of strings per target.
        The runtime accepts both forms so older tests/profiles keep working.
        """
        if value is None:
            return []

        if isinstance(value, str):
            return [value] if value else []

        if isinstance(value, (list, tuple)):
            return [str(item) for item in value if str(item)]

        return []

    def binding_sources(self, target):
        return self._binding_sources(self.bindings.get(target))

    def binding_text(self, target):
        return "; ".join(self.binding_sources(target))

    def add_binding(self, target, source):
        source = str(source)
        sources = self.binding_sources(target)
        if source and source not in sources:
            sources.append(source)
        if sources:
            self.bindings[target] = sources
        else:
            self.bindings.pop(target, None)

    def set_binding(self, target, source):
        source = str(source)
        if source:
            self.bindings[target] = [source]
        else:
            self.bindings.pop(target, None)

    def clear_binding(self, target):
        self.bindings.pop(target, None)

    def clear_all_bindings(self):
        self.bindings.clear()

    def _serializable_bindings(self):
        return {
            target: self.binding_sources(target)
            for target in self.bindings
            if self.binding_sources(target)
        }

    def save(self, path):
        with open(path, "w", encoding="utf-8") as file:
            json.dump(
                {
                    "version": 3,
                    "port_id": self.port_id,
                    "device_id": self.device_id,
                    "enabled": self.enabled,
                    "accessory_mode": self.accessory_mode,
                    "pak_file_path": self.pak_file_path,
                    "bindings": self._serializable_bindings(),
                },
                file,
                indent=2,
            )

    def load(self, path):
        with open(path, encoding="utf-8") as file:
            data = json.load(file)

        raw_bindings = dict(data.get("bindings", {}))
        self.bindings = {
            target: self._binding_sources(value)
            for target, value in raw_bindings.items()
            if self._binding_sources(value)
        }

        if int(data.get("version", 1)) >= 2:
            self.device_id = str(
                data.get("device_id", self.device_id)
            )
            self.enabled = bool(
                data.get("enabled", self.enabled)
            )
            self.accessory_mode = int(
                data.get("accessory_mode", self.accessory_mode)
            )
            self.pak_file_path = str(
                data.get("pak_file_path", self.pak_file_path)
                or ""
            )

    @staticmethod
    def _digital(source, snapshot):
        try:
            if source.startswith("kb:"):
                return int(source[3:]) in snapshot.get("keys", set())

            if source.startswith("rawkbd:"):
                _prefix, device_id, key_token = source.split(":", 2)
                if not key_token.startswith("key"):
                    return False
                virtual_key = int(key_token[3:])
                return virtual_key in snapshot.get(
                    "raw_keys", {}
                ).get(device_id, set())

            device, remainder = source.split(":", 1)
            if not device.startswith("joy"):
                return False

            gamepad = snapshot.get("joy", {}).get(
                int(device[3:])
            )
            if gamepad is None:
                return False

            if remainder.startswith("btn"):
                button = int(remainder[3:])
                return (
                    button < len(gamepad["buttons"])
                    and bool(gamepad["buttons"][button])
                )

            if remainder.startswith("axis"):
                axis_body = remainder[4:]

                if axis_body.endswith(":+"):
                    axis = int(axis_body[:-2])
                    return (
                        axis < len(gamepad["axes"])
                        and gamepad["axes"][axis]
                        > DIGITAL_THRESHOLD
                    )

                if axis_body.endswith(":-"):
                    axis = int(axis_body[:-2])
                    return (
                        axis < len(gamepad["axes"])
                        and gamepad["axes"][axis]
                        < -DIGITAL_THRESHOLD
                    )

                return False

            if remainder.startswith("hat"):
                hat_number, direction = remainder[3:].split(":")
                hat = int(hat_number)
                if hat >= len(gamepad["hats"]):
                    return False
                horizontal, vertical = gamepad["hats"][hat]
                return {
                    "up": vertical == 1,
                    "down": vertical == -1,
                    "left": horizontal == -1,
                    "right": horizontal == 1,
                }[direction]

        except (KeyError, IndexError, TypeError, ValueError):
            return False

        return False

    @staticmethod
    def _analog(source, snapshot):
        try:
            device, remainder = source.split(":", 1)
            if not device.startswith("joy"):
                return 0.0
            if not remainder.startswith("axis"):
                return 0.0

            gamepad = snapshot.get("joy", {}).get(
                int(device[3:])
            )
            if gamepad is None:
                return 0.0

            axis = int(remainder[4:])
            if axis >= len(gamepad["axes"]):
                return 0.0

            value = float(gamepad["axes"][axis])
            return 0.0 if abs(value) < DEADZONE else value

        except (KeyError, IndexError, TypeError, ValueError):
            return 0.0

    def build_state(self, snapshot):
        button_bytes = [0, 0]

        for target, (byte_index, mask) in N64_BUTTONS.items():
            for source in self.binding_sources(target):
                if (
                    self._source_matches_assigned_device(source)
                    and self._digital(source, snapshot)
                ):
                    button_bytes[byte_index] |= mask
                    break

        analog_axes = {"x": 0.0, "y": 0.0}

        for target, axis_name in ANALOG_STICK.items():
            for source in self.binding_sources(target):
                if not self._source_matches_assigned_device(source):
                    continue

                value = self._analog(source, snapshot)
                if axis_name == "y":
                    value = -value

                if abs(value) > abs(analog_axes[axis_name]):
                    analog_axes[axis_name] = value

        digital_axes = {"x": 0, "y": 0}

        for target, (axis_name, sign) in DIGITAL_STICK.items():
            for source in self.binding_sources(target):
                if (
                    self._source_matches_assigned_device(source)
                    and self._digital(source, snapshot)
                ):
                    digital_axes[axis_name] += sign
                    break

        output = {}

        for axis_name in ("x", "y"):
            analog = int(round(
                analog_axes[axis_name] * STICK_MAX
            ))
            digital = (
                digital_axes[axis_name] * STICK_MAX
            )

            value = (
                digital
                if abs(digital) > abs(analog)
                else analog
            )
            output[axis_name] = max(
                -STICK_MAX,
                min(STICK_MAX, value),
            )

        return (
            button_bytes[0],
            button_bytes[1],
            output["x"],
            output["y"],
        )

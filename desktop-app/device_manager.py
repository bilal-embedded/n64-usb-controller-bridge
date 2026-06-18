"""
Unified physical-input device manager.

- Qt combined keyboard: legacy/fallback input while the GUI has focus.
- Windows Raw Input keyboards: distinct physical keyboards, background capable.
- pygame/SDL gamepads: existing gamepad support.
"""

from dataclasses import dataclass
from typing import List, Set

from input_poller import InputPoller
from raw_keyboard_windows import RawKeyboardManager


@dataclass(frozen=True)
class InputDeviceInfo:
    device_id: str
    name: str
    kind: str
    available: bool = True


class DeviceManager:
    def __init__(self):
        self.gamepads = InputPoller()
        self.raw_keyboards = RawKeyboardManager()

    def rescan(self):
        self.gamepads.rescan()
        self.raw_keyboards.rescan()

    def devices(self) -> List[InputDeviceInfo]:
        devices = [
            InputDeviceInfo(
                device_id="combined-keyboard",
                name="Combined keyboard (GUI focus)",
                kind="keyboard",
            )
        ]

        for device in self.raw_keyboards.devices().values():
            devices.append(
                InputDeviceInfo(
                    device_id=device.device_id,
                    name=device.name,
                    kind="keyboard",
                )
            )

        for device_id, name in self.gamepads.device_names().items():
            devices.append(
                InputDeviceInfo(
                    device_id=device_id,
                    name=name,
                    kind="gamepad",
                )
            )

        return devices

    def device_name(self, device_id: str) -> str:
        for device in self.devices():
            if device.device_id == device_id:
                return device.name
        return "Device unavailable"

    def snapshot(self, combined_keys: Set[int]):
        gamepad_snapshot = self.gamepads.snapshot()
        return {
            "keys": set(combined_keys),
            "raw_keys": self.raw_keyboards.snapshot(),
            "joy": gamepad_snapshot["joy"],
        }

    @property
    def raw_keyboard_available(self) -> bool:
        return bool(self.raw_keyboards.available)

    @property
    def raw_keyboard_error(self) -> str:
        return self.raw_keyboards.startup_error

    def close(self):
        self.raw_keyboards.close()
        self.gamepads.close()

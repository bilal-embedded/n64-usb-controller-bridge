"""
Gamepad polling and input-transition detection for the N64 Bridge GUI.

Physical keyboards are handled separately by Windows Raw Input and merged into
the snapshot by device_manager.py.
"""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"

import pygame


class InputPoller:
    def __init__(self):
        pygame.init()
        pygame.joystick.init()
        self.sticks = {}
        self.rescan()

    def rescan(self):
        pygame.joystick.quit()
        pygame.joystick.init()
        self.sticks = {}

        for index in range(pygame.joystick.get_count()):
            joystick = pygame.joystick.Joystick(index)
            joystick.init()
            self.sticks[index] = joystick

    def device_names(self):
        return {
            f"joy{index}": joystick.get_name()
            for index, joystick in self.sticks.items()
        }

    def snapshot(self):
        snapshot = {"joy": {}}

        if not pygame.get_init() or not pygame.joystick.get_init():
            return snapshot

        try:
            pygame.event.pump()
        except pygame.error:
            return snapshot

        for index, joystick in self.sticks.items():
            try:
                snapshot["joy"][index] = {
                    "buttons": [
                        joystick.get_button(button)
                        for button in range(joystick.get_numbuttons())
                    ],
                    "axes": [
                        joystick.get_axis(axis)
                        for axis in range(joystick.get_numaxes())
                    ],
                    "hats": [
                        joystick.get_hat(hat)
                        for hat in range(joystick.get_numhats())
                    ],
                }
            except pygame.error:
                continue

        return snapshot

    def close(self):
        self.sticks = {}
        pygame.joystick.quit()
        pygame.quit()


def _allowed_gamepad_indexes(allowed_device_id):
    if allowed_device_id is None:
        return None
    if not allowed_device_id.startswith("joy"):
        return set()
    try:
        return {int(allowed_device_id[3:])}
    except ValueError:
        return set()


def detect_new_input(prev, cur, allowed_device_id=None):
    """Return the first newly activated source string.

    Snapshot keys:
        keys: set[int]                     combined Qt keyboard
        raw_keys: dict[device_id, set[int]]
        joy: dict[index, gamepad snapshot]
    """

    if allowed_device_id in (None, "combined-keyboard"):
        old_keys = prev.get("keys", set())
        new_keys = cur.get("keys", set())
        pressed = sorted(new_keys - old_keys)
        if pressed:
            return f"kb:{pressed[0]}"

    raw_prev = prev.get("raw_keys", {})
    raw_cur = cur.get("raw_keys", {})

    for device_id, keys in raw_cur.items():
        if (
            allowed_device_id is not None
            and allowed_device_id != device_id
        ):
            continue

        old_keys = raw_prev.get(device_id, set())
        newly_pressed = sorted(set(keys) - set(old_keys))
        if newly_pressed:
            return f"rawkbd:{device_id}:key{newly_pressed[0]}"

    allowed_gamepads = _allowed_gamepad_indexes(allowed_device_id)

    for device_index, current_device in cur.get("joy", {}).items():
        if (
            allowed_gamepads is not None
            and device_index not in allowed_gamepads
        ):
            continue

        previous_device = prev.get("joy", {}).get(device_index)
        if previous_device is None:
            continue

        for button, value in enumerate(current_device["buttons"]):
            old_value = (
                previous_device["buttons"][button]
                if button < len(previous_device["buttons"])
                else 0
            )
            if value and not old_value:
                return f"joy{device_index}:btn{button}"

        for axis, value in enumerate(current_device["axes"]):
            old_value = (
                previous_device["axes"][axis]
                if axis < len(previous_device["axes"])
                else 0.0
            )
            if value > 0.6 and old_value <= 0.3:
                return f"joy{device_index}:axis{axis}:+"
            if value < -0.6 and old_value >= -0.3:
                return f"joy{device_index}:axis{axis}:-"

        for hat, (horizontal, vertical) in enumerate(
            current_device["hats"]
        ):
            old_horizontal, old_vertical = (
                previous_device["hats"][hat]
                if hat < len(previous_device["hats"])
                else (0, 0)
            )
            if vertical == 1 and old_vertical != 1:
                return f"joy{device_index}:hat{hat}:up"
            if vertical == -1 and old_vertical != -1:
                return f"joy{device_index}:hat{hat}:down"
            if horizontal == -1 and old_horizontal != -1:
                return f"joy{device_index}:hat{hat}:left"
            if horizontal == 1 and old_horizontal != 1:
                return f"joy{device_index}:hat{hat}:right"

    return None

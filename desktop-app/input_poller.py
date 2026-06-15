"""
input_poller.py - reads all connected joysticks/gamepads via pygame (SDL2),
with NO pygame window. The Qt GUI owns the screen; pygame only owns the pads.

Two SDL tricks make this work:
  - dummy video driver: pygame initializes without opening a window
  - JOYSTICK_ALLOW_BACKGROUND_EVENTS: pads keep reporting even when the
    GUI window is not focused (keyboard still needs focus - Qt handles keys)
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
        """Call at startup and when the user clicks Rescan devices."""
        pygame.joystick.quit()
        pygame.joystick.init()
        self.sticks = {}
        for i in range(pygame.joystick.get_count()):
            js = pygame.joystick.Joystick(i)
            js.init()
            self.sticks[i] = js

    def device_names(self):
        return {i: js.get_name() for i, js in self.sticks.items()}

    def snapshot(self):
        """One frame of all inputs. Keyboard keys are merged in by the GUI."""
        pygame.event.pump()
        snap = {"keys": set(), "joy": {}}
        for i, js in self.sticks.items():
            snap["joy"][i] = {
                "buttons": [js.get_button(n) for n in range(js.get_numbuttons())],
                "axes":    [js.get_axis(n) for n in range(js.get_numaxes())],
                "hats":    [js.get_hat(n) for n in range(js.get_numhats())],
            }
        return snap


def detect_new_input(prev, cur):
    """Compare two snapshots; return the source string of the first NEW
    activation, or None. Used by the GUI's click-to-bind capture mode."""
    for d, cd in cur["joy"].items():
        pd = prev["joy"].get(d)
        if pd is None:
            continue
        for n, v in enumerate(cd["buttons"]):
            if v and n < len(pd["buttons"]) and not pd["buttons"][n]:
                return f"joy{d}:btn{n}"
        for n, v in enumerate(cd["axes"]):
            old = pd["axes"][n] if n < len(pd["axes"]) else 0.0
            if v > 0.6 and old <= 0.3:
                return f"joy{d}:axis{n}:+"
            if v < -0.6 and old >= -0.3:
                return f"joy{d}:axis{n}:-"
        for n, (hx, hy) in enumerate(cd["hats"]):
            ox, oy = pd["hats"][n] if n < len(pd["hats"]) else (0, 0)
            if hy == 1 and oy != 1:   return f"joy{d}:hat{n}:up"
            if hy == -1 and oy != -1: return f"joy{d}:hat{n}:down"
            if hx == -1 and ox != -1: return f"joy{d}:hat{n}:left"
            if hx == 1 and ox != 1:   return f"joy{d}:hat{n}:right"
    return None

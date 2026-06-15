"""
keyboard_sender.py - reads the keyboard via pygame, builds an N64 controller
state, and streams it to the bridge Pico at 60 Hz.

Run:   py -3.13 keyboard_sender.py COM29     (use your Pico's COM number)

IMPORTANT: the small pygame window MUST have focus (click on it),
otherwise key presses go to whatever other window is active.

Default mapping (edit MAPPING below freely):
  Space      -> A            Left Shift -> B
  E          -> Z            Enter      -> Start
  Arrow keys -> D-pad        W/A/S/D    -> analog stick (+/-81 clamp)
  1 / 2      -> L / R        I/K/J/L    -> C-Up / C-Down / C-Left / C-Right

N64 state bit layout (dev plan Part A.4.4):
  byte0: A  B  Z  Start  D-Up  D-Down  D-Left  D-Right   (A = bit7)
  byte1: Rst 0  L  R     C-Up  C-Down  C-Left  C-Right
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import time
import pygame
from n64_link import N64Link

STICK_MAX = 81   # real N64 stick range; do not send +/-127

# (pygame key, byte_index, bit_mask)
MAPPING = [
    (pygame.K_SPACE,  0, 0x80),  # A
    (pygame.K_LSHIFT, 0, 0x40),  # B
    (pygame.K_e,      0, 0x20),  # Z
    (pygame.K_RETURN, 0, 0x10),  # Start
    (pygame.K_UP,     0, 0x08),  # D-Up
    (pygame.K_DOWN,   0, 0x04),  # D-Down
    (pygame.K_LEFT,   0, 0x02),  # D-Left
    (pygame.K_RIGHT,  0, 0x01),  # D-Right
    (pygame.K_1,      1, 0x20),  # L
    (pygame.K_2,      1, 0x10),  # R
    (pygame.K_i,      1, 0x08),  # C-Up
    (pygame.K_k,      1, 0x04),  # C-Down
    (pygame.K_j,      1, 0x02),  # C-Left
    (pygame.K_l,      1, 0x01),  # C-Right
]


def main():
    if len(sys.argv) < 2:
        print("Usage: py -3.13 keyboard_sender.py COMxx")
        sys.exit(1)

    link = N64Link(sys.argv[1])
    pygame.init()
    pygame.display.set_mode((420, 120))
    pygame.display.set_caption("N64 keyboard sender - keep this window focused")
    clock = pygame.time.Clock()
    last_line = ""

    while True:
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                pygame.quit()
                return

        keys = pygame.key.get_pressed()

        state = [0, 0]
        for key, idx, mask in MAPPING:
            if keys[key]:
                state[idx] |= mask

        x = (STICK_MAX if keys[pygame.K_d] else 0) - (STICK_MAX if keys[pygame.K_a] else 0)
        y = (STICK_MAX if keys[pygame.K_w] else 0) - (STICK_MAX if keys[pygame.K_s] else 0)

        link.send_state(0, state[0], state[1], x, y)   # port 0 for now

        line = f"b1={state[0]:08b} b2={state[1]:08b} x={x:+4d} y={y:+4d}"
        if line != last_line:
            print(line)
            last_line = line

        dbg = link.read_debug()
        if dbg:
            print("[pico]", dbg.strip())

        clock.tick(60)   # 60 packets per second


if __name__ == "__main__":
    main()

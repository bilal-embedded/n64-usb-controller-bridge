# N64 USB Controller Bridge

Final N64 bridge release for using a Windows PC keyboard or USB game controller as up to four physical Nintendo 64 controllers on real N64 Joybus controller ports.

The desktop app handles device discovery, input mapping, profiles, GUI workflow, and Controller Pak file persistence. The Raspberry Pi Pico firmware acts as the low-latency Joybus bridge and responds to the N64 console with controller identity, polling, and Controller Pak read/write replies.

This repository is for the **N64 bridge only**. GameCube bridge work will live in a separate repository.

---

## Release Status

- Default branch: `main`
- Current release target: `N64 Final M1`
- Desktop tests: `76 passed`
- Final package name: `N64_USB_Controller_Bridge_Final_M1_YYYYMMDD.zip`
- Credits:
  - Idea: `N4t3_D4wgGamer`
  - Created by: `ChipVista`

### Included in the N64 final package

```text
N64_USB_Controller_Bridge_Final_M1_YYYYMMDD/
|-- N64_USB_Controller_Bridge.exe
|-- Firmware/
|   `-- bridge_test.uf2
|-- ControllerPak/
|   |-- Port1_Empty.mpk
|   |-- Port2_Empty.mpk
|   |-- Port3_Empty.mpk
|   `-- Port4_Empty.mpk
|-- README_TEST_STEPS.txt
|-- LIMITATIONS.txt
|-- CREDITS.txt
|-- VERSION.txt
`-- SIGN_OFF_CHECKLIST.txt
```

---

## What This Project Does

```text
Keyboard / USB controller
        |
        v
Windows desktop GUI
        |
        v
USB serial binary protocol
        |
        v
Raspberry Pi Pico bridge
        |
        v
Real N64 controller port(s)
```

The PC owns all user-facing logic: keyboard/gamepad detection, per-port mapping, profiles, Controller Pak file loading/saving, and GUI workflow.

The Pico stays simple and timing-focused: it receives the latest input state from the PC, answers N64 Joybus commands, stores virtual Controller Pak RAM, and returns Controller Pak read/write responses to the console.

---

## Implemented Features

### Desktop GUI

- Four N64 port cards
- Per-port enable/disable
- Per-port settings window
- Keyboard input support
- USB game-controller input support
- Windows Raw Input support for multiple physical keyboards
- Multiple bindings per N64 control
- Per-control clear/unbind
- Save/load mapping profiles
- Live N64 state display
- COM-port connection and HELLO handshake
- Heartbeat/status display
- Controller Pak browse/load/save workflow
- GUI credits for `N4t3_D4wgGamer` and `ChipVista`

### Pico Firmware

- Four physical N64 Joybus data lines
- Controller identify/reset response
- Controller polling response
- Host watchdog / safe disconnect behavior
- Binary USB protocol with COBS + CRC16
- Controller Pak mount/upload support
- Controller Pak read support
- Controller Pak write support
- Dirty chunk tracking
- Save-back support from Pico RAM to desktop `.mpk` file
- Controller Pak accessory identity sequence:
  - `05 00 02` = controller present, no Pak
  - `05 00 03` = newly inserted / changed Pak
  - `05 00 01` = Pak present normally

### Validation Tools

- Fake-console Pico harness
- Controller Pak upload/readback tests
- Controller Pak dirty-save tests
- Controller Pak identity-mode tests
- DSView capture evidence
- Desktop automated test suite

---

## Supported N64 Joybus Commands

| Command | Meaning | Response |
|---|---|---|
| `0x00` | Identify/status | `05 00 02`, `05 00 03`, or `05 00 01` depending on Pak state |
| `0xFF` | Reset/identify | Same identity/status behavior |
| `0x01` | Poll controller | Latest 4-byte N64 controller state |
| `0x02` | Controller Pak read | 32 data bytes + CRC |
| `0x03` | Controller Pak write | CRC ACK + dirty tracking |

---

## Controller Pak Files

A `.mpk` file is a 32 KB virtual N64 Controller Pak image. It does not contain a game ROM. It only stores small game-save data written by games.

### Data flow

```text
Load to Pico:
PC .mpk file -> Pico RAM

Game saves:
N64 game -> Joybus write command -> Pico RAM

Save from Pico:
Pico RAM -> PC .mpk file
```

The important rule is:

> After saving inside the N64 game, click **Save from Pico** before closing the GUI, unplugging the Pico, or resetting the Pico.

If you do not click **Save from Pico**, the latest in-game save may remain only in Pico RAM and may be lost.

### Recommended `.mpk` usage

- Use one `.mpk` file per N64 port.
- Do not mount the same `.mpk` file on multiple ports at the same time.
- Keep backups of important saves.
- Use separate `.mpk` files per game/profile when possible.

Example:

```text
Port1_MarioKart.mpk
Port1_GoldenEye.mpk
Port2_Player2.mpk
```

### First-use format / repair prompts

Some games may ask to repair, restore, or format a fresh Controller Pak image on first use. If this happens, allow the game to format/repair it, then click **Save from Pico** so the updated formatted state is written back into the `.mpk` file.

---

## Basic Client Usage

### Basic controller mode

1. Flash `Firmware/bridge_test.uf2` to the Pico.
2. Connect the bridge hardware to the N64 controller port(s).
3. Connect the Pico to the Windows PC by USB.
4. Run `N64_USB_Controller_Bridge.exe`.
5. Select the bridge COM port and click **Connect**.
6. Enable the required N64 port.
7. Open that port's settings window.
8. Select a keyboard or USB controller.
9. Bind controls or load a profile.
10. Start the N64 game and play.

### Controller Pak mode

1. Keep the N64 console **OFF**.
2. Run `N64_USB_Controller_Bridge.exe`.
3. Connect to the Pico.
4. Enable the required N64 port.
5. Open that port's settings window.
6. Browse/select the matching `.mpk` file.
7. Click **Load to Pico**.
8. Wait for the GUI to show mounted/uploaded status.
9. Power ON or reset the N64 console.
10. Start a Controller Pak-supporting game.
11. If the game asks to repair/format the Pak, allow it.
12. Save normally inside the game.
13. Click **Save from Pico** in the GUI.
14. Reuse the same `.mpk` file in the next session to continue the save.

---

## N64 Controller State Format

The `0x01` poll response is four bytes:

```text
Byte 0: A, B, Z, Start, D-Up, D-Down, D-Left, D-Right
Byte 1: Reset, unused, L, R, C-Up, C-Down, C-Left, C-Right
Byte 2: Stick X, signed 8-bit
Byte 3: Stick Y, signed 8-bit
```

Common examples:

```text
00 00 00 00  neutral
80 00 00 00  A
40 00 00 00  B
20 00 00 00  Z
10 00 00 00  Start
00 20 00 00  L
00 10 00 00  R
00 00 50 00  Stick X = +80
00 00 B0 00  Stick X = -80
```

The desktop app clamps analog stick values to approximately:

```text
-80 through +80
```

---

## Hardware Wiring

Current four-port N64 bridge wiring:

| N64 port | Pico GPIO | Pico physical pin | Pull-up |
|---|---:|---:|---|
| Port 1 | GP15 | Pin 20 | 1 kOhm to Pico 3V3_OUT |
| Port 2 | GP14 | Pin 19 | 1 kOhm to Pico 3V3_OUT |
| Port 3 | GP13 | Pin 17 | 1 kOhm to Pico 3V3_OUT |
| Port 4 | GP12 | Pin 16 | 1 kOhm to Pico 3V3_OUT |

For each N64 extension cable:

- Connect N64 cable GND to Pico GND.
- Connect N64 data line to the matching Pico GPIO.
- Leave the N64 cable 3.3 V wire disconnected.
- Add a separate 1 kOhm pull-up from the data line to Pico 3V3_OUT.

---

## USB Protocol Summary

The desktop app and Pico communicate over a binary USB serial protocol.

Each raw frame contains:

```text
12-byte header
payload
2-byte CRC16-CCITT-FALSE
```

The raw frame is COBS-encoded and terminated with `0x00`.

Implemented message types:

| Message | Value | Direction | Purpose |
|---|---:|---|---|
| `HELLO` | `0x01` | Desktop -> Pico | Start handshake |
| `HEARTBEAT` | `0x02` | Desktop -> Pico | Request status |
| `INPUT_STATE` | `0x10` | Desktop -> Pico | Send one port state |
| `PAK_MOUNT` | `0x20` | Desktop -> Pico | Mount/reset virtual Pak RAM |
| `PAK_UPLOAD_CHUNK` | `0x21` | Desktop -> Pico | Upload 32-byte Pak chunk |
| `PAK_DIRTY_REQUEST` | `0x22` | Desktop -> Pico | Request dirty chunks |
| `PAK_DIRTY_CHUNK` | `0x23` | Pico -> Desktop | Return dirty Pak chunk |
| `PAK_FLUSH_ACK` | `0x24` | Desktop -> Pico | Clear dirty flags |
| `ERROR` | `0x7F` | Pico -> Desktop | Protocol error |
| `HELLO_RESP` | `0x81` | Pico -> Desktop | Firmware/capability response |
| `HEARTBEAT_RESP` | `0x82` | Pico -> Desktop | Port status response |

Do not open the bridge COM port in a text terminal while the GUI is connected. Only one program can own the COM port at a time.

---

## Repository Structure

```text
N64 Controller/
|-- Firmware/
|   |-- firmware-bridge/bridge_test/
|   |-- fake_console/
|   `-- testing/
|-- desktop-app/
|   |-- gui_main.py
|   |-- n64_link.py
|   |-- input_poller.py
|   |-- mapping_model.py
|   |-- device_manager.py
|   |-- raw_keyboard_windows.py
|   |-- profiles/
|   |-- tests/
|   `-- utilities/
|-- docs/
|-- tools/
|-- captures/
|-- requirements.txt
|-- pytest.ini
`-- README.md
```

---

## Development Environment

Verified development environment:

```text
Windows 10
Python 3.13.14
PySide6
pygame 2.6.1
pyserial 3.5
pytest
PyInstaller
Pico SDK 2.2.0
```

Install Python dependencies:

```bat
cd /d "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller"
py -3.13 -m pip install -r requirements.txt
```

---

## Run Desktop App from Source

```bat
cd /d "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller\desktop-app"
py -3.13 gui_main.py
```

---

## Build Windows EXE

```bat
cd /d "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller"

.\.venv-release\Scripts\python.exe -m pytest desktop-app\tests -q

rmdir /S /Q "desktop-app\build" 2>nul
rmdir /S /Q "desktop-app\dist" 2>nul
rmdir /S /Q "%LOCALAPPDATA%\N64_USB_Controller_Bridge_build" 2>nul
rmdir /S /Q "%LOCALAPPDATA%\N64_USB_Controller_Bridge_spec" 2>nul

cd /d "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller\desktop-app"

"..\.venv-release\Scripts\python.exe" -m PyInstaller --clean --noconfirm --onefile --windowed --noupx --name "N64_USB_Controller_Bridge" --workpath "%LOCALAPPDATA%\N64_USB_Controller_Bridge_build" --specpath "%LOCALAPPDATA%\N64_USB_Controller_Bridge_spec" --distpath "dist" "gui_main.py"
```

Output:

```text
desktop-app/dist/N64_USB_Controller_Bridge.exe
```

---

## Build / Flash Pico Firmware

Open the firmware project in VS Code:

```bat
code "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller\Firmware\firmware-bridge\bridge_test"
```

Use the Raspberry Pi Pico extension:

```text
Clean Project
Compile Project
Run Project / Flash Project
```

Expected firmware artifact:

```text
Firmware/firmware-bridge/bridge_test/build/bridge_test.uf2
```

When flashing, disconnect any fake-console Pico so the wrong board is not flashed.

---

## Run Tests

Desktop tests:

```bat
cd /d "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller"
py -3.13 -m pytest desktop-app\tests -q
```

Expected current result:

```text
76 passed
```

Whitespace check:

```bat
git diff --check
```

Useful internal Pak bench tools:

```bat
py -3.13 tools\bench_pak_upload_readback.py --bridge COM29 --fake COM30 --port 0
py -3.13 tools\bench_pak_dirty_save.py --bridge COM29 --fake COM30 --port 0
py -3.13 tools\bench_pak_identity_mode.py --bridge COM29 --fake COM30 --port 0
```

Expected Controller Pak identity sequence after Load to Pico:

```text
Before Load to Pico:              05 00 02
First identify after Load to Pico: 05 00 03
Next identify after that:          05 00 01
```

---

## Validation Summary

Validated:

- Four-port N64 bridge architecture
- Real N64 basic controller use
- Desktop keyboard and USB game-controller path
- Multiple keyboard isolation
- Per-port mapping/profile workflow
- Binary protocol framing
- HELLO/HEARTBEAT/ERROR handling
- Host watchdog and safe disconnect behavior
- Fake-console Joybus identity/poll/read/write tests
- Controller Pak upload/readback
- Controller Pak write ACK
- Controller Pak dirty-save flow
- Controller Pak changed-status identity behavior
- No-reconnect Load to Pico workflow
- DSView timing/capture evidence
- Desktop automated test suite: `76 passed`

---

## Known Limitations

- Transfer Pak is not included.
- VRU / Hey You, Pikachu! voice path is not included.
- Audio jack output is not included.
- Full N64 Rumble Pak productization is not included.
- Some fresh `.mpk` files may require first-use repair/format inside the game.
- The user must click **Save from Pico** after in-game saving to persist the updated `.mpk` file.
- Physical keyboard device paths may change after reconnecting keyboards or changing USB ports.
- The fake-console harness is useful for bench validation but is not a replacement for every real N64 game.

---

## Credits

```text
Idea: N4t3_D4wgGamer
Created by: ChipVista
```

---

## License and Distribution

No public license has been defined for this repository.

Treat the source code, firmware, captures, and documentation as project/client material unless the repository owner explicitly adds a license and distribution policy.


# N64 USB Controller Bridge

A desktop-to-Raspberry Pi Pico bridge that lets a Windows PC use a keyboard or USB game controller as up to four physical Nintendo 64 controllers on real Joybus controller lines.

The desktop app owns device discovery, input selection, mappings, profiles, GUI workflow, and Controller Pak file persistence. The Raspberry Pi Pico acts as the low-latency Joybus bridge and answers the N64 console with controller identity, polling, and Controller Pak read/write replies.

---

## Current Release Status

**Release / review branch:**

```text
rc2-pak-save-gui-dev
```

**Recommended GitHub default branch:**

```text
rc2-pak-save-gui-dev
```

**Latest key commits on this branch:**

```text
7022ce3 feat(pak): report controller pak accessory mode
2ab1a91 feat(gui): save controller pak dirty chunks from pico
ac9c716 test(bench): verify controller pak dirty save flow
d66aac5 feat(firmware): support controller pak dirty sync
1a8f1c4 feat(gui): load controller pak image to pico
3654d9d test(bench): verify controller pak upload readback
8ce9668 feat(desktop): add controller pak transport helpers
```

**Current automated desktop test result:**

```text
76 passed
```

**Current validation boundary:**

- Four-port basic controller operation has been validated on real N64 by the client.
- Controller Pak load/save/read/write/dirty-sync has been validated on the bench using the fake-console Pico and GUI/desktop transport tests.
- Real N64 in-game Controller Pak save validation is still recommended before calling Controller Pak fully real-console verified.

---

## Project Goal

The final product allows a desktop PC to control up to four physical Nintendo 64 controller ports using keyboards or USB game controllers.

```text
Keyboard / USB game controller
            |
            v
Desktop mapping application
            |
            v
COBS + CRC16 binary USB protocol
            |
            v
Raspberry Pi Pico bridge
   Core 0: USB/protocol/shared state
   Core 1: timing-critical Joybus service
            |
            v
Physical Nintendo 64 controller port(s)
```

The Pico does not perform input mapping. It only stores the latest state for each N64 port and responds to Joybus console commands with strict timing.

---

## What Is Implemented

### Desktop GUI

- Four N64 port cards
- Per-port enable checkbox
- Per-port settings window
- Keyboard and USB game-controller input support
- Windows Raw Input support for multiple physical keyboards
- Multiple binds per N64 control
- Per-control clear
- Save/load per-port mapping profiles
- Live N64 controller-state display
- Bridge COM-port connection and HELLO handshake
- Heartbeat/status display
- Controller Pak file browse/load/save workflow
- Automatic Controller Pak accessory mode after successful Load to Pico
- Soft reconnect after Controller Pak mode changes so the console/game can re-identify the Pak

### Bridge Pico firmware

- Four physical Joybus output ports
- Basic controller identity and polling
- Host watchdog and safe disconnect behavior
- Binary USB protocol with COBS + CRC16
- HELLO, HEARTBEAT, INPUT_STATE, ERROR responses
- Controller Pak mount/upload support
- Controller Pak read command support
- Controller Pak write command support
- Dirty chunk tracking
- Dirty chunk save-back to desktop
- Controller Pak inserted identity status (`05 00 01`) when a Pak image is mounted and accessory mode is active

### Bench tools

- Fake-console identity/poll/read/write testing
- Controller Pak upload/readback validation
- Controller Pak dirty-save validation
- Controller Pak identity-mode validation

---

## Joybus Commands Supported

| Console command | Meaning | Current response |
|---|---|---|
| `0x00` | Identify/status | `05 00 02` for no Pak, `05 00 01` for Controller Pak inserted |
| `0xFF` | Reset/identify | Same identity/status behavior |
| `0x01` | Poll controller | Latest 4-byte controller state |
| `0x02` | Controller Pak read | 32 data bytes + CRC |
| `0x03` | Controller Pak write | CRC ACK + dirty tracking |

Controller Pak read/write is supported for the virtual `.mpk` memory image loaded from the desktop GUI.

---

## Controller Pak / `.mpk` Files

A `.mpk` file is a virtual N64 Controller Pak memory-card image.

```text
.mpk file size: 32 KB
```

It does **not** contain the game ROM. It only stores small game-save data, such as:

- player progress
- unlocked levels
- high scores
- profile data
- settings
- game-specific save blocks

The game decides what data to write and how to manage the memory card. The GUI and Pico do not interpret game saves; they only move the raw 32 KB memory image between the PC file and the Pico RAM.

### Controller Pak data flow

```text
Load to Pico
PC .mpk file -> Pico RAM

Game saves inside N64 game
N64 console -> Joybus write command -> Pico RAM

Save from Pico
Pico RAM -> PC .mpk file
```

The N64 game writes to the virtual Controller Pak automatically when the player saves inside the game. However, the updated data is first stored in Pico RAM. To make the updated save permanent on the PC, the user must click **Save from Pico** before closing the app, unplugging the Pico, or resetting the Pico.

### Important save warning

If the game saved data but the user closes the GUI, unplugs the Pico, or resets the Pico before clicking **Save from Pico**, the latest in-game save may be lost.

### Overwrite behavior

A `.mpk` file behaves like a real Controller Pak. If a game overwrites a save slot, formats the Pak, or replaces existing save blocks, the `.mpk` file will reflect that after **Save from Pico**.

Recommended practice:

- Use one `.mpk` file per N64 port.
- For important saves, keep backups.
- For safest organization, use separate `.mpk` files per game/profile.

Example:

```text
Port1_MarioKart.mpk
Port1_GoldenEye.mpk
Port2_Player2.mpk
Port3_TestSave.mpk
```

---

## Client Usage

### Basic controller use

1. Connect the Bridge Pico to the PC.
2. Connect the N64 controller output lines to the N64 console.
3. Run `N64_USB_Controller_Bridge.exe`.
4. Select the Bridge COM port and click **Connect**.
5. Enable the required N64 port.
6. Open Port Settings and map the USB controller or keyboard inputs.
7. Start the N64 game and play.

### Controller Pak use

1. Use one `.mpk` file per N64 port.
2. Open the required port's Settings window.
3. Browse/select the matching Controller Pak file:
   - Port 1: `Port1_ControllerPak.mpk`
   - Port 2: `Port2_ControllerPak.mpk`
   - Port 3: `Port3_ControllerPak.mpk`
   - Port 4: `Port4_ControllerPak.mpk`
4. Click **Load to Pico**.
5. The app automatically switches that port to Controller Pak mode and briefly reconnects the port so the console/game can detect the Pak.
6. If the game was already running and does not detect the Pak, reset/restart the game after **Load to Pico**.
7. Save normally inside the game.
8. Before closing the app, unplugging the Pico, or resetting the Pico, click **Save from Pico** so the updated save data is written back to the `.mpk` file.

---

## Release Deliverable Contents

Recommended final release folder:

```text
N64_Bridge_Final/
|
|-- N64_USB_Controller_Bridge.exe
|-- Firmware/
|   `-- bridge_test.uf2
|-- ControllerPakSaves/
|   |-- Port1_ControllerPak.mpk
|   |-- Port2_ControllerPak.mpk
|   |-- Port3_ControllerPak.mpk
|   `-- Port4_ControllerPak.mpk
|-- README.txt
`-- SHA256.txt
```

The four included `.mpk` files should be blank 32 KB Controller Pak images.

Create blank `.mpk` files:

```bat
python -c "from pathlib import Path; d=Path('ControllerPakSaves'); d.mkdir(exist_ok=True); [ (d / f'Port{i}_ControllerPak.mpk').write_bytes(bytes(32768)) for i in range(1,5) ]; print('Created 4 blank Controller Pak files')"
```

---

## N64 Controller State Format

The `0x01` controller reply contains four bytes.

```text
Byte 0: A, B, Z, Start, D-Up, D-Down, D-Left, D-Right
Byte 1: Reset, unused, L, R, C-Up, C-Down, C-Left, C-Right
Byte 2: Stick X, signed 8-bit
Byte 3: Stick Y, signed 8-bit
```

Examples:

```text
00 00 00 00  neutral
80 00 00 00  A
40 00 00 00  B
20 00 00 00  Z
10 00 00 00  Start
08 00 00 00  D-Up
04 00 00 00  D-Down
02 00 00 00  D-Left
01 00 00 00  D-Right
00 20 00 00  L
00 10 00 00  R
00 08 00 00  C-Up
00 04 00 00  C-Down
00 02 00 00  C-Left
00 01 00 00  C-Right
00 00 50 00  Stick X = +80
00 00 B0 00  Stick X = -80
```

The desktop clamps analog axes to:

```text
-80 through +80
```

---

## Joybus Wiring

Current RC2 port wiring:

| N64 port | Bridge Pico GPIO | Pico physical pin | Pull-up |
|---|---:|---:|---|
| Port 1 | GP15 | Pin 20 | 1 kOhm to Pico 3V3_OUT |
| Port 2 | GP14 | Pin 19 | 1 kOhm to Pico 3V3_OUT |
| Port 3 | GP13 | Pin 17 | 1 kOhm to Pico 3V3_OUT |
| Port 4 | GP12 | Pin 16 | 1 kOhm to Pico 3V3_OUT |

For each N64 extension cable:

- Connect GND to Pico GND.
- Connect Data to the matching GPIO.
- Leave the N64 cable 3.3 V wire disconnected.
- Install a separate 1 kOhm pull-up from that Data line to Pico 3V3_OUT.

---

## Binary USB Protocol

All current Bridge communication on the USB serial port is binary.

> Do not open the Bridge COM port in a text terminal while the GUI is connected. Text and binary programs cannot own the same COM port simultaneously.

Each raw frame contains:

```text
12-byte header
payload
2-byte CRC16-CCITT-FALSE
```

The raw frame is COBS-encoded and terminated by `0x00`.

### Implemented message types

| Message | Value | Direction | Current use |
|---|---:|---|---|
| `HELLO` | `0x01` | Desktop -> Pico | Start handshake |
| `HEARTBEAT` | `0x02` | Desktop -> Pico | Request health/status |
| `INPUT_STATE` | `0x10` | Desktop -> Pico | Publish one port state |
| `PAK_MOUNT` | `0x20` | Desktop -> Pico | Mount/reset virtual Pak RAM |
| `PAK_UPLOAD_CHUNK` | `0x21` | Desktop -> Pico | Upload 32-byte Pak chunk |
| `PAK_DIRTY_REQUEST` | `0x22` | Desktop -> Pico | Request dirty chunks |
| `PAK_FLUSH_ACK` | `0x24` | Desktop -> Pico | Clear dirty flags after save |
| `ERROR` | `0x7F` | Pico -> Desktop | Structured protocol error |
| `HELLO_RESP` | `0x81` | Pico -> Desktop | Firmware/capability response |
| `HEARTBEAT_RESP` | `0x82` | Pico -> Desktop | Four port-status bytes |
| `PAK_DIRTY_CHUNK` | `0x23` | Pico -> Desktop | Dirty 32-byte Pak chunk |

### Capability flags

Current Pak branch reports:

```text
Capabilities: 0x00000007
```

Current capability meaning:

```text
bit 0  basic controller identity and polling
bit 1  host watchdog / connection safety
bit 2  Controller Pak support
```

---

## Repository Structure

```text
N64 Controller/
|
|-- Firmware/
|   |-- firmware-bridge/
|   |   `-- bridge_test/
|   |       |-- bridge_test.c
|   |       |-- joybus_cmd_rx.pio
|   |       |-- joybus_reply_console.pio
|   |       |-- CMakeLists.txt
|   |       `-- build/                  local, ignored
|   |
|   |-- fake_console/
|   |   |-- fake_console.c
|   |   |-- joybus_cmd_tx.pio
|   |   |-- joybus_controller_reply.pio
|   |   |-- CMakeLists.txt
|   |   `-- build/                      local, ignored
|   |
|   `-- testing/
|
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
|
|-- captures/
|-- docs/
|-- tools/
|-- datasheets & helping doc/
|-- n64-usb-bridge-spec.docx
|-- requirements.txt
|-- pytest.ini
|-- .gitignore
`-- README.md
```

---

## Environment and Dependencies

Verified environment used during development:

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

## Running the Desktop App from Source

Close any existing GUI instance first:

```bat
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -like '*gui_main.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
```

Start the GUI:

```bat
cd /d "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller\desktop-app"
py -3.13 gui_main.py
```

Connection flow:

1. Click **Rescan COM ports**.
2. Select the Bridge Pico COM port.
3. Click **Connect**.
4. Wait for `Pico link: healthy`.
5. Confirm firmware version, port count, and capabilities.
6. Tick **Enable this port** only for the wired/needed N64 ports.
7. Open the desired N64 Port Settings window.
8. Select an input device.
9. Bind controls or load a profile.
10. For Controller Pak, select `.mpk` file and click **Load to Pico**.

---

## Building the Windows EXE

The release EXE is built as a single Windows executable using PyInstaller.

```bat
cd /d "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller"

call ".venv-release\Scripts\activate.bat"

python -m pytest "desktop-app\tests" -q

cd /d "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller\desktop-app"

set EXE_NAME=N64_USB_Controller_Bridge

rmdir /S /Q "%LOCALAPPDATA%\%EXE_NAME%_build" 2>nul
rmdir /S /Q "%LOCALAPPDATA%\%EXE_NAME%_spec" 2>nul
mkdir "%LOCALAPPDATA%\%EXE_NAME%_build"
mkdir "%LOCALAPPDATA%\%EXE_NAME%_spec"

del /F /Q "dist\%EXE_NAME%.exe" 2>nul

python -m PyInstaller --clean --noconfirm --onefile --windowed --noupx --name "%EXE_NAME%" --workpath "%LOCALAPPDATA%\%EXE_NAME%_build" --specpath "%LOCALAPPDATA%\%EXE_NAME%_spec" --distpath "dist" "gui_main.py"
```

Output:

```text
desktop-app/dist/N64_USB_Controller_Bridge.exe
```

---

## Building and Flashing Bridge Firmware

The project uses Visual Studio Code with the Raspberry Pi Pico extension.

Open:

```bat
code "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller\Firmware\firmware-bridge\bridge_test"
```

In the Pico extension:

```text
Clean Project
Compile Project
Run Project / Flash Project
```

Expected output artifact:

```text
Firmware/firmware-bridge/bridge_test/build/bridge_test.uf2
```

When flashing, disconnect the fake-console Pico to avoid flashing the wrong board.

Command-line build option:

```bat
cd /d "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller"

powershell -NoProfile -Command "$line=Get-Content 'Firmware\firmware-bridge\bridge_test\build\CMakeCache.txt' | Where-Object { $_ -like 'CMAKE_COMMAND:INTERNAL=*' } | Select-Object -First 1; $cmake=$line -replace '^CMAKE_COMMAND:INTERNAL=',''; & $cmake --build 'Firmware\firmware-bridge\bridge_test\build'; exit $LASTEXITCODE"
```

---

## Running Tests

Run all desktop tests:

```bat
cd /d "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller"
py -3.13 -m pytest "desktop-app\tests" -q
```

Expected current result:

```text
76 passed
```

Git whitespace check:

```bat
git diff --check
```

Useful bench validation commands:

```bat
py -3.13 tools\bench_pak_upload_readback.py --bridge COM29 --fake COM30 --port 0
py -3.13 tools\bench_pak_dirty_save.py --bridge COM29 --fake COM30 --port 0
py -3.13 tools\bench_pak_identity_mode.py --bridge COM29 --fake COM30 --port 0
```

Expected Pak identity result:

```text
PASS: identity reports Controller Pak inserted: 05 00 01
```

---

## Bench Validation Completed

The following have been validated:

- COBS framing
- CRC16-CCITT-FALSE
- Binary HELLO handshake
- Binary heartbeat response
- Structured binary ERROR parsing
- Four-port availability through `HELLO_RESP.port_count = 4`
- Desktop keyboard mapping
- USB game-controller software path
- Multiple physical-keyboard isolation
- Multiple binds per N64 control
- Per-control Clear
- Space-key GUI protection
- Host watchdog
- Safe GUI disconnect
- Reactive Joybus identity response
- Reactive Joybus polling response
- Individual Port 1 bench validation on GP15
- Individual Port 2 bench validation on GP14
- Individual Port 3 bench validation on GP13
- Individual Port 4 bench validation on GP12
- Strict two-port fake-console regression for Port 1 + Port 2
- Strict two-port fake-console regression for Port 3 + Port 4
- GUI update throughput test at approximately 950-1000 `INPUT_STATE` packets/s total with errors = 0
- Controller Pak image upload to Pico RAM
- Controller Pak readback from fake-console
- Controller Pak write ACK
- Controller Pak dirty chunk collection
- Controller Pak save-back from Pico to `.mpk`
- Controller Pak inserted identity `05 00 01` after Load to Pico and soft reconnect
- Automated desktop test suite: **76 passed**

---

## Current Known Limitations

- Real N64 in-game Controller Pak save validation is still recommended.
- Rumble Pak runtime support is not implemented.
- Transfer Pak runtime support is not implemented.
- Full four-port simultaneous bench validation may require additional hardware setup.
- Physical keyboard device paths may change after reconnecting keyboards or changing USB ports.
- The fake console is a strong bench harness but not a perfect replacement for every real N64 game.
- The project is still an engineering release, not a polished commercial installer.

---

## Next Steps

1. Package final deliverable:
   - `N64_USB_Controller_Bridge.exe`
   - `Firmware/bridge_test.uf2`
   - four blank Controller Pak `.mpk` files
   - `README.txt`
   - `SHA256.txt`

2. Perform real N64 in-game Controller Pak validation:
   - Load `.mpk` to Pico.
   - Start/reset a Controller Pak-supported game.
   - Let the game format the Pak if required.
   - Save inside the game.
   - Click **Save from Pico**.
   - Reconnect/reload the same `.mpk`.
   - Confirm saved progress continues.

3. Continue future accessory work:
   - Rumble Pak
   - Transfer Pak

---

## Source of Truth

The authoritative project requirements are defined in:

```text
n64-usb-bridge-spec.docx
```

This README explains the implemented state and development history. If the specification and README disagree about the final target, the specification controls the final target, while this README controls the current implementation status.

---

## License and Distribution

No public license has been defined in the repository at the time of this RC2 Pak GUI release.

Treat the source code, firmware, captures, and documentation as project/client material unless the repository owner explicitly adds a license and distribution policy.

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
abfaa6a fix(controller-pak): keep port connected on pak load
b539156 docs: update README for Controller Pak changed-status validation
b37fb61 docs: add N64 reference assets and updated spec
80c2bf6 fix(firmware): report controller pak changed on first identity
fa5df3b docs: update README for RC2 Pak release
7022ce3 feat(pak): report controller pak accessory mode
2ab1a91 feat(gui): save controller pak dirty chunks from pico
ac9c716 test(bench): verify controller pak dirty save flow
d66aac5 feat(firmware): support controller pak dirty sync
1a8f1c4 feat(gui): load controller pak image to pico
```

**Current automated desktop test result:**

```text
76 passed
```

**Current validation boundary:**

- Four-port basic controller operation has been validated on real N64 by the client.
- Controller Pak / Memory Pak load, read, write, dirty tracking, and save-back are bench-validated using the fake-console Pico, GUI/desktop transport tests, and DSView captures.
- Latest Controller Pak keep-connected Load to Pico flow is bench-validated:
  - `05 00 02` before Load to Pico = controller present, no Pak.
  - `05 00 03` first identify after Load to Pico = newly inserted / changed Controller Pak.
  - `05 00 01` later identify = Controller Pak present normally.
  - `disconnects=0 reconnects=0` during the clean AUTO-OFF fake-console validation.
- Formatted empty Controller Pak image readback is bench-validated with page-0 data `81 01 02 ... 1F` and CRC `B8`.
- Multi-address Controller Pak read/write/readback is bench-validated using the block-pattern test image.
- Real N64 in-game Controller Pak save validation is still required before calling Controller Pak fully real-console verified.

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
- No-reconnect Controller Pak Load to Pico flow: the controller port stays enabled and the N64/game should be powered on or reset after the Pak is loaded
- Save from Pico flow for writing updated dirty chunks back to the selected `.mpk` file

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
- Controller Pak changed/newly-inserted identity status (`05 00 03`) once after a Pak image is mounted
- Controller Pak normal inserted identity status (`05 00 01`) after the changed status has been consumed

### Bench tools

- Fake-console identity/poll/read/write testing
- Controller Pak upload/readback validation
- Controller Pak dirty-save validation
- Controller Pak identity-mode validation
- Manual miniterm validation with AUTO OFF for clean identify/read tests
- Formatted empty Controller Pak readback validation with CRC `B8`
- Block-pattern multi-address Controller Pak read/write/readback validation
- Non-zero A0..BF Controller Pak readback validation
- DSView capture validation for Controller Pak read waveform/timing

---

## Joybus Commands Supported

| Console command | Meaning | Current response |
|---|---|---|
| `0x00` | Identify/status | `05 00 02` for no Pak, `05 00 03` once after a newly mounted Pak, then `05 00 01` for Pak present normally |
| `0xFF` | Reset/identify | Same identity/status behavior |
| `0x01` | Poll controller | Latest 4-byte controller state |
| `0x02` | Controller Pak read | 32 data bytes + CRC |
| `0x03` | Controller Pak write | CRC ACK + dirty tracking |

Controller Pak read/write is supported for the virtual `.mpk` memory image loaded from the desktop GUI.

The latest Pak identity behavior keeps the controller port connected and uses the normal accessory-status sequence. The N64/game should be powered on or reset after Load to Pico so it can identify the Pak cleanly:

```text
Before Load to Pico:              05 00 02
First identify after Load to Pico: 05 00 03
Next identify after that:          05 00 01
```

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

### First-use format / repair behavior

A fresh formatted-empty virtual Controller Pak may still appear to some games as corrupt, unreadable, or needing restore/format on first use. This can be normal for a new test memory-card image. If the game asks to repair, restore, or format the Controller Pak, allow the game to do it. After the game formats or writes to the Pak, click **Save from Pico** so the formatted state is saved back into the `.mpk` file.

### Important save warning

If the game saved data but the user closes the GUI, unplugs the Pico, or resets the Pico before clicking **Save from Pico**, the latest in-game save may be lost.

### Overwrite behavior

A `.mpk` file behaves like a real Controller Pak. If a game overwrites a save slot, formats the Pak, or replaces existing save blocks, the `.mpk` file will reflect that after **Save from Pico**.

Recommended practice:

- Use one `.mpk` file per N64 port.
- Do not use the same `.mpk` file on multiple ports at the same time.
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

Order matters for the current no-reconnect Controller Pak test build.

1. Flash the latest `bridge_test.uf2` to the Bridge Pico.
2. Keep the N64 console **OFF**.
3. Open `N64_USB_Controller_Bridge.exe`.
4. Select the Bridge COM port and click **Connect**.
5. Enable the required N64 port.
6. Use one `.mpk` file per N64 port.
7. Open the required port's Settings window.
8. Browse/select the matching Controller Pak file:
   - Port 1: `Port1_ControllerPak.mpk`
   - Port 2: `Port2_ControllerPak.mpk`
   - Port 3: `Port3_ControllerPak.mpk`
   - Port 4: `Port4_ControllerPak.mpk`
9. Click **Load to Pico**.
10. Wait until the GUI shows that the Pak is mounted/uploaded to Pico RAM.
11. Now power ON the N64 console and test Controller Pak detection/save access in the game.
12. On first use, the game may say the Controller Pak is corrupt, unreadable, or needs to be restored/formatted. This is normal for a fresh virtual Controller Pak file. Allow the game to repair/format/restore the Pak.
13. Save normally inside the game.
14. Before closing the app, unplugging the Pico, or resetting the Pico, click **Save from Pico** so the updated save data is written back to the `.mpk` file.
15. On the next session, use the same `.mpk` file again.

Important:

- Load the Controller Pak to Pico before turning ON the N64 console or starting the game.
- If the N64 console/game is already running, turn it OFF first, load the Pak to Pico, then power ON the console again.
- The GUI no longer briefly disconnects/reconnects the controller port after Load to Pico.

### If the game still reports unable to read

If an N64 game still reports that the Controller Pak cannot be read after allowing repair/format, collect:

- Holding START while powering ON the N64 with the Pak loaded: does the Controller Pak manager open, or does the game load as if no Pak is present?
- Exact point where the error appears: before repair/format, during repair/format, or after repair/format.
- Photo/screenshot of the exact in-game error text.
- Photo/screenshot of the in-game Controller Pak manager screen.
- GUI screenshot after **Load to Pico** showing connection state, enabled port, selected `.mpk`, and Pak/mounted status.
- Result from another Controller Pak-supported game, if available, to separate a Mario Kart-specific issue from a general Pak read issue.

---

## Release Deliverable Contents

Recommended current test release folder:

```text
N64_Bridge_Pak_NoReconnect_v6/
|
|-- N64_USB_Controller_Bridge.exe
|-- Firmware/
|   `-- bridge_test.uf2
|-- ControllerPakSaves/
|   |-- Port1_ControllerPak.mpk
|   |-- Port2_ControllerPak.mpk
|   |-- Port3_ControllerPak.mpk
|   `-- Port4_ControllerPak.mpk
`-- README_TEST_STEPS.txt
```

The four included `.mpk` files should be formatted-empty 32 KB Controller Pak images, not all-zero blank files.

Current formatted-empty `.mpk` SHA256 used for each included test file:

```text
22dd08b9bbff52a4139fb09b578057b742dc8b1557abe9a9550ba1f88b5a3a07
```

`SHA256.txt` is optional for internal verification and is not required in the client-facing ZIP.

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
10. For Controller Pak testing, keep the N64 OFF, select the `.mpk` file, click **Load to Pico**, wait for mounted/uploaded status, then power ON/reset the N64.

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

Expected Pak identity sequence after Load to Pico:

```text
Before Load to Pico:              05 00 02
First identify after Load to Pico: 05 00 03
Next identify after that:          05 00 01
```

Clean manual no-reconnect validation through fake-console/miniterm:

```bat
py -3.13 -m serial.tools.miniterm COM30 115200
```

Recommended clean test sequence:

```text
a    -> AUTO OFF
i    -> expect 05 00 02 before Load to Pico
Load formatted .mpk from GUI while AUTO is OFF
i    -> expect 05 00 03
i    -> expect 05 00 01
r    -> expect formatted page-0 data and CRC B8
```

Expected clean result must keep:

```text
disconnects=0 reconnects=0
```

Manual non-zero Pak readback test file:

```bat
python -c "from pathlib import Path; d=bytearray(32768); d[:32]=bytes(range(0xA0,0xC0)); p=Path('ControllerPakSaves')/'Port1_A0BF_Test.mpk'; p.parent.mkdir(exist_ok=True); p.write_bytes(d); print(p.resolve())"
```

Expected manual Pak read result through fake-console/miniterm after loading `Port1_A0BF_Test.mpk`:

```text
PAK READ DATA: A0 A1 A2 A3 A4 A5 A6 A7 A8 A9 AA AB AC AD AE AF B0 B1 B2 B3 B4 B5 B6 B7 B8 B9 BA BB BC BD BE BF
PAK READ CRC: A5
```

The A0..BF test file is for internal bench validation only. Do not include it in the normal client release package unless specifically requested for debugging.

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
- Controller Pak changed/newly-inserted identity `05 00 03` after Load to Pico
- Controller Pak normal inserted identity `05 00 01` after the changed status is consumed
- No-reconnect GUI Load to Pico bench validation with `disconnects=0 reconnects=0`
- Formatted empty Controller Pak readback using `81 01 02 ... 1F`
- Correct Controller Pak read CRC `B8` for the formatted empty image page 0
- Block-pattern multi-address Controller Pak read validation
- Block-pattern multi-address Controller Pak write/readback validation
- Non-zero Controller Pak readback using `A0 A1 ... BF`
- Correct Controller Pak read CRC `A5` for the A0..BF test pattern
- DSView waveform/timing capture for the Pak read transaction (`0x02 00 00` -> 32 data bytes + CRC)
- Automated desktop test suite: **76 passed**

---

## Current Known Limitations

- Real N64 in-game Controller Pak save validation is still required before calling Pak support fully real-console verified.
- Fresh formatted-empty `.mpk` files may still need in-game repair/format on first use depending on the game.
- Rumble Pak runtime support is not implemented.
- Transfer Pak runtime support is not implemented.
- Full four-port simultaneous bench validation may require additional hardware setup.
- Physical keyboard device paths may change after reconnecting keyboards or changing USB ports.
- The fake console is a strong bench harness but not a perfect replacement for every real N64 game.
- The project is still an engineering release, not a polished commercial installer.

---

## Next Steps

1. Send the current client test package:
   - `N64_USB_Controller_Bridge.exe`
   - `Firmware/bridge_test.uf2`
   - four formatted-empty Controller Pak `.mpk` files
   - `README_TEST_STEPS.txt`

2. Client test instructions:
   - Keep the N64 console OFF.
   - Flash latest `bridge_test.uf2`.
   - Open the updated GUI.
   - Select Bridge COM, connect, enable the required port.
   - Select the matching `.mpk` file and click **Load to Pico**.
   - Wait for mounted/uploaded status.
   - Power ON the N64 console and test Controller Pak detection/save access.
   - Allow first-use repair/format if the game asks.
   - Save in-game.
   - Click **Save from Pico** before closing, unplugging, or resetting.

3. If client still sees an issue, collect:
   - Whether holding START while powering ON opens the Controller Pak manager.
   - Exact game error wording/photo.
   - GUI screenshot after Load to Pico.
   - Whether another Controller Pak-compatible game behaves the same.

4. Perform real N64 in-game Controller Pak validation:
   - Load `.mpk` to Pico while N64 is OFF.
   - Start a Controller Pak-supported game.
   - Let the game format the Pak if required.
   - Save inside the game.
   - Click **Save from Pico**.
   - Reconnect/reload the same `.mpk`.
   - Confirm saved progress continues.

5. Continue future accessory work:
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

No public license has been defined in the repository at the time of this Controller Pak no-reconnect test release.

Treat the source code, firmware, captures, and documentation as project/client material unless the repository owner explicitly adds a license and distribution policy.

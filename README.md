# N64 USB Controller Bridge

A desktop-to-Raspberry Pi Pico system that converts keyboard or USB game-controller input into Nintendo 64 controller responses on real Joybus controller lines.

The project is designed so that the desktop application owns input discovery, input-device selection, mappings, profiles, GUI controls, and client-side workflow, while the Raspberry Pi Pico acts as a low-latency bridge between the desktop and the Nintendo 64 console.

> **Current release status:** RC2 four-port firmware + updated four-port GUI build.
>
> **Current review/default branch candidate:**
>
> ```text
> rc2-current-review
> ```
>
> This branch currently contains the latest firmware checkpoint and the latest GUI update commit.
>
> Latest key commits:
>
> ```text
> ed64878  test(gui): add 250hz update mode and port controls
> 6e42546  fix(firmware): harden joybus tx recovery
> 4ae71bd  test(bench): tighten fake console reply timeout
> 67e442c  feat(firmware): make joybus service non-blocking
> 9854603  test(bench): add port regression harness
> ```
>
> **Client GUI build produced from this branch:**
>
> ```text
> N64_USB_Controller_Bridge.exe
> SHA256: af5f123156899ce3c246b23bea0e6f823938dde4d567cc172ab7c533e0e0b322
> ```
>
> **Current validation boundary:** the four physical Joybus ports have been individually bench validated, and strict two-port fake-console regression tests have passed for Port 1 + Port 2 and Port 3 + Port 4. Full four-port simultaneous bench validation and real Nintendo 64 validation are still pending.
>
> Controller Pak, Rumble Pak, and Transfer Pak runtime behavior are still deferred.

---

## 1. Project Goal

The final product will allow a desktop PC to control up to four physical Nintendo 64 controller ports using keyboards or USB game controllers.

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
   Core 0: USB and shared state
   Core 1: timing-critical Joybus service
            |
            v
Physical Nintendo 64 controller port(s)
```

The desktop application performs all mapping logic. The Pico does not decide which PC button means N64 A, B, Z, D-Pad, C-buttons, or analog-stick movement. It only stores the latest state for each N64 port and answers console commands with strict Joybus timing.

---

## 2. Current Project Snapshot

### Current working / review branch

```text
rc2-current-review
```

This is the current clean review/default branch for supervisor review. It was created from the latest integrated RC2 GUI/firmware work and tracks origin/rc2-current-review.

It includes:

- Latest hardened non-blocking firmware checkpoint
- Strict fake-console timing/regression updates
- Updated GUI with 250 Hz desktop update test mode
- Per-port enable checkboxes on the main GUI
- All ports disabled by default on startup
- Clean app title: `N64 USB Controller Bridge`
- Status-bar branding: `Developed by ChipVista`
- Packaged Windows EXE build named `N64_USB_Controller_Bridge.exe`

### Current proven scope

- Four physical Joybus data lines are implemented in firmware
- Firmware reports `port_count = 4`
- Port 1 individually bench validated on Bridge GPIO15
- Port 2 individually bench validated on Bridge GPIO14
- Port 3 individually bench validated on Bridge GPIO13
- Port 4 individually bench validated on Bridge GPIO12
- Strict two-port fake-console regression passed for Port 1 + Port 2
- Strict two-port fake-console regression passed for Port 3 + Port 4
- Reactive Joybus identity/reset response
- Reactive Joybus controller polling response
- Non-blocking Joybus service candidate implemented
- TX recovery hardening added
- Core 0 / Core 1 firmware split
- Core 1 scans all four Joybus port runtimes
- Desktop keyboard mapping
- Independent physical-keyboard selection on Windows Raw Input
- USB game-controller support in software through pygame/SDL
- Four-port desktop interface enabled by firmware `HELLO_RESP.port_count`
- Binary desktop-to-Pico and Pico-to-desktop protocol
- Binary HELLO handshake and capability discovery
- Binary heartbeat health reporting
- Structured binary ERROR responses
- Host watchdog and safe disconnect behavior
- Response-aware second-Pico fake console
- Individual-port fake-console validation for identity and polling
- Strict two-port fake-console regression harness
- Logic-analyzer waveform validation from earlier one-port timing work
- Automated Python desktop test suite: **71 tests passed**
- Windows client EXE generated with PyInstaller

### Not yet complete

- Full four-port simultaneous bench validation
- Real Nintendo 64 console validation for RC2
- Controller Pak read/write support
- Rumble Pak support
- Transfer Pak support
- Controller Pak / Transfer Pak mounted save-folder behavior
- Final polished installer

---

## 3. Honest Completion Boundary

The following statement is supported by current evidence:

```text
The desktop application, binary USB protocol, dual-core bridge firmware,
reactive Joybus identity/poll responses, physical-keyboard isolation,
host-disconnect safety, individual validation of all four physical Joybus
data lines, and strict two-port fake-console regression for port pairs
1+2 and 3+4 are working.
```

The following statement is not yet supported:

```text
The bridge has been accepted by a real Nintendo 64 console, or all four
ports have been proven under full simultaneous four-port real-console load.
```

The fake console is a strong engineering test harness, but it is still a simulator created inside this project. A real N64 remains the final referee for console detection, game-specific polling behavior, connector wiring, signal integrity, and timing tolerance.

---

## 4. System Architecture

### 4.1 Desktop application

The desktop application is responsible for:

- Detecting serial COM ports
- Performing the binary HELLO handshake
- Reading firmware version, port count, and capability flags
- Enumerating physical keyboards with Windows Raw Input
- Enumerating USB game controllers through pygame/SDL
- Assigning one input device to each N64 port
- Binding one or more physical controls to each N64 control
- Creating the four-byte N64 controller state
- Sending one `INPUT_STATE` packet per supported port
- Sending periodic `HEARTBEAT` requests
- Parsing `HELLO_RESP`, `HEARTBEAT_RESP`, and `ERROR`
- Saving and loading per-port JSON profiles
- Displaying live port state and Pico health

Main desktop files:

```text
desktop-app/
|-- gui_main.py
|-- n64_link.py
|-- input_poller.py
|-- mapping_model.py
|-- device_manager.py
|-- raw_keyboard_windows.py
|-- profiles/
|-- tests/
`-- utilities/
```

### 4.2 Bridge Pico - Core 0

Core 0 owns non-real-time work:

- USB CDC receive and transmit
- COBS decoding and encoding
- CRC16 validation
- Protocol header validation
- HELLO handling
- HEARTBEAT handling
- ERROR generation
- `INPUT_STATE` validation
- Shared controller-state publication
- Host watchdog
- Desktop connection health

Core 0 must never directly perform timing-critical Joybus reply work.

### 4.3 Bridge Pico - Core 1

Core 1 owns timing-critical Joybus work:

- Bare polling of the console-command PIO receive FIFO
- Decoding `0x00`, `0xFF`, and `0x01`
- Reading the latest shared controller state
- Starting the correct controller reply
- Tracking per-port TX state
- Re-arming console-command reception
- Updating low-overhead counters only

Core 1 does not perform:

- USB processing
- COBS processing
- CRC processing
- `printf`
- Heap allocation
- Desktop mapping
- GUI work

For the current firmware, Core 1 interrupts are disabled and Core 1 is given higher RP2040 bus priority.

### 4.4 Shared state

The bridge stores per-port state using aligned 32-bit words.

```text
meta_word
poll_word
```

`poll_word` contains the four bytes returned to an N64 `0x01` poll:

```text
bits 31..24  buttons byte 0
bits 23..16  buttons byte 1
bits 15..8   stick X
bits 7..0    stick Y
```

---

## 5. Four-Port Joybus Architecture

RC2 uses two PIO state machines per physical N64 port:

```text
One PIO state machine receives console commands.
One PIO state machine sends controller replies.
```

Current RC2 port bindings:

```text
Port 1: PIO0 SM0 reply, PIO0 SM1 receive, GPIO15
Port 2: PIO0 SM2 reply, PIO0 SM3 receive, GPIO14
Port 3: PIO1 SM0 reply, PIO1 SM1 receive, GPIO13
Port 4: PIO1 SM2 reply, PIO1 SM3 receive, GPIO12
```

This preserves the timing architecture that was validated during the earlier one-port work while expanding the design to four physical Joybus data lines.

The latest firmware candidate includes non-blocking per-port Joybus service work and hardened TX recovery. Strict fake-console regression tests have passed for two-port pairs, but full real-N64 validation is still pending.

Future timing options remain:

1. Keep the current two-state-machine-per-port architecture if concurrent bench and real-N64 testing pass.
2. Continue hardening the non-blocking per-port TX service if timing edge cases appear.
3. Revisit the combined one-state-machine design only after real-console results and Controller Pak timing requirements are known.

---

## 6. Joybus Behavior Implemented

The Bridge currently handles these console commands:

| Console command | Meaning | Controller response |
|---|---|---|
| `0x00` | Identify / status | `05 00 02` in the current basic-controller build |
| `0xFF` | Reset / identify | `05 00 02` |
| `0x01` | Poll controller | Latest four-byte `poll_word` |
| `0x02` | Controller Pak read | Not implemented |
| `0x03` | Controller Pak write | Not implemented |

The bridge only replies when the controller is marked connected.

When the desktop disconnects, closes safely, crashes, or stops sending valid updates for the watchdog period, the controller is marked disconnected and the Bridge stops replying to console commands.

---

## 7. N64 Controller-State Format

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

The desktop clamps both analog axes to:

```text
-80 through +80
```

---

## 8. Binary USB Protocol

All current Bridge communication on the USB serial port is binary.

> Do not open the Bridge COM port in a text terminal while the GUI is connected. Text and binary programs cannot own the same COM port simultaneously.

Each raw frame contains:

```text
12-byte header
payload
2-byte CRC16-CCITT-FALSE
```

The raw frame is COBS-encoded and terminated by `0x00`.

### 8.1 Header

| Offset | Size | Field |
|---:|---:|---|
| 0 | 2 | Magic bytes `UP` |
| 2 | 1 | Protocol version |
| 3 | 1 | Header length, currently 12 |
| 4 | 1 | Message type |
| 5 | 1 | Flags |
| 6 | 1 | Console ID |
| 7 | 1 | Port ID |
| 8 | 2 | Sequence number, little-endian |
| 10 | 2 | Payload length, little-endian |

### 8.2 Implemented message types

| Message | Value | Direction | Current use |
|---|---:|---|---|
| `HELLO` | `0x01` | Desktop -> Pico | Start handshake |
| `HEARTBEAT` | `0x02` | Desktop -> Pico | Request health/status |
| `INPUT_STATE` | `0x10` | Desktop -> Pico | Publish one port state |
| `ERROR` | `0x7F` | Pico -> Desktop | Structured protocol error |
| `HELLO_RESP` | `0x81` | Pico -> Desktop | Firmware/capability response |
| `HEARTBEAT_RESP` | `0x82` | Pico -> Desktop | Four port-status bytes |

### 8.3 HELLO handshake

The GUI does not mark the Pico connected merely because the COM port opened.

```text
Open serial port
-> send HELLO
-> receive and validate HELLO_RESP
-> check firmware information
-> read port_count
-> read capabilities
-> enable supported GUI controls
```

Current RC2 four-port firmware reports:

```text
Firmware:     0.2
Port count:   4
Capabilities: 0x00000003
```

Current capability meaning:

```text
bit 0  basic controller identity and polling
bit 1  host watchdog / connection safety
```

Controller Pak, Rumble Pak, and Transfer Pak are not advertised.

### 8.4 HEARTBEAT

The desktop sends periodic heartbeat requests. The firmware replies with four port-status bytes.

Example with all four controllers active:

```text
Pico link: healthy | P1=0x01, P2=0x01, P3=0x01, P4=0x01
```

This means each port is connected at the firmware state level. Pak-mounted, Pak-dirty, and rumble-active bits are still zero because Controller Pak and Rumble Pak support are deferred.

### 8.5 INPUT_STATE payload

The payload contains eight bytes:

```text
connected
buttons, 16-bit little-endian
stick_x, signed 8-bit
stick_y, signed 8-bit
accessory_mode
reserved[2]
```

The current release supports basic controller input. Accessory controls are visible but disabled because Controller Pak, Rumble Pak, and Transfer Pak are deferred.

### 8.6 250 Hz desktop update test

The current GUI review branch runs a 4 ms desktop update loop.

Expected total USB `INPUT_STATE` packet rate:

```text
1 supported port  ~= 250 packets/s
2 supported ports ~= 500 packets/s
4 supported ports ~= 1000 packets/s
```

This is the **PC-to-Pico USB serial update rate**, not the N64 console polling rate.

The observed GUI status during the test showed approximately:

```text
actual ~= 950-1000 INPUT_STATE packets/s
errors = 0
```

This proves desktop/USB/Pico input-state throughput for the test build. It does not by itself prove real-N64 four-port Joybus timing.

---

## 9. Four-Port GUI

The RC2 GUI shows four N64 port cards, and the current RC2 firmware reports `port_count = 4`.

The latest GUI behavior:

- Window title: `N64 USB Controller Bridge`
- All ports start disabled by default
- Each port card has an **Enable this port** checkbox
- Each port has an independent **Open Port Settings** window
- Status bar shows live 250 Hz packet-rate/error test information
- Status bar right side shows `Developed by ChipVista`

Each port settings window contains:

- Assigned input device
- Enable/disable controller
- Accessory selector
- Controller Pak placeholder area
- Mapping table
- **Add Bind** buttons
- Per-row **Clear** buttons
- Live N64 state
- Save profile
- Load profile
- Clear mappings
- Device rescan

### Multiple binds

The GUI supports multiple binds for a single N64 control.

Example:

```text
N64 Button A <- Keyboard Space
N64 Button A <- Gamepad Button 1
```

This allows users with modern controllers that have more buttons than an original N64 controller to duplicate useful controls.

### Per-control clear

The **Clear** button on a mapping row clears that one N64 control row only.

If that row has multiple bound sources, all sources on that row are removed.

The **Clear Mappings** button removes the full port profile mapping.

### Controller Pak / Transfer Pak placeholders

The GUI currently includes a Controller Pak save-file placeholder section per port.

Runtime support is not active yet:

- Controller Pak runtime support: pending
- Rumble Pak runtime support: pending
- Transfer Pak runtime support: pending
- Mounted save-folder behavior: pending

These areas are reserved so the GUI layout is ready for future Pak work.

---

## 10. Multiple Physical Keyboards

Ordinary GUI keyboard events combine all attached keyboards into one logical keyboard.

The GUI includes a Windows Raw Input backend so the application can distinguish physical keyboard devices.

Example device list:

```text
Combined keyboard (GUI focus)
Physical Keyboard 1 (VID xxxx, PID xxxx)
Physical Keyboard 2 (VID xxxx, PID xxxx)
```

Verified behavior:

```text
Port assigned to Keyboard 1:
- Keyboard 1 changes the N64 state.
- Keyboard 2 does not change the N64 state.

Port assigned to Keyboard 2:
- Keyboard 2 changes the N64 state.
- Keyboard 1 does not change the N64 state.
```

The physical-device path is machine-specific. Moving a keyboard to another USB port or reinstalling the device may change its Windows device identity.

Profiles containing physical keyboard identifiers should be treated as local machine configuration unless intentionally shared.

### Space-key GUI safety

Qt normally treats Space as a click on the focused button or checkbox.

The GUI includes an application-level filter so a mapped Space key does not accidentally:

- Re-open settings
- Trigger Add Bind
- Save a profile
- Toggle a checkbox
- Activate another focused GUI control

The Raw Input Space press still reaches the assigned N64 control.

---

## 11. Response-Aware Fake Console

A second Raspberry Pi Pico W acts as a test console.

It is not merely a blind waveform generator. It:

- Sends `0x00`
- Captures the 24-bit controller identity reply
- Validates `05 00 xx`
- Sends `0x01`
- Captures the 32-bit controller state
- Counts successful transactions
- Counts timeouts
- Detects disconnects
- Detects reconnects
- Prints the last decoded controller state

Main fake-console files:

```text
Firmware/fake_console/
|-- fake_console.c
|-- joybus_cmd_tx.pio
|-- joybus_controller_reply.pio
`-- CMakeLists.txt
```

### Fake-console timing note

The bench full-reply timeout is stricter than the earlier setup, but it is still a fake-console completion timeout. It does not directly measure the real N64 reply-start deadline.

For real timing concerns, DSLogic command-end to reply-start captures remain the strongest local evidence, and a real N64 remains the final validator.

---

## 12. Host Disconnect and Watchdog Safety

Normal GUI disconnect:

```text
GUI sends connected = 0
-> Bridge clears active controller state
-> Bridge stops controller replies
```

GUI window close:

```text
GUI sends disconnect state before closing serial
```

Unexpected host failure:

```text
GUI crash / process kill / USB traffic stops
-> 500 ms host watchdog expires
-> Bridge marks the controller disconnected
-> stale button state is not transmitted forever
```

Recovery:

```text
Desktop reconnects
-> HELLO handshake passes
-> valid INPUT_STATE arrives
-> controller becomes active again
```

---

## 13. Joybus Electrical Wiring

The project uses RP2040 PIO for deterministic Joybus timing.

Current RC2 port wiring:

| N64 port | Bridge Pico GPIO | Pico physical pin | Pull-up |
|---|---:|---:|---|
| Port 1 | GP15 | Pin 20 | 1 kOhm to Pico 3V3_OUT |
| Port 2 | GP14 | Pin 19 | 1 kOhm to Pico 3V3_OUT |
| Port 3 | GP13 | Pin 17 | 1 kOhm to Pico 3V3_OUT |
| Port 4 | GP12 | Pin 16 | 1 kOhm to Pico 3V3_OUT |

For each N64 extension cable:

- Connect GND to Pico GND
- Connect Data to the matching GPIO
- Leave the N64 cable 3.3 V wire disconnected
- Install a separate 1 kOhm pull-up from that Data line to Pico 3V3_OUT

Validated individual port wiring:

```text
Port 1: Bridge GPIO15 <-> Fake console GPIO15
Port 2: Bridge GPIO14 <-> Fake console GPIO15
Port 3: Bridge GPIO13 <-> Fake console GPIO15
Port 4: Bridge GPIO12 <-> Fake console GPIO15
```

---

## 14. Bench Validation Completed

The following have been validated:

- COBS framing
- CRC16-CCITT-FALSE
- Strict packet validation
- Sequence handling
- Binary HELLO handshake
- Binary heartbeat response
- Binary ERROR parsing
- Firmware version and capability reporting
- Four-port availability reporting through `HELLO_RESP.port_count = 4`
- Physical-keyboard enumeration
- Two-keyboard isolation
- Per-port mapping
- Multiple binds per N64 control
- Per-control Clear buttons
- Space-key GUI protection
- Core 0 -> shared state -> Core 1 path
- Reactive identity response
- Reactive polling response
- Repeated polling in fake-console bench
- Neutral state
- A button
- B button
- Z button
- D-Pad directions
- Multiple simultaneous controls
- Positive analog X
- Negative analog X
- GUI disconnect
- GUI process termination watchdog
- Controller response suppression while disconnected
- Automatic fake-console re-identification
- Automatic reconnect recovery
- Individual Port 1 bench validation on GPIO15
- Individual Port 2 bench validation on GPIO14
- Individual Port 3 bench validation on GPIO13
- Individual Port 4 bench validation on GPIO12
- Strict two-port regression for Port 1 + Port 2
- Strict two-port regression for Port 3 + Port 4
- GUI 4 ms update test at approximately 1000 `INPUT_STATE` packets/s total with errors = 0

### RC2 individual bench validation

| Port | Bridge GPIO | Fake-console result | Input result |
|---|---:|---|---|
| Port 1 | GP15 | `IDENTIFY OK: 05 00 02`, `STATE CONNECTED`, `misses=0` | A/B/Z passed |
| Port 2 | GP14 | `IDENTIFY OK: 05 00 02`, `STATE CONNECTED`, `misses=0` | A/B/Z passed |
| Port 3 | GP13 | `IDENTIFY OK: 05 00 02`, `STATE CONNECTED`, `misses=0` | A/B/Z passed |
| Port 4 | GP12 | `IDENTIFY OK: 05 00 02`, `STATE CONNECTED`, `misses=0` | A/B/Z passed |

### RC2 two-port regression validation

| Pair | Result |
|---|---|
| Port 1 + Port 2 | PASS in strict fake-console regression |
| Port 3 + Port 4 | PASS in strict fake-console regression |

Boundary:

- These tests improve confidence in concurrent service behavior.
- Full four-port simultaneous validation is still pending.
- Real-N64 validation is still pending.

### Representative verified states

| Test | Expected response | Result |
|---|---|---|
| Identity | `05 00 02` | PASS |
| Neutral | `00 00 00 00` | PASS |
| A | `80 00 00 00` | PASS |
| B | `40 00 00 00` | PASS |
| Z | `20 00 00 00` | PASS |
| D-Up | `08 00 00 00` | PASS |
| D-Down | `04 00 00 00` | PASS |
| D-Left | `02 00 00 00` | PASS |
| D-Right | `01 00 00 00` | PASS |
| Stick X +80 | `00 00 50 00` | PASS |
| Stick X -80 | `00 00 B0 00` | PASS |
| Disconnect | No controller reply | PASS |
| Reconnect | Identify then polling resumes | PASS |

### Automated tests

Current command:

```bat
cd "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller"
py -3.13 -m pytest "desktop-app\tests" -q
```

Latest recorded result:

```text
71 passed
```

---

## 15. Repository Structure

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
|-- captures/                            analyzer evidence
|-- docs/                                project documentation
|-- tools/                               waveform utilities
|-- datasheets & helping doc/
|-- n64-usb-bridge-spec.docx             authoritative specification
|-- requirements.txt
|-- pytest.ini
|-- .gitignore
`-- README.md
```

---

## 16. Environment and Dependencies

Verified environment:

```text
Windows 10
Python 3.13.14
PySide6 6.11.1
pygame 2.6.1
pyserial 3.5
pytest 9.1.0
PyInstaller 6.21.0
Pico SDK 2.2.0
```

Install Python dependencies:

```bat
cd "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller"
py -3.13 -m pip install -r requirements.txt
```

---

## 17. Running the Desktop Application from Source

Close any existing GUI instance first:

```bat
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -like '*gui_main.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
```

Start the GUI:

```bat
cd "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller\desktop-app"
start "" py -3.13 gui_main.py
```

Connection flow:

1. Click **Rescan COM ports**.
2. Select the Bridge Pico COM port.
3. Click **Connect**.
4. Wait for `Pico link: healthy`.
5. Confirm firmware version, `ports: 4`, and capabilities.
6. Tick **Enable this port** only for the wired/needed N64 ports.
7. Open the desired N64 Port Settings window.
8. Select an input device.
9. Bind controls or load a profile.
10. Verify the live four-byte state.

Do not open the Bridge COM port in miniterm while the GUI is connected.

---

## 18. Building the Windows EXE

The current client EXE was built from the review branch using PyInstaller.

Build name:

```text
N64_USB_Controller_Bridge.exe
```

Build command:

```bat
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

Client release copy:

```text
C:\Users\ChipVista-1\Documents\N64-Bridge-Releases\RC2-GUI\N64_USB_Controller_Bridge.exe
```

Latest generated SHA256:

```text
af5f123156899ce3c246b23bea0e6f823938dde4d567cc172ab7c533e0e0b322
```

---

## 19. Building and Flashing Firmware

The project uses Visual Studio Code with the official Raspberry Pi Pico extension.

### Bridge firmware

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

### Fake console firmware

Open:

```bat
code "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller\Firmware\fake_console"
```

In the Pico extension:

```text
Clean Project
Compile Project
Run Project / Flash Project
```

Expected output artifact:

```text
Firmware/fake_console/build/fake_console.uf2
```

When flashing, disconnect the other Pico to avoid flashing the wrong board.

---

## 20. Running Tests

Run all desktop tests:

```bat
cd "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller"
py -3.13 -m pytest "desktop-app\tests" -q
```

Expected current result:

```text
71 passed
```

Syntax check:

```bat
py -3.13 -m py_compile "desktop-app\gui_main.py"
```

Optional multi-file syntax check:

```bat
py -3.13 -m py_compile "desktop-app\n64_link.py"
py -3.13 -m py_compile "desktop-app\gui_main.py"
py -3.13 -m py_compile "desktop-app\input_poller.py"
py -3.13 -m py_compile "desktop-app\mapping_model.py"
py -3.13 -m py_compile "desktop-app\device_manager.py"
py -3.13 -m py_compile "desktop-app\raw_keyboard_windows.py"
```

Git whitespace check:

```bat
git diff --check
```

---

## 21. Current Known Limitations

- Full four-port simultaneous bench validation has not yet been completed
- Real N64 console validation has not yet occurred for the RC2 four-port firmware
- Controller Pak runtime support is not implemented
- Rumble Pak runtime support is not implemented
- Transfer Pak runtime support is not implemented
- `0x02` and `0x03` Joybus accessory commands are not implemented
- No Pak SRAM bank allocation yet
- No Pak DMA yet
- Mounted save-folder behavior is not connected yet
- USB game-controller path is implemented but may still need broader physical lab validation
- Physical keyboard device paths may change after reconnecting or changing USB ports
- The fake console's hot-plug retry cadence is a bench policy, not a universal model of every N64 game
- RC2 is an engineering test build, not a polished end-user installer

---

## 22. Next Steps

### Step 1 - Full four-port simultaneous bench test

Before claiming full four-port operation, validate all four physical Joybus ports at the same time if the bench hardware is available.

Required checks:

- Connect four fake-console data lines to four Bridge Pico Joybus ports at the same time.
- Confirm all fake consoles can reach `IDENTIFY OK: 05 00 02`.
- Confirm all stay in `STATE CONNECTED`.
- Confirm all show increasing poll counts.
- Confirm all remain at `misses=0`.
- Press mapped inputs for all ports and confirm correct independent `last_poll` values.
- Watch for `STATE SEARCHING`, missed replies, or delayed responses.

### Step 2 - Real-N64 RC2 test

After bench validation, test the RC2 firmware on a real Nintendo 64.

Required checks:

- Confirm that the console detects the bridge as a controller.
- Confirm that neutral controller state is stable.
- Test A, B, Z, Start, D-Pad, L, R, and all C-buttons.
- Test analog-stick movement in all directions.
- Confirm there are no random or stuck inputs.
- Confirm controller remains responsive during continuous gameplay.
- Test GUI disconnect and reconnect behavior.
- Test multiple games, if available.
- Capture Joybus lines with a logic analyzer if detection or input behavior fails.

### Step 3 - Client-requested GUI expansion

Client-requested GUI items:

- Multiple binds for one N64 control: implemented
- Per-control Clear: implemented
- Per-port Pak save-file placeholder: implemented
- Per-port save-folder behavior: planned
- Transfer Pak save behavior: planned
- Future controller/console type selector: planned

### Step 4 - Accessory support

After controller timing validation, continue with:

1. Controller Pak support
2. Rumble Pak support
3. Transfer Pak support
4. Controller Pak address CRC and data CRC
5. Pak RAM, dirty tracking, DMA, and desktop persistence
6. Cross-port isolation testing
7. Final production packaging and client release

---

## 23. Review Summary

### Completed

- Spec-aligned binary USB input transport
- Bidirectional HELLO, HEARTBEAT, and ERROR protocol
- Four-port firmware reporting through `port_count = 4`
- Four physical Joybus data-line bindings
- Individual bench validation for Ports 1-4
- Strict two-port fake-console regression for two port pairs
- Non-blocking Joybus service candidate
- TX recovery hardening
- Core 0 / Core 1 split
- Core 1 real-time hardening
- Host watchdog
- Safe GUI disconnect
- Four-port GUI design
- Per-port enable checkboxes
- All ports disabled by default
- Multiple binds per N64 control
- Per-control Clear
- Controller Pak placeholder GUI section
- Physical-keyboard Raw Input
- Two-keyboard isolation
- Response-aware hot-plug fake console
- Logic-analyzer validation
- 71 automated desktop tests
- Windows client EXE generated

### Awaiting validation

- Full four-port simultaneous bench timing validation
- Real Nintendo 64 detection and gameplay test

### Deferred

- Controller Pak runtime support
- Rumble Pak runtime support
- Transfer Pak runtime support
- Pak DMA and SRAM-bank design
- Final installer

### Current engineering recommendation

Set the current review/default branch to:

```text
rc2-current-review
```

This branch contains the latest integrated RC2 firmware checkpoint and GUI client build work. Supervisor review should focus on this branch.

The previous active GUI test branch was:

rc2-gui-250hz-latency-test

That branch remains useful as history, but rc2-current-review is now the cleaner branch name for review and default-branch use.

---

## 24. Source of Truth

The authoritative project requirements are defined in:

```text
n64-usb-bridge-spec.docx
```

This README explains the implemented state and development history. If the specification and README disagree about the final target, the specification controls the final target, while this README controls the current implementation status.

---

## 25. License and Distribution

No public license has been defined in the repository at the time of RC2.

Treat the source code, firmware, captures, and documentation as project/client material unless the repository owner explicitly adds a license and distribution policy.

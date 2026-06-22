
# N64 USB Controller Bridge

A desktop-to-Raspberry Pi Pico system that converts keyboard or USB game-controller input into Nintendo 64 controller responses on real Joybus controller lines.

The project is designed so that the desktop application owns input discovery, mapping, profiles, and user interaction, while the Raspberry Pi Pico acts as a low-latency bridge between the desktop and the Nintendo 64 console.

> **Current release status:** RC2 four-port firmware branch. The firmware now reports `port_count = 4`, and all four Joybus data lines have passed individual two-Pico fake-console bench validation.
>
> Validated individual bench port bindings:
>
> - Port 1: Bridge Pico GP15
> - Port 2: Bridge Pico GP14
> - Port 3: Bridge Pico GP13
> - Port 4: Bridge Pico GP12
>
> Each port was tested one at a time using the response-aware fake console. Individual-port tests showed `IDENTIFY OK: 05 00 02`, stable `STATE CONNECTED`, increasing poll counts, `misses=0`, and working A/B/Z input states.
>
> **Important validation gap:** concurrent multi-port polling has not yet been validated. The current bench setup used one fake-console data wire moved from port to port, so it does not prove that two or more N64 ports can be serviced correctly when commands arrive close together. A two-port concurrent bench test is the next required validation step before claiming full four-port operation.
>
> Real Nintendo 64 validation is still pending for the RC2 four-port firmware. Controller Pak and Rumble Pak support are still deferred.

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

### Current development branch

```text
rc2-fw-four-port-bindings
```

### Current RC2 milestone commits

```text
26f6fea  feat(firmware): enable four joybus ports
6020eb7  refactor(firmware): scan all joybus ports on core1
c7528d4  refactor(firmware): initialize all joybus port runtimes
07d6d34  refactor(firmware): load joybus programs on both PIO blocks
5629c3a  refactor(firmware): extract per-port joybus service
e75de8a  refactor(firmware): use per-port joybus runtime storage
af09041  refactor(firmware): extract joybus port init helper
516fd9b  refactor(firmware): use port binding for active joybus setup
464081e  refactor(firmware): add joybus port binding table
7ac2aaa  refactor(firmware): define four port data pins
```

### Current proven scope

- Four physical Joybus data lines are implemented in firmware
- Firmware reports `port_count = 4`
- Port 1 individually bench validated on Bridge GPIO15
- Port 2 individually bench validated on Bridge GPIO14
- Port 3 individually bench validated on Bridge GPIO13
- Port 4 individually bench validated on Bridge GPIO12
- Reactive Joybus identity/reset response
- Reactive Joybus controller polling response
- Two-PIO-state-machine-per-port firmware architecture retained
- Core 1 scans all four Joybus port runtimes
- Desktop keyboard mapping
- Independent physical-keyboard selection on Windows Raw Input
- USB game-controller support in software through pygame/SDL
- Four-port desktop interface enabled by firmware `HELLO_RESP.port_count`
- Binary desktop-to-Pico and Pico-to-desktop protocol
- Binary HELLO handshake and capability discovery
- Binary heartbeat health reporting
- Structured binary ERROR responses
- Core 0 / Core 1 firmware split
- Host watchdog and safe disconnect behavior
- Response-aware second-Pico fake console
- Individual-port fake-console validation for identity and polling
- Logic-analyzer waveform validation from earlier one-port RC1 timing work
- Automated Python test suite: **71 tests passed** on the latest recorded desktop test run

### Not yet complete

- Concurrent two-port / four-port bench validation
- Validation on a real Nintendo 64 console
- Controller Pak read/write support
- Rumble Pak support
- Controller Pak SRAM bank placement and DMA
- Final end-user installer or packaged executable

---

## 3. Honest Completion Boundary

The following statement is supported by current evidence:

```text
The desktop application, binary USB protocol, dual-core bridge firmware,
reactive Joybus identity/poll responses, physical-keyboard isolation,
host-disconnect safety, and individual bench validation of all four
physical Joybus data lines are working.
```

The following statement is not yet supported:

```text
The bridge has been accepted by a real Nintendo 64 console, or all four
ports have been proven under concurrent multi-port polling.
```

The current bench evidence proves that each physical port can work individually. It does not yet prove that multiple ports can be serviced correctly when commands arrive close together, as they may on a real N64. Concurrent two-port bench testing is the next required timing validation step.

The fake console is a strong engineering test harness, but it is still a simulator created inside this project. A real N64 remains the final referee for console detection, game-specific polling behavior, connector wiring, signal integrity, and timing tolerance.

---

## 4. System Architecture

## 4.1 Desktop application

The desktop application is responsible for:

- Detecting serial COM ports
- Performing the binary HELLO handshake
- Reading firmware version, port count, and capability flags
- Enumerating physical keyboards with Windows Raw Input
- Enumerating USB game controllers through pygame/SDL
- Assigning one input device to each N64 port
- Binding physical controls to N64 controls
- Creating the four-byte N64 controller state
- Sending one `INPUT_STATE` packet per active port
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

## 4.2 Bridge Pico - Core 0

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

## 4.3 Bridge Pico - Core 1

Core 1 owns timing-critical Joybus work:

- Bare polling of the console-command PIO receive FIFO
- Decoding `0x00`, `0xFF`, and `0x01`
- Reading the latest shared controller state
- Starting the correct controller reply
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

## 4.4 Shared state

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

The firmware currently allocates state for four logical ports, and RC2 maps all four logical ports to physical Joybus GPIO/PIO bindings.

---

## 5. Current PIO Architecture Decision

The authoritative specification describes a preferred design with one combined receive/transmit PIO state machine per N64 port.

RC2 deliberately retains the already-proven fallback design:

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

This preserves the real-N64-validated RC1 timing architecture instead of switching to the specification’s combined one-state-machine design during RC2.

Current Core 1 servicing is still blocking per reply: after starting one port’s reply, the firmware waits for that reply to finish before checking the next port. This is acceptable for individual-port bench validation, but concurrent multi-port polling must still be tested before claiming full four-port timing compatibility.

This is a documented engineering decision, not an accidental deviation.

Future four-port/timing options are:

1. Keep the two-state-machine fallback if concurrent bench and real-N64 testing pass.
2. Convert Joybus service to a non-blocking per-port TX state machine if concurrent testing shows missed replies or delayed responses.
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
-> enable supported GUI ports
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

Controller Pak and Rumble Pak are not advertised.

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

The current release supports basic controller input. Accessory controls are visible but disabled because Controller Pak and Rumble are deferred.

### 8.6 ERROR response

The firmware uses a four-byte ERROR payload:

```text
error_code
offending_message_type
detail
reserved
```

Malformed COBS or CRC-corrupt data may be counted and dropped when a trustworthy sequence number cannot be recovered.

---

## 9. Four-Port GUI

The RC2 GUI shows four N64 port cards, and the current RC2 firmware reports `port_count = 4`.

```text
Port 1  supported by current firmware
Port 2  supported by current firmware
Port 3  supported by current firmware
Port 4  supported by current firmware
```

Each port has an independent settings window containing:

- Assigned input device
- Enable/disable controller
- Accessory selector
- Mapping table
- Bind buttons
- Live N64 state
- Save profile
- Load profile
- Clear mappings
- Device rescan

The GUI activates ports based on `HELLO_RESP.port_count`. It does not assume four physical ports exist.

Each port can send an independent `INPUT_STATE` packet. Individual bench validation has passed for each physical data line, but concurrent multi-port polling remains pending.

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
- Trigger Bind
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

### Hot-plug state machine

```text
SEARCHING
-> send 0x00 identify every 500 ms
-> wait for valid 05 00 xx

Valid identity
-> CONNECTED
-> send 0x01 approximately every 16.67 ms

Three consecutive poll replies missing
-> return to SEARCHING
-> resume periodic 0x00 identify attempts

Controller becomes available again
-> valid identity received
-> resume 0x01 polling
```

The three-miss threshold and 500 ms identify retry are project bench-test policies. They are not claimed as universal behavior for every retail N64 game.

Main fake-console files:

```text
Firmware/fake_console/
|-- fake_console.c
|-- joybus_cmd_tx.pio
|-- joybus_controller_reply.pio
`-- CMakeLists.txt
```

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

## 13. Joybus Electrical Timing

The project uses RP2040 PIO for deterministic Joybus timing.

Each data bit uses an approximately four-microsecond bit cell.

Logic 0:

```text
LOW  approximately 3 us
HIGH approximately 1 us
```

Logic 1:

```text
LOW  approximately 1 us
HIGH approximately 3 us
```

Controller stop:

```text
LOW approximately 2 us
then release HIGH
```

Individual-port bench wiring uses:

```text
Bridge selected port GPIO <-> Fake console GPIO15
Bridge GND                <-> Fake console GND
1 kOhm pull-up from selected Joybus line to 3.3 V
```

Validated individual port wiring:

```text
Port 1: Bridge GPIO15 <-> Fake console GPIO15
Port 2: Bridge GPIO14 <-> Fake console GPIO15
Port 3: Bridge GPIO13 <-> Fake console GPIO15
Port 4: Bridge GPIO12 <-> Fake console GPIO15
```

The same fake-console data input was moved from port to port during validation. This proves individual port behavior, not concurrent multi-port timing.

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
- Space-key GUI protection
- Core 0 -> shared state -> Core 1 path
- Reactive identity response
- Reactive polling response
- Repeated approximately 60 Hz polling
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
- Individual A/B/Z input validation on each physical port

### RC2 four-port individual bench validation

| Port | Bridge GPIO | Fake-console result | Input result |
|---|---:|---|---|
| Port 1 | GP15 | `IDENTIFY OK: 05 00 02`, `STATE CONNECTED`, `misses=0` | A/B/Z passed |
| Port 2 | GP14 | `IDENTIFY OK: 05 00 02`, `STATE CONNECTED`, `misses=0` | A/B/Z passed |
| Port 3 | GP13 | `IDENTIFY OK: 05 00 02`, `STATE CONNECTED`, `misses=0` | A/B/Z passed |
| Port 4 | GP12 | `IDENTIFY OK: 05 00 02`, `STATE CONNECTED`, `misses=0` | A/B/Z passed |

These tests were performed one port at a time. Concurrent multi-port polling is not yet validated.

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

## 15. Development History

This section explains how the project progressed and why each milestone existed.

### Foundation - toolchain and waveform generation

Completed work:

- Installed and verified the Pico SDK toolchain
- Built and flashed test firmware
- Confirmed USB CDC communication
- Implemented initial Joybus transmit PIO
- Captured physical waveforms using DSLogic Plus
- Verified bit timing, stop pulse, byte order, and signed stick values
- Created waveform-decoding utilities

This phase proved that the RP2040 could generate electrically correct controller-side Joybus data.

### Desktop input and mapping foundation

Completed work:

- Keyboard input
- pygame game-controller discovery
- Click-to-bind mapping
- N64 button and analog-state generation
- JSON profile save/load
- Fixed-state sender utilities
- Mapping unit tests
- GUI-to-wire state validation

This phase proved that a PC input could become the expected four-byte N64 state.

### Specification-aligned USB transport

Completed work:

- 12-byte protocol header
- COBS framing
- CRC16
- `INPUT_STATE`
- Strict validation
- Per-port state model
- Sequence handling
- Connected/disconnected state

This phase replaced ad-hoc transport with the approved protocol format.

### Reactive console-command work

Completed work:

- Console-command receive PIO
- `0x00` and `0xFF` command handling
- `0x01` command handling
- Variable 24-bit and 32-bit controller replies
- No unsolicited controller transmission
- Response timing measurements
- Back-to-back command stress investigation

This phase changed the Pico from a free-running waveform source into a reactive N64 controller.

### Stage E - reactive Joybus poll replies

Commit:

```text
03de4d7  stage E: add reactive Joybus controller poll replies
```

Proved:

- `0x00` and `0xFF` -> identity
- `0x01` -> live `poll_word`
- Mixed-bit byte-order patterns
- No unsolicited reply

### Stage F - continuous 60 Hz polling

Commits:

```text
0c22991  stage F: validate continuous Joybus polling at 60 Hz
52044ad  stage F: replace per-command logs with Joybus counters
```

Proved:

- Repeated polling
- Successful response counts
- No timeout under realistic bench cadence
- Timing-path `printf` removal
- Counter-based diagnostics

A deliberately aggressive back-to-back stress test also exposed the limits of the CPU-mediated receive/reply re-arm path. That stress pattern was useful diagnostically but was not treated as universal N64 behavior.

### Stage G - Joybus service on Core 1

Commit:

```text
33bd705  stage G: move single-port Joybus service to Core 1
```

Changed:

- Core 0 retained USB and packet processing
- Core 1 received console commands and sent controller replies
- Shared state crossed cores through aligned 32-bit words

Proved:

- Neutral, A, and analog state continued to work after the core split
- Long repeated polling remained clean

### Stage H - GUI keyboard validation and safe disconnect

Commits:

```text
5b4d8c0  stage H: validate single-port GUI keyboard control
733ca63  stage H: safely disconnect controller on GUI close
```

Proved:

- Real GUI keyboard input reached the Joybus reply
- Closing or disconnecting the GUI could intentionally remove the controller

### Stage I - desktop host watchdog

Commit:

```text
3e9857f  stage I: disconnect controller on desktop host timeout
```

Added:

- 500 ms host-liveness watchdog
- Protection from stale controller state after GUI crash or forced process termination
- Automatic recovery after valid host traffic returns

### Stage J - response-aware hot-plug fake console

Commit:

```text
7e4797e  stage J: add response-aware hot-plug fake console
```

Added:

- Reply capture
- Identity validation
- Poll-data validation
- SEARCHING/CONNECTED state machine
- Re-identification after disconnect
- Automatic polling recovery

### Stage K1 - bidirectional firmware and Core 1 hardening

Commit:

```text
216c089  stage K1: add binary bridge responses and Core 1 hardening
```

Added:

- `HELLO_RESP`
- `HEARTBEAT_RESP`
- `ERROR`
- Binary-only Bridge USB stream
- Core 1 interrupt hardening
- Core 1 bus-priority configuration
- Memory ordering and alignment checks
- Honest `port_count = 1`

### Stage K2 - RC1 desktop and Raw Input

Commit:

```text
7cd2526  stage K2: add RC1 handshake multi-port GUI and Raw Input
```

Added:

- Real HELLO handshake
- Background binary receiver
- Heartbeat health tracking
- Four visible port cards
- Per-port settings windows
- Capability-driven port activation
- Windows physical-keyboard enumeration
- Independent physical-keyboard input
- Space-key focused-control protection

### Stage K3 - RC1 tests

Commit:

```text
8398280  stage K3: add RC1 protocol and input-device tests
```

Added automated coverage for:

- COBS
- CRC
- Message parsing
- HELLO
- HEARTBEAT
- ERROR
- Sequence handling
- Port availability
- Mapping/profile compatibility
- Device isolation

Current result:

```text
61 passed
```


### RC2 - four physical Joybus port enablement

Commits:

```text
7ac2aaa  refactor(firmware): define four port data pins
464081e  refactor(firmware): add joybus port binding table
516fd9b  refactor(firmware): use port binding for active joybus setup
af09041  refactor(firmware): extract joybus port init helper
e75de8a  refactor(firmware): use per-port joybus runtime storage
5629c3a  refactor(firmware): extract per-port joybus service
07d6d34  refactor(firmware): load joybus programs on both PIO blocks
c7528d4  refactor(firmware): initialize all joybus port runtimes
6020eb7  refactor(firmware): scan all joybus ports on core1
26f6fea  feat(firmware): enable four joybus ports
```

Changed:

- Added explicit GPIO bindings for Ports 1-4.
- Added per-port Joybus binding and runtime tables.
- Loaded Joybus PIO programs into both PIO0 and PIO1.
- Initialized all four RX/TX PIO state-machine pairs.
- Updated Core 1 to scan all four Joybus port runtimes.
- Updated firmware `HELLO_RESP.port_count` from `1` to `4`.

Validated:

- Port 1 on GP15 passed individual fake-console bench validation.
- Port 2 on GP14 passed individual fake-console bench validation.
- Port 3 on GP13 passed individual fake-console bench validation.
- Port 4 on GP12 passed individual fake-console bench validation.

Boundary:

- These were one-port-at-a-time tests using one fake-console data line moved between GPIOs.
- Concurrent multi-port timing is still pending and is the next validation gate.
- Real-N64 validation is still pending for RC2.

---

## 16. Repository Structure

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

## 17. Environment and Dependencies

Verified environment:

```text
Windows 10
Python 3.13.14
PySide6 6.11.1
pygame 2.6.1
pyserial 3.5
pytest 9.1.0
Pico SDK 2.2.0
```

Install Python dependencies:

```bat
cd "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller"
py -3.13 -m pip install -r requirements.txt
```

Current `requirements.txt` contains runtime and test dependencies.

---

## 18. Running the Desktop Application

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
6. Open the desired N64 Port Settings window.
7. Select an input device.
8. Bind controls or load a profile.
9. Verify the live four-byte state.

For RC2, all four port cards should be enabled after a successful HELLO handshake. If the GUI still shows only one supported port, confirm that the flashed firmware is the RC2 four-port build.

Do not open the Bridge COM port in miniterm while the GUI is connected.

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
py -3.13 -m py_compile ^
"desktop-app\n64_link.py" ^
"desktop-app\gui_main.py" ^
"desktop-app\input_poller.py" ^
"desktop-app\mapping_model.py" ^
"desktop-app\device_manager.py" ^
"desktop-app\raw_keyboard_windows.py"
```

Git whitespace check:

```bat
git diff --check
```

---

## 21. Current Known Limitations

- Concurrent multi-port polling has not yet been bench validated
- Real N64 console validation has not yet occurred for the RC2 four-port firmware
- Current Core 1 Joybus reply servicing is blocking per port; non-blocking per-port TX may be needed if concurrent testing fails
- Controller Pak is not implemented
- Rumble Pak is not implemented
- `0x02` and `0x03` are not implemented
- No Pak SRAM bank allocation yet
- No Pak DMA yet
- USB game-controller path is implemented but may still need physical lab validation
- Physical keyboard device paths may change after reconnecting or changing USB ports
- The fake console's hot-plug retry cadence is a bench policy, not a universal model of every N64 game
- RC2 is an engineering test build, not a polished end-user installer

---

## 22. Next Steps

### Step 1 - Two-port concurrent bench test

Before claiming full four-port operation, validate at least two physical Joybus ports at the same time.

Required checks:

* Connect two fake-console data lines to two Bridge Pico Joybus ports at the same time.
* Confirm both fake consoles can reach `IDENTIFY OK: 05 00 02`.
* Confirm both stay in `STATE CONNECTED`.
* Confirm both show increasing poll counts.
* Confirm both remain at `misses=0`.
* Press mapped inputs for both ports and confirm correct independent `last_poll` values.
* Watch for `STATE SEARCHING`, missed replies, or delayed responses.

If the concurrent test passes, keep the current blocking Core 1 service architecture. If it fails, redesign the Joybus service into a non-blocking per-port TX state machine before real-N64 four-port validation.

### Step 2 - Real-N64 RC2 test

After concurrent bench validation, test the RC2 firmware on a real Nintendo 64.

Required checks:

* Confirm that the console detects the bridge as a controller.
* Confirm that neutral controller state is stable.
* Test A, B, Z, Start, D-Pad, L, R, and all C-buttons.
* Test analog-stick movement in all directions.
* Confirm there are no random or stuck inputs.
* Confirm controller remains responsive during continuous gameplay.
* Test GUI disconnect and reconnect behavior.
* Test multiple games, if available.
* Capture Joybus lines with a logic analyzer if detection or input behavior fails.

### Step 3 - After timing validation

After concurrent bench and real-console validation, continue with:

1. Controller Pak support
2. Rumble Pak support
3. Controller Pak address CRC and data CRC
4. Pak RAM, dirty tracking, DMA, and desktop persistence
5. Cross-port isolation testing
6. Final production packaging and client release

---

## 23. Review Summary

### Completed

- Spec-aligned binary USB input transport
- Bidirectional HELLO, HEARTBEAT, and ERROR protocol
- Four-port firmware reporting through `port_count = 4`
- Four physical Joybus data-line bindings
- Individual bench validation for Ports 1-4
- Core 0 / Core 1 split
- Core 1 real-time hardening
- Host watchdog
- Safe GUI disconnect
- Four-port-ready desktop design
- Physical-keyboard Raw Input
- Two-keyboard isolation
- Response-aware hot-plug fake console
- Logic-analyzer validation
- 71 automated desktop tests

### Awaiting validation

- Concurrent two-port / four-port bench timing validation
- Real Nintendo 64 detection and gameplay test

### Deferred

- Controller Pak
- Rumble Pak
- Pak DMA and SRAM-bank design
- Final installer / packaged executable

### Current engineering recommendation

Keep the current RC2 four-port commit because all four physical data lines passed individual bench validation. Do not claim full four-port timing compatibility until concurrent multi-port bench testing passes. If concurrent testing exposes missed replies or delayed responses, redesign the Core 1 Joybus service as a non-blocking per-port TX state machine before real-N64 four-port validation.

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

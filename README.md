# N64 USB Controller Bridge

A desktop-to-Raspberry Pi Pico bridge that converts keyboard or USB game-controller input into Nintendo 64 controller-state data and correctly timed Joybus electrical waveforms.

The final system is intended to let a desktop application control up to four physical Nintendo 64 controller ports through a Raspberry Pi Pico.

> **Current boundary:** The desktop-to-Pico transport and Joybus transmit waveform are implemented and analyzer-verified. Console-command reception and real N64 detection are not yet implemented or proven.

---

## Project Goal

The completed system will provide the following data path:

```text
Keyboard / USB game controller
            ↓
Desktop mapping application
            ↓
Spec-compliant USB serial packet
            ↓
Raspberry Pi Pico bridge firmware
            ↓
Nintendo 64 Joybus controller response
            ↓
Physical N64 controller port
```

The desktop application owns all input mapping logic. The Pico acts as a low-latency bridge that stores the latest controller state and responds to commands from the Nintendo 64 console.

---

## Current Development Status

The following work has been completed and verified:

* Raspberry Pi Pico development environment configured using Visual Studio Code and the official Raspberry Pi Pico extension
* Pico SDK, CMake, Ninja, compiler, and flashing toolchain tested successfully
* Firmware compilation and USB flashing confirmed
* Binary-safe USB serial communication established between Python and the Pico
* COBS framing and CRC16 packet validation implemented
* Desktop-to-Pico `INPUT_STATE` transport aligned with the approved serial specification
* Python keyboard and USB game-controller input support implemented
* Click-to-bind controller mapping GUI implemented
* JSON profile save and load support implemented
* N64 four-byte controller-state generation implemented
* RP2040 PIO used to generate accurate Joybus waveforms
* Joybus waveform timing verified using a DSLogic Plus logic analyzer
* DSView CSV waveform decoder implemented
* Corrected six-case button, byte-order, and signed-stick validation sweep completed
* Automated mapping-model unit tests completed
* PC-to-Pico round-trip latency measured
* Full GUI-to-wire N64 A-button path verified

---

## System Architecture

The project currently contains two separate communication layers.

### 1. Desktop to Pico

The desktop application reads the keyboard or USB controller, applies the user-defined mapping, and generates the latest N64 controller state.

The state is transmitted to the Pico using:

* COBS packet framing
* CRC-16/CCITT-FALSE integrity checking
* USB CDC serial communication
* Approximately 60 controller-state updates per second

### 2. Pico to Nintendo 64

The Pico stores the latest controller state and uses RP2040 PIO to generate Nintendo 64 Joybus timing.

Current bench firmware can generate and verify transmit waveforms, but it does not yet receive commands from an N64 console.

The final firmware must behave reactively:

```text
N64 sends 0x00 identify command
→ Pico replies with controller identity

N64 sends 0x01 poll command
→ Pico replies with the latest four-byte controller state
```

The controller must reply to every console poll, even when the button state has not changed.

---

## Verified Data Flow

The following complete transmit-side path has been demonstrated:

```text
Keyboard Space
        ↓
GUI binding: N64 A
        ↓
N64 state: 80 00 00 00
        ↓
Spec-aligned COBS + CRC16 USB packet
        ↓
Raspberry Pi Pico
        ↓
RP2040 PIO
        ↓
GPIO15 Joybus waveform
        ↓
DSLogic Plus capture
        ↓
Automated CSV decoder
        ↓
80 00 00 00 — PASS
```

---

## Serial Packet Format

The desktop `INPUT_STATE` transport currently follows the approved specification.

### Header

The raw packet before COBS encoding contains a 12-byte header:

```text
Offset  Size  Field
0       2     Magic bytes: "UP"
2       1     Protocol version
3       1     Header length: 12
4       1     Message type
5       1     Flags
6       1     Console ID
7       1     Port ID
8       2     Sequence number, little-endian
10      2     Payload length, little-endian
```

### INPUT_STATE payload

The payload contains eight bytes:

```text
connected
buttons, 16-bit little-endian
stick_x, signed 8-bit
stick_y, signed 8-bit
accessory_mode
reserved[2]
```

The desktop clamps both analog-stick axes to:

```text
-80 to +80
```

The complete raw frame is protected using CRC-16/CCITT-FALSE and then COBS-encoded with a trailing `0x00` packet delimiter.

### Current parser validation

The Pico bench parser currently validates:

* Magic bytes
* Protocol version
* Reserved flag bits
* Console ID
* Header length
* Payload length
* CRC16
* Port range
* `connected` field
* Accessory-mode range
* Reserved payload bytes

Non-`INPUT_STATE` packets do not trigger a stale Joybus waveform.

---

## N64 Controller-State Format

The N64 poll reply contains four bytes:

```text
Byte 0: A, B, Z, Start, D-Up, D-Down, D-Left, D-Right
Byte 1: Reset, unused, L, R, C-Up, C-Down, C-Left, C-Right
Byte 2: Stick X, signed 8-bit
Byte 3: Stick Y, signed 8-bit
```

Examples:

```text
80 00 00 00 — A pressed
01 00 00 00 — D-Pad Right
00 20 00 00 — L pressed
00 01 00 00 — C-Right pressed
00 00 50 00 — Stick X at +80
00 00 B0 00 — Stick X at -80
```

`0xB0` is the signed two's-complement representation of `-80`.

---

## Repository Structure

```text
N64 Controller/
│
├── Firmware/
│   ├── firmware-bridge/
│   │   └── bridge_test/
│   │       ├── bridge_test.c
│   │       ├── joybus_tx32.pio
│   │       └── CMakeLists.txt
│   │
│   ├── firmware-fake-console/
│   │   └── Reserved for the second-Pico console simulator
│   │
│   └── testing/
│       ├── blink/
│       ├── hello_usb/
│       ├── gpio_analyzer_test/
│       └── joybus_waveform_test/
│
├── desktop-app/
│   ├── gui_main.py
│   ├── mapping_model.py
│   ├── input_poller.py
│   ├── n64_link.py
│   │
│   ├── profiles/
│   │   └── keyboard_default.json
│   │
│   ├── tests/
│   │   ├── test_mapping_model.py
│   │   └── latency_test.py
│   │
│   └── utilities/
│       ├── keyboard_sender.py
│       └── fixed_state_sender.py
│
├── tools/
│   └── joybus_decode.py
│
├── captures/
│   ├── Logic-analyzer CSV captures
│   ├── DSView screenshots
│   └── Validation evidence
│
├── datasheets & helping doc/
│   ├── Raspberry Pi Pico datasheet
│   ├── RP2040 datasheet
│   └── Supporting technical documentation
│
└── README.md
```

---

## Desktop Application

The PySide6 desktop application currently supports:

* Keyboard input
* USB game-controller input through pygame/SDL
* Click-to-bind N64 controls
* Configurable mappings
* JSON profile save and load
* COM-port selection
* Pico connect and disconnect controls
* Live four-byte N64 state display
* Separate Pico state and communication-health displays
* Automatic clearing of held keyboard keys when the window loses focus
* Approximately 60 Hz controller-state transmission

### Keyboard limitation

Keyboard input is currently processed only while the GUI window has focus.

This is a deliberate version-one limitation. USB game-controller input may continue in the background through SDL background-event support.

---

## Running the Desktop Application

Open Command Prompt in `desktop-app`:

```bat
cd "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller\desktop-app"
py -3.13 gui_main.py
```

Select the Pico COM port, load or create a mapping profile, and click **Connect**.

---

## Running Automated Tests

### Mapping-model unit tests

```bat
cd "C:\Users\ChipVista-1\OneDrive - ChipVista\Projects\N64 Controller\desktop-app"
py -3.13 tests\test_mapping_model.py
```

Current result:

```text
14 passed, 0 failed
ALL MAPPING TESTS PASSED
```

The tests cover:

* N64 button bit positions
* Multiple simultaneous button presses
* Positive and negative analog-stick movement
* Signed two's-complement conversion
* Analog Y-axis inversion
* Stick deadzone handling
* Digital keyboard-to-stick mapping
* Stick clamping to ±80

### PC-to-Pico latency test

Close the GUI and all other programs using the Pico COM port, then run:

```bat
py -3.13 tests\latency_test.py COM29
```

Latest spec-aligned round-trip result:

```text
Minimum:          1.06 ms
Median:           1.44 ms
95th percentile:  3.33 ms
Maximum:          4.78 ms
```

This measurement includes:

```text
PC packet transmission
→ Pico packet validation
→ Pico state update
→ Pico CHG acknowledgement
→ PC acknowledgement reception
```

It is a round-trip result. The one-way PC-to-Pico delay is lower.

The result does not include the GUI timer delay or the future wait for an N64 console poll.

---

## Joybus Timing

RP2040 PIO generates each Joybus data bit using a four-microsecond bit cell.

### Logic 0

```text
LOW  for approximately 3 µs
HIGH for approximately 1 µs
```

### Logic 1

```text
LOW  for approximately 1 µs
HIGH for approximately 3 µs
```

### Controller stop pulse

```text
LOW for approximately 2 µs
then release the line HIGH
```

The line uses a 1 kΩ external pull-up resistor to 3.3 V during bench testing.

---

## Corrected Six-Case Validation Sweep

The spec-aligned transport and corrected ±80 analog range were verified using six DSLogic captures.

| Test        | Expected decoded state | Result |
| ----------- | ---------------------- | ------ |
| A button    | `80 00 00 00`          | PASS   |
| D-Pad Right | `01 00 00 00`          | PASS   |
| L button    | `00 20 00 00`          | PASS   |
| C-Right     | `00 01 00 00`          | PASS   |
| Stick X +80 | `00 00 50 00`          | PASS   |
| Stick X -80 | `00 00 B0 00`          | PASS   |

The sweep verifies:

* First button-byte MSB
* First button-byte LSB
* Second button-byte ordering
* Second button-byte LSB
* Positive signed-stick transport
* Negative signed-stick transport
* Correct two's-complement conversion
* Correct Joybus bit timing

All measured pulse widths passed the configured tolerance.

---

## Example Captured Timing

For the N64 A-button state:

```text
Decoded bytes: 80 00 00 00

1-bit LOW:   approximately 1.02 µs
0-bit LOW:   approximately 3.00 µs
Stop LOW:    approximately 2.02 µs
```

For Stick X at `-80`:

```text
Decoded bytes: 00 00 B0 00

1-bit LOW:   approximately 1.02 µs
0-bit LOW:   approximately 3.02 µs
Stop LOW:    approximately 2.00 µs
```

---

## Current Firmware Scope

The current `bridge_test.c` firmware is strict bench firmware for the desktop-to-Pico `INPUT_STATE` path.

It currently:

* Receives desktop packets
* COBS-decodes packets
* Validates CRC16
* Strictly validates the packet header and payload
* Stores the latest controller state
* Honors the `connected` field
* Generates test Joybus waveforms when the stored state changes
* Prints human-readable `CHG` and heartbeat debug messages

It does not currently:

* Receive Nintendo 64 console commands
* Decode command `0x00`
* Decode command `0x01`
* Reply to console polling on demand
* Meet and verify the approximately 2–3 µs command-to-response turnaround
* Implement Controller Pak communication
* Implement Rumble Pak communication
* Generate binary HELLO or HEARTBEAT response packets
* Prove detection by a real Nintendo 64 console

---

## What Has Been Proven

The following statement is supported by current evidence:

```text
The desktop-to-Pico INPUT_STATE transport matches the approved specification,
and the Pico generates correct Nintendo 64 controller-state bytes and Joybus
transmit timing on the physical output pin.
```

The following statement is not yet supported:

```text
A real Nintendo 64 console detects the bridge as a working controller.
```

That requires console-command receive firmware and second-Pico or real-console validation.

---

## Next Development Phase

The next phase is console-side receive and response validation.

A second Raspberry Pi Pico will simulate an N64 console and send genuine Joybus commands to the bridge Pico.

Required Phase 3 work:

1. Implement PIO Joybus receive logic
2. Detect console command `0x00`
3. Reply with controller identity data
4. Detect console command `0x01`
5. Reply with the latest four-byte controller state
6. Reply to every console poll, even when the state is unchanged
7. Measure command-to-response turnaround with the logic analyzer
8. Verify open-drain single-wire operation
9. Confirm there is no bus contention
10. Validate the complete request-response exchange

Successful Phase 3 validation will prove:

```text
Fake N64 console command
→ bridge Pico receives command
→ bridge Pico selects the correct response
→ bridge Pico replies inside the required timing window
```

After that, final validation will be performed with real Nintendo 64 hardware.

---

## Future Work

Later project phases include:

* Four-controller-port support
* Controller Pak image mounting and synchronization
* Rumble Pak support
* Full binary HELLO and heartbeat responses
* Friendly controller button labels
* GUI visual polish
* Persistent user profiles
* Improved USB controller naming through the SDL controller database
* Production firmware architecture
* Real Nintendo 64 hardware testing

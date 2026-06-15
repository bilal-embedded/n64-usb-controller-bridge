# N64 USB Controller Bridge

A PC-to-Raspberry Pi Pico bridge that converts keyboard or USB-controller input into correctly timed Nintendo 64 Joybus controller signals.

## Current Status

The following development work has been completed and verified:

* Raspberry Pi Pico development environment configured using VS Code and the official Pico SDK extension.
* Pico firmware compilation and USB flashing tested successfully.
* Binary-safe USB serial communication established between Python on the PC and the Pico.
* N64 Joybus signal generation implemented using RP2040 PIO.
* Joybus timing verified using a DSLogic Plus logic analyzer.
* Python keyboard input converted into N64 controller-state packets.
* PC controller states successfully received and decoded by the Pico.
* Correct 32-bit N64 controller waveforms generated on GPIO15.
* Automated waveform decoder created for DSView CSV captures.
* Button, byte-order, and positive/negative analog-stick tests completed successfully.

## Verified Data Flow

```text
PC keyboard/controller
        ↓
Python desktop test application
        ↓
COBS + CRC16 USB serial packet
        ↓
Raspberry Pi Pico
        ↓
RP2040 PIO Joybus waveform
        ↓
DSLogic Plus verification
```

## Repository Structure

* `Firmware/firmware-bridge/` — Raspberry Pi Pico bridge firmware
* `Firmware/firmware-fake-console/` — reserved for the simulated N64 console firmware
* `Firmware/testing/` — isolated Pico firmware and hardware validation projects
* `desktop-app/` — main Python desktop mapping application

  * `gui_main.py` — PySide6 graphical interface and 60 Hz application loop
  * `mapping_model.py` — input-binding and N64 state-generation logic
  * `input_poller.py` — USB gamepad input reader
  * `n64_link.py` — PC-to-Pico serial packet builder and communication layer
  * `profiles/` — saved controller-mapping profiles
  * `tests/` — automated and hardware-assisted desktop application tests
  * `utilities/` — command-line input and fixed-state debugging tools
* `tools/` — DSView CSV Joybus waveform decoder
* `captures/` — logic-analyzer captures, screenshots, latency results, and validation evidence
* `datasheets & helping doc/` — hardware datasheets and supporting project documentation


## Hardware Used

* Raspberry Pi Pico with RP2040
* DSLogic Plus logic analyzer
* 1 kΩ Joybus pull-up resistor
* Windows development PC

## Software Used

* Visual Studio Code
* Raspberry Pi Pico SDK and VS Code extension
* Python 3.13
* PySerial
* Pygame
* DSView
* Git

## Current Verified Results

The automated 32-bit validation sweep successfully decoded:

* `80 00 00 00` — A button
* `01 00 00 00` — D-Pad Right
* `00 20 00 00` — L button
* `00 01 00 00` — C-Right
* `00 00 51 00` — Analog stick X +81
* `00 00 AF 00` — Analog stick X −81

All captured Joybus pulse widths passed the configured timing tolerances.

## GUI v1.1 and Full-Chain Validation

The desktop mapping GUI has been implemented and validated.

Completed GUI features include:

* Click-to-bind mapping for keyboard and USB gamepad inputs
* Configurable N64 button and analog-stick mappings
* JSON mapping profile save and load
* COM-port selection and Pico connect/disconnect support
* Live four-byte N64 controller-state display
* Separate Pico controller-state and communication-health displays
* Automatic clearing of held keyboard keys when the GUI loses focus, preventing stuck controller inputs

### Automated Mapping Tests

The mapping logic is covered by automated hardware-free unit tests.

Test result:

* 14 tests passed
* 0 tests failed

The tests cover:

* N64 button bit positions
* Multiple simultaneous button presses
* Analog stick positive and negative movement
* Two's-complement negative values
* Analog Y-axis inversion
* Stick deadzone handling
* Digital keyboard-to-stick mapping
* Stick output clamping to ±81

### PC-to-Pico Latency

The PC-to-Pico-to-PC round-trip latency was measured using immediate state-change acknowledgements from the Pico.

Measured result:

- Minimum: 0.91 ms
- Median: 2.53 ms
- 95th percentile: 3.13 ms
- Maximum: 4.00 ms

This is a round-trip measurement. The actual one-way PC-to-Pico Joybus output latency is lower than the measured median.

### GUI-to-Joybus Full-Chain Verification

The complete GUI-to-wire data path was verified using the N64 A button:

```text
Keyboard Space
→ GUI input binding
→ N64 state 80 00 00 00
→ COBS + CRC16 USB serial packet
→ Raspberry Pi Pico
→ RP2040 PIO Joybus waveform
→ DSLogic Plus capture
→ Automated CSV waveform decoder
```

Decoder result:

```text
Burst 0: 32 bits -> 80 00 00 00
```

Measured pulse timing:

* 1-bit LOW: 1.00 µs
* 0-bit LOW: 3.00 µs
* Stop-bit LOW: 2.02 µs

All waveform pulses passed the configured timing tolerance.


## Next Development Phase

Phase 3 will use a second Raspberry Pi Pico as a simulated N64 console. It will send N64 polling commands to the bridge Pico and verify that the bridge responds like a real N64 controller.

The final desktop GUI and configurable controller mapping interface will be developed in later phases.

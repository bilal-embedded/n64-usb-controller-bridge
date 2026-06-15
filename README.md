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

* `Firmware/firmware-bridge/` — Pico bridge firmware
* `Firmware/firmware-fake-console/` — reserved for simulated N64 console firmware
* `Firmware/testing/` — individual firmware and hardware validation projects
* `desktop-app/` — Python keyboard/controller input and serial communication tools
* `tools/` — automated Joybus waveform decoder
* `captures/` — DSLogic screenshots and CSV validation captures
* `datasheets & helping doc/` — hardware datasheets and supporting documentation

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

## Next Development Phase

Phase 3 will use a second Raspberry Pi Pico as a simulated N64 console. It will send N64 polling commands to the bridge Pico and verify that the bridge responds like a real N64 controller.

The final desktop GUI and configurable controller mapping interface will be developed in later phases.

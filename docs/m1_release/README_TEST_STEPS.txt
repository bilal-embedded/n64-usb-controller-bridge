N64 USB Controller Bridge - M1 Final Release Test Steps

Purpose
This document explains how to test the finalized N64 bridge release package.

Package expected contents
- N64_USB_Controller_Bridge.exe
- Firmware/bridge_test.uf2
- ControllerPak/ sample .mpk files, if included
- README_TEST_STEPS.txt
- LIMITATIONS.txt
- CREDITS.txt
- VERSION.txt
- SIGN_OFF_CHECKLIST.txt

Basic setup
1. Flash the Pico with Firmware/bridge_test.uf2.
2. Connect the N64 bridge hardware to the real N64 controller port(s).
3. Connect the Pico to the Windows PC by USB.
4. Launch N64_USB_Controller_Bridge.exe.
5. Select the correct COM port and click Connect.
6. Confirm the GUI reports the firmware version and available ports.
7. Assign keyboard or USB controller input to the desired N64 port.
8. Enable the port in the GUI.
9. Test basic in-game control on a real N64 console.

Controller Pak test flow
1. Power OFF the N64 console.
2. In the GUI, browse/select a .mpk file for the target port.
3. Click Load to Pico.
4. Wait for the GUI to show mounted/uploaded status.
5. Power ON or reset the N64 console.
6. Start a Controller Pak-supporting game.
7. Confirm the game detects the Controller Pak.
8. If the game asks to repair or format the Pak on first use, allow it and document the result.
9. Create an in-game save, ghost, high score, or equivalent Pak data.
10. Return to the GUI and click Save from Pico.
11. Close and reopen the GUI.
12. Reload the same .mpk file with Load to Pico.
13. Restart the game and confirm the saved data is still present.

Recommended acceptance games
- Mario Kart 64
- One second Controller Pak-supporting game, if available

Troubleshooting
- If the GUI does not connect, rescan COM ports and confirm the Pico is flashed.
- If a port does not respond, confirm the correct physical N64 port wiring and GUI port assignment.
- If a Controller Pak is not detected, power off the N64, Load to Pico again, then power/reset the console.
- If a first-use format prompt appears, document it in the sign-off checklist.
- If a save is created in-game, always click Save from Pico before closing the GUI.

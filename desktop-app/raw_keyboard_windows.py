"""
Windows Raw Input keyboard backend.

Unlike ordinary Qt/pygame keyboard events, Raw Input includes a physical device
handle. That lets two USB keyboards be assigned to different controller-port
profiles. The backend uses ctypes only; no pywin32 dependency is required.

On non-Windows systems the class remains importable and reports unavailable.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from threading import Event, Lock, Thread
from typing import Dict, Set


@dataclass(frozen=True)
class RawKeyboardDevice:
    device_id: str
    name: str
    path: str


if os.name != "nt":

    class RawKeyboardManager:
        available = False

        def __init__(self):
            self.startup_error = "Windows Raw Input is available only on Windows"

        def rescan(self) -> None:
            return

        def devices(self) -> Dict[str, RawKeyboardDevice]:
            return {}

        def snapshot(self) -> Dict[str, Set[int]]:
            return {}

        def close(self) -> None:
            return

else:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    WM_INPUT = 0x00FF
    WM_INPUT_DEVICE_CHANGE = 0x00FE
    WM_CLOSE = 0x0010
    WM_DESTROY = 0x0002

    RID_INPUT = 0x10000003
    RIDI_DEVICENAME = 0x20000007

    RIM_TYPEKEYBOARD = 1
    RIDEV_INPUTSINK = 0x00000100
    RIDEV_DEVNOTIFY = 0x00002000
    RI_KEY_BREAK = 0x0001

    GIDC_ARRIVAL = 1
    GIDC_REMOVAL = 2

    HWND_MESSAGE_VALUE = ctypes.c_void_p(-3).value

    LRESULT = wintypes.LPARAM
    WNDPROC = ctypes.WINFUNCTYPE(
        LRESULT,
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    )

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    class RAWINPUTDEVICE(ctypes.Structure):
        _fields_ = [
            ("usUsagePage", wintypes.USHORT),
            ("usUsage", wintypes.USHORT),
            ("dwFlags", wintypes.DWORD),
            ("hwndTarget", wintypes.HWND),
        ]

    class RAWINPUTDEVICELIST(ctypes.Structure):
        _fields_ = [
            ("hDevice", wintypes.HANDLE),
            ("dwType", wintypes.DWORD),
        ]

    class RAWINPUTHEADER(ctypes.Structure):
        _fields_ = [
            ("dwType", wintypes.DWORD),
            ("dwSize", wintypes.DWORD),
            ("hDevice", wintypes.HANDLE),
            ("wParam", wintypes.WPARAM),
        ]

    class RAWKEYBOARD(ctypes.Structure):
        _fields_ = [
            ("MakeCode", wintypes.USHORT),
            ("Flags", wintypes.USHORT),
            ("Reserved", wintypes.USHORT),
            ("VKey", wintypes.USHORT),
            ("Message", wintypes.UINT),
            ("ExtraInformation", wintypes.ULONG),
        ]

    user32.DefWindowProcW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.DefWindowProcW.restype = LRESULT

    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = wintypes.ATOM

    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND

    user32.RegisterRawInputDevices.argtypes = [
        ctypes.POINTER(RAWINPUTDEVICE),
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.RegisterRawInputDevices.restype = wintypes.BOOL

    user32.GetRawInputData.argtypes = [
        wintypes.HANDLE,
        wintypes.UINT,
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.UINT),
        wintypes.UINT,
    ]
    user32.GetRawInputData.restype = wintypes.UINT

    user32.GetRawInputDeviceList.argtypes = [
        ctypes.POINTER(RAWINPUTDEVICELIST),
        ctypes.POINTER(wintypes.UINT),
        wintypes.UINT,
    ]
    user32.GetRawInputDeviceList.restype = wintypes.UINT

    user32.GetRawInputDeviceInfoW.argtypes = [
        wintypes.HANDLE,
        wintypes.UINT,
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.UINT),
    ]
    user32.GetRawInputDeviceInfoW.restype = wintypes.UINT

    user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.GetMessageW.restype = wintypes.BOOL

    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.PostMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.PostQuitMessage.argtypes = [ctypes.c_int]

    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE

    class RawKeyboardManager:
        def __init__(self):
            self.available = False
            self.startup_error = ""
            self._lock = Lock()
            self._devices: Dict[str, RawKeyboardDevice] = {}
            self._pressed: Dict[str, Set[int]] = {}
            self._handle_to_id: Dict[int, str] = {}
            self._ready = Event()
            self._stop = Event()
            self._hwnd = None
            self._wndproc_ref = None
            self._thread = Thread(
                target=self._thread_main,
                name="raw-keyboard-input",
                daemon=True,
            )
            self._thread.start()
            self._ready.wait(timeout=2.0)

        @staticmethod
        def _handle_value(handle) -> int:
            if handle is None:
                return 0
            value = ctypes.cast(handle, ctypes.c_void_p).value
            return int(value or 0)

        @staticmethod
        def _physical_key(path: str) -> str:
            r"""Collapse multiple HID collections of ONE physical device.

            A single wireless receiver / keyboard often exposes several HID
            top-level collections, whose Raw Input paths differ only by the
            &Col0N (collection) and &MI_0N (interface) fragments, e.g.
              \\?\HID#VID_25A7&PID_FA70&MI_00&Col01#...
              \\?\HID#VID_25A7&PID_FA70&MI_00&Col02#...
            Stripping those fragments groups them as one physical keyboard, so
            "Physical Keyboard 1..5" from one receiver collapses to one entry.
            """
            import re
            key = path.casefold()
            # drop the trailing #{GUID} interface-class part if present
            key = key.split("#{", 1)[0]
            # remove collection and interface fragments
            key = re.sub(r"&col[0-9a-f]{2}", "", key)
            key = re.sub(r"&mi_[0-9a-f]{2}", "", key)
            return key

        @staticmethod
        def _stable_id(path: str) -> str:
            # Stable across runs AND across the device's separate collections,
            # because it hashes the physical-device key, not the raw path.
            digest = hashlib.sha1(
                RawKeyboardManager._physical_key(path).encode(
                    "utf-8", errors="replace"
                )
            ).hexdigest()[:12]
            return f"rawkbd-{digest}"

        @staticmethod
        def _display_name(path: str, index: int) -> str:
            upper = path.upper()
            vid, pid = "????", "????"
            if "VID_" in upper: vid = upper.split("VID_", 1)[1][:4]
            if "PID_" in upper: pid = upper.split("PID_", 1)[1][:4]

            real_name = None
            try:
                import winreg, re
                vid_pid_match = re.search(r'(VID_[0-9A-F]{4}&PID_[0-9A-F]{4})', path, re.IGNORECASE)
                if vid_pid_match:
                    base_path = "SYSTEM\\CurrentControlSet\\Enum\\USB\\" + vid_pid_match.group(1).upper()
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base_path) as key:
                        subkey_name = winreg.EnumKey(key, 0)
                        with winreg.OpenKey(key, subkey_name) as subkey:
                            for val_name in ("FriendlyName", "DeviceDesc"):
                                try:
                                    val, _ = winreg.QueryValueEx(subkey, val_name)
                                    if val:
                                        if val.startswith("@") and ";" in val:
                                            val = val.split(";")[-1]
                                        if val and val != "USB Input Device":
                                            real_name = val
                                            break
                                except OSError:
                                    continue
            except Exception:
                pass

            if real_name:
                return real_name
            return f"USB Keyboard {index + 1} (VID {vid}, PID {pid})"

        def _device_path(self, handle) -> str:
            size = wintypes.UINT(0)
            result = user32.GetRawInputDeviceInfoW(
                handle,
                RIDI_DEVICENAME,
                None,
                ctypes.byref(size),
            )
            if result == 0xFFFFFFFF or size.value == 0:
                return f"raw-handle-{self._handle_value(handle):x}"

            buffer = ctypes.create_unicode_buffer(size.value + 1)
            result = user32.GetRawInputDeviceInfoW(
                handle,
                RIDI_DEVICENAME,
                buffer,
                ctypes.byref(size),
            )
            if result == 0xFFFFFFFF:
                return f"raw-handle-{self._handle_value(handle):x}"
            return buffer.value

        def _refresh_devices_internal(self) -> None:
            count = wintypes.UINT(0)
            result = user32.GetRawInputDeviceList(
                None,
                ctypes.byref(count),
                ctypes.sizeof(RAWINPUTDEVICELIST),
            )
            if result == 0xFFFFFFFF:
                return

            if count.value == 0:
                with self._lock:
                    self._devices = {}
                    self._pressed = {}
                    self._handle_to_id = {}
                return

            entries = (RAWINPUTDEVICELIST * count.value)()
            result = user32.GetRawInputDeviceList(
                entries,
                ctypes.byref(count),
                ctypes.sizeof(RAWINPUTDEVICELIST),
            )
            if result == 0xFFFFFFFF:
                return

            device_rows = []
            for entry in entries[: count.value]:
                if entry.dwType != RIM_TYPEKEYBOARD or not entry.hDevice:
                    continue
                path = self._device_path(entry.hDevice)
                device_rows.append((self._handle_value(entry.hDevice), path))

            device_rows.sort(key=lambda row: row[1].casefold())

            devices: Dict[str, RawKeyboardDevice] = {}
            handle_to_id: Dict[int, str] = {}

            with self._lock:
                old_pressed = self._pressed
                new_pressed: Dict[str, Set[int]] = {}

                # Track first-seen order so the visible numbering is stable.
                seen_order: Dict[str, int] = {}

                for handle_value, path in device_rows:
                    # Drop devices whose path can't even resolve a VID. These are
                    # never usable physical keyboards (e.g. the "VID ????" junk).
                    if "VID_" not in path.upper():
                        continue

                    device_id = self._stable_id(path)

                    # ALWAYS map this collection's handle to the physical device,
                    # so a keystroke arriving on ANY collection is attributed to
                    # the one deduped device.
                    handle_to_id[handle_value] = device_id

                    if device_id in devices:
                        # Already created from a sibling collection; just keep
                        # the handle mapping above. One physical keyboard, one
                        # list entry.
                        continue

                    index = len(seen_order)
                    seen_order[device_id] = index
                    name = self._display_name(path, index)

                    devices[device_id] = RawKeyboardDevice(
                        device_id=device_id,
                        name=name,
                        path=path,
                    )
                    new_pressed[device_id] = set(
                        old_pressed.get(device_id, set())
                    )

                self._devices = devices
                self._handle_to_id = handle_to_id
                self._pressed = new_pressed

        def _handle_raw_input(self, raw_handle) -> None:
            size = wintypes.UINT(0)
            header_size = ctypes.sizeof(RAWINPUTHEADER)

            result = user32.GetRawInputData(
                raw_handle,
                RID_INPUT,
                None,
                ctypes.byref(size),
                header_size,
            )
            if result == 0xFFFFFFFF or size.value < header_size:
                return

            buffer = ctypes.create_string_buffer(size.value)
            result = user32.GetRawInputData(
                raw_handle,
                RID_INPUT,
                buffer,
                ctypes.byref(size),
                header_size,
            )
            if result == 0xFFFFFFFF:
                return

            raw = buffer.raw[: size.value]
            header = RAWINPUTHEADER.from_buffer_copy(raw[:header_size])
            if header.dwType != RIM_TYPEKEYBOARD:
                return

            keyboard_offset = header_size
            keyboard_end = keyboard_offset + ctypes.sizeof(RAWKEYBOARD)
            if keyboard_end > len(raw):
                return

            keyboard = RAWKEYBOARD.from_buffer_copy(
                raw[keyboard_offset:keyboard_end]
            )
            if keyboard.VKey in (0, 0xFF):
                return

            handle_value = self._handle_value(header.hDevice)

            with self._lock:
                device_id = self._handle_to_id.get(handle_value)

            if device_id is None:
                self._refresh_devices_internal()
                with self._lock:
                    device_id = self._handle_to_id.get(handle_value)

            if device_id is None:
                return

            is_break = bool(keyboard.Flags & RI_KEY_BREAK)

            with self._lock:
                keys = self._pressed.setdefault(device_id, set())
                if is_break:
                    keys.discard(int(keyboard.VKey))
                else:
                    keys.add(int(keyboard.VKey))

        def _thread_main(self) -> None:
            class_name = (
                f"N64BridgeRawKeyboard_{os.getpid()}_{id(self):x}"
            )
            hinstance = kernel32.GetModuleHandleW(None)

            @WNDPROC
            def wndproc(hwnd, message, wparam, lparam):
                if message == WM_INPUT:
                    self._handle_raw_input(wintypes.HANDLE(lparam))
                    return 0

                if message == WM_INPUT_DEVICE_CHANGE:
                    if int(wparam) in (GIDC_ARRIVAL, GIDC_REMOVAL):
                        self._refresh_devices_internal()
                    return 0

                if message == WM_CLOSE:
                    user32.DestroyWindow(hwnd)
                    return 0

                if message == WM_DESTROY:
                    user32.PostQuitMessage(0)
                    return 0

                return user32.DefWindowProcW(
                    hwnd,
                    message,
                    wparam,
                    lparam,
                )

            self._wndproc_ref = wndproc

            window_class = WNDCLASSW()
            window_class.lpfnWndProc = wndproc
            window_class.hInstance = hinstance
            window_class.lpszClassName = class_name

            atom = user32.RegisterClassW(ctypes.byref(window_class))
            if not atom:
                self.startup_error = (
                    f"RegisterClassW failed: {ctypes.get_last_error()}"
                )
                self._ready.set()
                return

            hwnd_message = wintypes.HWND(HWND_MESSAGE_VALUE)
            hwnd = user32.CreateWindowExW(
                0,
                class_name,
                "N64 Bridge Raw Keyboard",
                0,
                0,
                0,
                0,
                0,
                hwnd_message,
                None,
                hinstance,
                None,
            )

            if not hwnd:
                self.startup_error = (
                    f"CreateWindowExW failed: {ctypes.get_last_error()}"
                )
                self._ready.set()
                return

            self._hwnd = hwnd

            rid = RAWINPUTDEVICE(
                usUsagePage=0x01,
                usUsage=0x06,
                dwFlags=RIDEV_INPUTSINK | RIDEV_DEVNOTIFY,
                hwndTarget=hwnd,
            )

            registered = user32.RegisterRawInputDevices(
                ctypes.byref(rid),
                1,
                ctypes.sizeof(RAWINPUTDEVICE),
            )
            if not registered:
                self.startup_error = (
                    "RegisterRawInputDevices failed: "
                    f"{ctypes.get_last_error()}"
                )
                self._ready.set()
                return

            self._refresh_devices_internal()
            self.available = True
            self._ready.set()

            message = wintypes.MSG()
            while not self._stop.is_set():
                result = user32.GetMessageW(
                    ctypes.byref(message),
                    None,
                    0,
                    0,
                )
                if result <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(message))
                user32.DispatchMessageW(ctypes.byref(message))

            self.available = False

        def rescan(self) -> None:
            if self.available:
                self._refresh_devices_internal()

        def devices(self) -> Dict[str, RawKeyboardDevice]:
            with self._lock:
                return dict(self._devices)

        def snapshot(self) -> Dict[str, Set[int]]:
            with self._lock:
                return {
                    device_id: set(keys)
                    for device_id, keys in self._pressed.items()
                }

        def close(self) -> None:
            self._stop.set()
            if self._hwnd:
                user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
            if self._thread.is_alive():
                self._thread.join(timeout=0.5)

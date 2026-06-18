"""
gui_main.py - N64 Bridge mapping GUI, version 1.1

Run:  py -3.13 gui_main.py        (from the desktop-app folder)

v1.1 changes vs v1:
  - FIX: keys no longer get stuck when the window loses focus (file dialog,
    alt-tab). held_keys is cleared on window deactivation.
  - Keeps all focus fixes: every interactive widget is NoFocus so the main
    window owns the keyboard; Space no longer activates buttons/dropdowns.

v1 scope (unchanged): one N64 port, click-to-bind, JSON profiles, 60 Hz sender.
Keyboard works only while this window is the active window (stated to client).
Gamepads work even unfocused (SDL background-events flag in input_poller.py).
"""

import sys
import time
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
                               QHBoxLayout, QPushButton, QComboBox, QLabel,
                               QTableWidget, QTableWidgetItem, QFileDialog,
                               QHeaderView)
from PySide6.QtCore import QTimer, Qt, QEvent
from serial.tools import list_ports

from mapping_model import MappingModel, ALL_TARGETS, ANALOG_STICK
from input_poller import InputPoller, detect_new_input
from n64_link import N64Link


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("N64 Bridge - Input Mapper v1.1 (ChipVista)")
        self.resize(620, 640)
        self.setFocusPolicy(Qt.StrongFocus)      # main window owns the keyboard

        self.model = MappingModel()
        self.poller = InputPoller()
        self.link = None
        self.held_keys = set()
        self.bind_target = None
        self.prev_snap = self.poller.snapshot()

        root = QWidget(); self.setCentralWidget(root)
        v = QVBoxLayout(root)

        # --- row 1: serial connection ---
        row1 = QHBoxLayout()
        self.port_box = QComboBox()
        self.port_box.setFocusPolicy(Qt.NoFocus)     # Space must not open dropdown
        self.refresh_ports()
        btn_refresh = QPushButton("Rescan ports")
        btn_refresh.setFocusPolicy(Qt.NoFocus)
        btn_refresh.clicked.connect(self.refresh_ports)
        self.btn_connect = QPushButton("Connect")
        self.btn_connect.setFocusPolicy(Qt.NoFocus)
        self.btn_connect.clicked.connect(self.toggle_connect)
        row1.addWidget(QLabel("Pico port:")); row1.addWidget(self.port_box)
        row1.addWidget(btn_refresh); row1.addWidget(self.btn_connect); row1.addStretch()
        v.addLayout(row1)

        # --- row 2: devices ---
        row2 = QHBoxLayout()
        self.dev_label = QLabel(); self.update_dev_label()
        btn_rescan = QPushButton("Rescan gamepads")
        btn_rescan.setFocusPolicy(Qt.NoFocus)
        btn_rescan.clicked.connect(self.rescan_devices)
        row2.addWidget(self.dev_label); row2.addStretch(); row2.addWidget(btn_rescan)
        v.addLayout(row2)

        # --- binding table ---
        self.table = QTableWidget(len(ALL_TARGETS), 3)
        self.table.setFocusPolicy(Qt.NoFocus)        # clicking table must not steal keys
        self.table.setHorizontalHeaderLabels(["N64 control", "Bound to", ""])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        for r, name in enumerate(ALL_TARGETS):
            item = QTableWidgetItem(name); item.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(r, 0, item)
            bound = QTableWidgetItem(""); bound.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(r, 1, bound)
            btn = QPushButton("Bind")
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(lambda _, n=name: self.start_bind(n))
            self.table.setCellWidget(r, 2, btn)
        v.addWidget(self.table)

        # --- profile + status ---
        row3 = QHBoxLayout()
        b_save = QPushButton("Save profile"); b_save.setFocusPolicy(Qt.NoFocus)
        b_save.clicked.connect(self.save_profile)
        b_load = QPushButton("Load profile"); b_load.setFocusPolicy(Qt.NoFocus)
        b_load.clicked.connect(self.load_profile)
        b_clear = QPushButton("Clear all"); b_clear.setFocusPolicy(Qt.NoFocus)
        b_clear.clicked.connect(self.clear_all)
        row3.addWidget(b_save); row3.addWidget(b_load); row3.addWidget(b_clear); row3.addStretch()
        v.addLayout(row3)

        self.state_label = QLabel("GUI state: -- -- -- --")
        self.pico_state_label = QLabel("Pico state: no change received")
        self.pico_health_label = QLabel("Pico link: not connected")

        v.addWidget(self.state_label)
        v.addWidget(self.pico_state_label)
        v.addWidget(self.pico_health_label)

        self.statusBar().showMessage("Ready. Bind controls, connect the Pico, press inputs.")

        self.timer = QTimer(self); self.timer.timeout.connect(self.tick)
        self.timer.start(16)            # ~60 Hz
        QTimer.singleShot(0, lambda: self.setFocus(Qt.OtherFocusReason))

    # ---------- THE FIX: never let keys stick when focus is lost ----------
    def changeEvent(self, event):
        if event.type() == QEvent.ActivationChange and not self.isActiveWindow():
            self.held_keys.clear()
        super().changeEvent(event)

    def closeEvent(self, event):
        self._disconnect_pico(notify_pico=True)
        event.accept()

    # ---------- serial ----------
    def refresh_ports(self):
        self.port_box.clear()
        for p in list_ports.comports():
            self.port_box.addItem(p.device)

    def _disconnect_pico(self, notify_pico=True):
        """Safely mark Port 0 disconnected, then close the serial link."""
        link = self.link

        # Prevent the 60 Hz tick from sending another connected=True packet.
        self.link = None
        self.held_keys.clear()

        if link:
            try:
                if notify_pico and link.ser.is_open:
                    # Send more than once because an old partial serial frame may
                    # cause the first complete packet to be used only for resync.
                    for _ in range(3):
                        link.send_input_state(
                            port=0,
                            connected=False,
                            buttons1=0,
                            buttons2=0,
                            stick_x=0,
                            stick_y=0,
                        )
                        link.ser.flush()
                        time.sleep(0.03)

                    # Give USB CDC enough time to deliver the final frame.
                    time.sleep(0.05)

            except Exception:
                # Cable removal or an already-broken link must not block closing.
                pass

            finally:
                try:
                    link.ser.close()
                except Exception:
                    pass

        self.btn_connect.setText("Connect")
        self.pico_state_label.setText("Pico state: disconnected")
        self.pico_health_label.setText("Pico link: not connected")


    def toggle_connect(self):
        if self.link:
            self._disconnect_pico(notify_pico=True)
            return
        port = self.port_box.currentText()
        if not port:
            self.statusBar().showMessage("No COM port selected."); return
        try:
            self.link = N64Link(port)
            self.btn_connect.setText("Disconnect")
            self.pico_health_label.setText(f"Pico link: connected on {port}")
        except Exception as e:
            self.statusBar().showMessage(f"Open failed: {e}")

    # ---------- devices ----------
    def update_dev_label(self):
        names = self.poller.device_names()
        txt = ", ".join(f"[{i}] {n}" for i, n in names.items()) or "no gamepads detected"
        self.dev_label.setText("Gamepads: " + txt)

    def rescan_devices(self):
        self.poller.rescan(); self.update_dev_label()
        self.prev_snap = self.poller.snapshot()

    # ---------- binding ----------
    def start_bind(self, name):
        self.bind_target = name
        self.setFocus(Qt.OtherFocusReason)        # so Space is captured as input
        self.statusBar().showMessage(
            f"Binding '{name}': press a key, button, stick, or D-pad... (Esc cancels)")

    def assign(self, source):
        self.model.bindings[self.bind_target] = source
        row = ALL_TARGETS.index(self.bind_target)
        self.table.item(row, 1).setText(source)
        self.statusBar().showMessage(f"Bound {self.bind_target} <- {source}")
        self.bind_target = None

    def clear_all(self):
        self.model.bindings = {}
        for r in range(len(ALL_TARGETS)):
            self.table.item(r, 1).setText("")

    # ---------- profiles ----------
    def save_profile(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save profile", "profiles/", "*.json")
        if path:
            self.model.save(path); self.statusBar().showMessage(f"Saved {path}")

    def load_profile(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load profile", "profiles/", "*.json")
        if not path:
            return
        self.model.load(path)
        for r, name in enumerate(ALL_TARGETS):
            self.table.item(r, 1).setText(self.model.bindings.get(name, ""))
        self.statusBar().showMessage(f"Loaded {path}")

    # ---------- keyboard (Qt owns the keys) ----------
    def keyPressEvent(self, ev):
        if ev.isAutoRepeat():
            return
        if self.bind_target:
            if ev.key() == Qt.Key_Escape:
                self.bind_target = None
                self.statusBar().showMessage("Bind cancelled.")
            else:
                self.assign(f"kb:{ev.key()}")
            return
        self.held_keys.add(ev.key())

    def keyReleaseEvent(self, ev):
        if not ev.isAutoRepeat():
            self.held_keys.discard(ev.key())

    # ---------- the 60 Hz heart ----------
    def tick(self):
        snap = self.poller.snapshot()
        snap["keys"] = self.held_keys

        if self.bind_target:
            src = detect_new_input(self.prev_snap, snap)
            if src:
                if self.bind_target in ANALOG_STICK and (":+" in src or ":-" in src):
                    src = src.rsplit(":", 1)[0]   # analog target keeps bare axis
                self.assign(src)
        self.prev_snap = snap

        b1, b2, x, y = self.model.build_state(snap)
        self.state_label.setText(
            f"state: {b1:02X} {b2:02X} {x & 0xFF:02X} {y & 0xFF:02X}   "
            f"(x={x:+d} y={y:+d})")

        if self.link:
            try:
                self.link.send_state(0, b1, b2, x, y)
                dbg = self.link.read_debug()
                if dbg:
                    for line in dbg.strip().splitlines():
                        line = line.strip()

                        if line.startswith("CHG "):
                            # Keep the latest changed controller state visible.
                            self.pico_state_label.setText("Pico state: " + line[4:])

                        elif line.startswith("hb "):
                            # Update link counters separately without hiding the state.
                            self.pico_health_label.setText("Pico link: " + line[3:])
            except Exception as e:
                self._disconnect_pico(notify_pico=False)
                self.pico_health_label.setText(f"Pico link: ERROR {e}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())

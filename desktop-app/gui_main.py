"""
N64 Bridge desktop GUI - RC1 client-test build.

Main-window design:
  - Binary HELLO handshake before the Pico is considered connected.
  - Four visible N64 port cards.
  - Each port has an independent Settings window.
  - Firmware-reported port_count controls which ports are active.
  - Windows Raw Input can distinguish multiple physical keyboards.
  - Existing safe disconnect behavior is retained.

RC1 firmware reports port_count=1, so Port 1 is active and Ports 2-4 are
visible as future-ready but unavailable.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys
import time
from typing import Optional

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from serial.tools import list_ports

from device_manager import DeviceManager
from input_poller import detect_new_input
from mapping_model import (
    ALL_TARGETS,
    ANALOG_STICK,
    MappingModel,
)
from n64_link import (
    ACC_CONTROLLER_PAK,
    ACC_NONE,
    MEMPAK_SIZE_BYTES,
    MSG_ERROR,
    N64Link,
    ProtocolError,
    parse_error,
)

# Status-bar attribution shown on every main-window session
APP_CREDIT_LINE = "Idea: N4t3_D4wgGamer  ·  Created by: ChipVista"


@dataclass
class PortRuntime:
    port_id: int
    model: MappingModel
    supported: bool = False
    last_state: tuple = (0, 0, 0, 0)
    settings_dialog: Optional["PortSettingsDialog"] = None
    card_status: Optional[QLabel] = None
    card_device: Optional[QLabel] = None
    card_state: Optional[QLabel] = None
    card_enabled: Optional[QCheckBox] = None


class PortSettingsDialog(QDialog):
    def __init__(self, main_window, runtime: PortRuntime):
        super().__init__(main_window)
        self.main_window = main_window
        self.runtime = runtime
        self.model = runtime.model

        self.setWindowTitle(
            f"N64 Port {runtime.port_id + 1} Settings"
        )
        self.resize(650, 720)

        layout = QVBoxLayout(self)

        self.support_label = QLabel()
        self.support_label.setWordWrap(True)
        layout.addWidget(self.support_label)

        device_row = QHBoxLayout()
        device_row.addWidget(QLabel("Assigned input device:"))
        self.device_box = QComboBox()
        self.device_box.currentIndexChanged.connect(
            self._device_changed
        )
        device_row.addWidget(self.device_box, 1)

        self.rescan_button = QPushButton("Rescan devices")
        self.rescan_button.clicked.connect(
            self.main_window.rescan_devices
        )
        device_row.addWidget(self.rescan_button)
        layout.addLayout(device_row)

        option_row = QHBoxLayout()

        self.enabled_checkbox = QCheckBox(
            "Enable this N64 controller port"
        )
        self.enabled_checkbox.setChecked(self.model.enabled)
        self.enabled_checkbox.toggled.connect(
            self._enabled_changed
        )
        option_row.addWidget(self.enabled_checkbox)

        option_row.addWidget(QLabel("Accessory (auto):"))
        self.accessory_box = QComboBox()
        self.accessory_box.addItem(
            "None",
            ACC_NONE,
        )
        self.accessory_box.addItem(
            "Controller Pak",
            ACC_CONTROLLER_PAK,
        )
        accessory_index = self.accessory_box.findData(
            self.model.accessory_mode
        )
        if accessory_index >= 0:
            self.accessory_box.setCurrentIndex(accessory_index)
        self.accessory_box.setToolTip(
            "Accessory mode is automatic: Load to Pico sets Controller Pak; Clear sets None."
        )
        self.accessory_box.setEnabled(False)
        option_row.addWidget(self.accessory_box)
        option_row.addStretch()
        layout.addLayout(option_row)

        self.pak_group = QGroupBox(
            "Controller Pak save file"
        )
        pak_layout = QVBoxLayout(self.pak_group)

        pak_row = QHBoxLayout()
        pak_row.addWidget(QLabel("Pak save file:"))

        self.pak_path_edit = QLineEdit(self.model.pak_file_path)
        self.pak_path_edit.setPlaceholderText(
            "Select a 32 KB .mpk / .bin Controller Pak image"
        )
        self.pak_path_edit.textChanged.connect(
            self._pak_path_changed
        )
        pak_row.addWidget(self.pak_path_edit, 1)

        self.pak_browse_button = QPushButton("Browse")
        self.pak_browse_button.clicked.connect(
            self.browse_pak_file
        )
        pak_row.addWidget(self.pak_browse_button)

        self.pak_clear_button = QPushButton("Clear")
        self.pak_clear_button.clicked.connect(
            self.clear_pak_file
        )
        pak_row.addWidget(self.pak_clear_button)

        self.pak_load_button = QPushButton("Load to Pico")
        self.pak_load_button.clicked.connect(
            self.load_pak_to_pico
        )
        pak_row.addWidget(self.pak_load_button)

        self.pak_save_button = QPushButton("Save from Pico")
        self.pak_save_button.clicked.connect(
            self.save_pak_from_pico
        )
        pak_row.addWidget(self.pak_save_button)

        pak_layout.addLayout(pak_row)

        self.pak_status_label = QLabel(
            "Pak status: not mounted"
        )
        self.pak_status_label.setWordWrap(True)
        pak_layout.addWidget(self.pak_status_label)

        layout.addWidget(self.pak_group)

        self.table = QTableWidget(len(ALL_TARGETS), 4)
        self.table.setHorizontalHeaderLabels(
            ["N64 control", "Bound source(s)", "Add", "Clear"]
        )
        self.table.horizontalHeader().setSectionResizeMode(
            0,
            QHeaderView.ResizeToContents,
        )
        self.table.horizontalHeader().setSectionResizeMode(
            1,
            QHeaderView.Stretch,
        )
        self.table.verticalHeader().setVisible(False)

        for row, target in enumerate(ALL_TARGETS):
            target_item = QTableWidgetItem(target)
            target_item.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(row, 0, target_item)

            binding_item = QTableWidgetItem(
                self.model.binding_text(target)
            )
            binding_item.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(row, 1, binding_item)

            bind_button = QPushButton("Add Bind")
            bind_button.clicked.connect(
                lambda _checked=False, name=target:
                self.main_window.start_bind(
                    self.runtime.port_id,
                    name,
                )
            )
            self.table.setCellWidget(row, 2, bind_button)

            clear_button = QPushButton("Clear")
            clear_button.clicked.connect(
                lambda _checked=False, name=target:
                self.clear_target_mapping(name)
            )
            self.table.setCellWidget(row, 3, clear_button)

        layout.addWidget(self.table)

        profile_row = QHBoxLayout()

        save_button = QPushButton("Save Port Profile")
        save_button.clicked.connect(self.save_profile)
        profile_row.addWidget(save_button)

        load_button = QPushButton("Load Port Profile")
        load_button.clicked.connect(self.load_profile)
        profile_row.addWidget(load_button)

        clear_button = QPushButton("Clear Mappings")
        clear_button.clicked.connect(self.clear_mappings)
        profile_row.addWidget(clear_button)

        profile_row.addStretch()
        layout.addLayout(profile_row)

        self.live_state_label = QLabel(
            "Live N64 state: 00 00 00 00"
        )
        self.bind_status_label = QLabel("Binding: idle")
        self.bind_status_label.setWordWrap(True)

        layout.addWidget(self.live_state_label)
        layout.addWidget(self.bind_status_label)

        self.refresh_devices()
        self.set_supported(runtime.supported)

    def set_supported(self, supported: bool):
        self.runtime.supported = supported

        if supported:
            self.support_label.setText(
                "This port is supported by the connected firmware."
            )
        else:
            self.support_label.setText(
                "This port is visible for the future four-port firmware, "
                "but the currently connected firmware does not expose it."
            )

        self.enabled_checkbox.setEnabled(supported)
        self.device_box.setEnabled(supported)
        self.accessory_box.setEnabled(False)
        self.table.setEnabled(supported)
        self.rescan_button.setEnabled(supported)
        self.pak_group.setEnabled(supported)

    def refresh_devices(self):
        selected = self.model.device_id
        self.device_box.blockSignals(True)
        self.device_box.clear()

        selected_index = -1

        for index, device in enumerate(
            self.main_window.device_manager.devices()
        ):
            label = f"{device.name} [{device.kind}]"
            self.device_box.addItem(label, device.device_id)

            if device.device_id == selected:
                selected_index = index

        if selected_index < 0:
            self.device_box.addItem(
                "Previously selected device is unavailable",
                selected,
            )
            selected_index = self.device_box.count() - 1

        self.device_box.setCurrentIndex(selected_index)
        self.device_box.blockSignals(False)

    def refresh_binding_table(self):
        for row, target in enumerate(ALL_TARGETS):
            self.table.item(row, 1).setText(
                self.model.binding_text(target)
            )

    def _accessory_changed(self, index):
        mode = self.accessory_box.itemData(index)

        if mode is None:
            return

        self.model.accessory_mode = int(mode)

        if self.model.accessory_mode == ACC_CONTROLLER_PAK:
            if self.model.pak_file_path:
                self.pak_status_label.setText(
                    "Pak status: Controller Pak selected; click Load to Pico before starting/resetting the N64 game"
                )
                self.clear_binding_status(
                    "Controller Pak selected. Load the .mpk to Pico before starting/resetting the N64 game."
                )
            else:
                self.pak_status_label.setText(
                    "Pak status: Controller Pak selected; choose a 32 KB .mpk file and click Load to Pico"
                )
                self.clear_binding_status(
                    "Controller Pak selected. Choose a .mpk file and click Load to Pico before game start/reset."
                )
        else:
            self.pak_status_label.setText(
                "Pak status: accessory mode None"
            )

            redetecting = self.main_window.request_port_redetect(
                self.runtime.port_id,
                f"Accessory mode set to None on Port {self.runtime.port_id + 1}; briefly reconnecting port",
            )

            if redetecting:
                self.clear_binding_status(
                    "Accessory mode set to None. Port is briefly reconnecting so the console can re-identify."
                )
            else:
                self.clear_binding_status(
                    "Accessory mode set to None"
                )

        self.main_window.update_port_cards()

    def _pak_path_changed(self, text):
        self.model.pak_file_path = str(text or "").strip()
        self.main_window.update_port_cards()

    def refresh_pak_controls(self):
        self.pak_path_edit.blockSignals(True)
        self.pak_path_edit.setText(self.model.pak_file_path)
        self.pak_path_edit.blockSignals(False)

        if self.model.pak_file_path:
            self.pak_status_label.setText(
                "Pak status: save file selected; click Load to Pico to enable Controller Pak"
            )
        else:
            self.pak_status_label.setText(
                "Pak status: not mounted"
            )

    def browse_pak_file(self):
        path, _filter = QFileDialog.getOpenFileName(
            self,
            "Select Controller Pak save file",
            "profiles/",
            "Controller Pak saves (*.mpk);;All files (*)",
        )
        if path:
            self.model.pak_file_path = path
            self.refresh_pak_controls()
            self.clear_binding_status(f"Selected Pak file: {path}; click Load to Pico to enable Controller Pak")
            self.main_window.update_port_cards()

    def load_pak_to_pico(self):
        if not self.main_window.link:
            QMessageBox.warning(
                self,
                "Bridge not connected",
                "Connect to the Bridge Pico before loading a Controller Pak.",
            )
            return

        path = self.model.pak_file_path.strip()

        if not path:
            self.browse_pak_file()
            path = self.model.pak_file_path.strip()
            if not path:
                return

        pak_path = Path(path)

        if not pak_path.exists():
            QMessageBox.warning(
                self,
                "Pak file not found",
                f"Could not find:\n{path}",
            )
            return

        try:
            size = pak_path.stat().st_size
        except OSError as error:
            QMessageBox.critical(
                self,
                "Pak file error",
                f"Could not read file size:\n{error}",
            )
            return

        if size != MEMPAK_SIZE_BYTES:
            QMessageBox.warning(
                self,
                "Invalid Pak size",
                "Controller Pak image must be exactly "
                f"{MEMPAK_SIZE_BYTES} bytes.\n\n"
                f"Selected file size: {size} bytes",
            )
            return

        self.pak_load_button.setEnabled(False)
        self.pak_status_label.setText(
            "Pak status: uploading 32 KB image to Pico..."
        )
        self.clear_binding_status("Uploading Controller Pak to Pico...")
        QApplication.processEvents()

        try:
            self.main_window.link.upload_pak_file(
                self.runtime.port_id,
                str(pak_path),
            )
        except Exception as error:
            self.pak_status_label.setText("Pak status: upload failed")
            QMessageBox.critical(
                self,
                "Controller Pak upload failed",
                str(error),
            )
            self.clear_binding_status(f"Pak upload failed: {error}")
            return
        finally:
            self.pak_load_button.setEnabled(True)

        self.model.accessory_mode = ACC_CONTROLLER_PAK
        accessory_index = self.accessory_box.findData(ACC_CONTROLLER_PAK)
        if accessory_index >= 0:
            self.accessory_box.blockSignals(True)
            self.accessory_box.setCurrentIndex(accessory_index)
            self.accessory_box.blockSignals(False)

        # Keep the controller port continuously connected after mounting a
        # Controller Pak. A real Controller Pak insertion does not make the
        # whole controller disappear; only the accessory-present status changes.
        # The normal GUI tick will keep sending INPUT_STATE with connected=1
        # and accessory_mode=Controller Pak, while the firmware reports the
        # 05 00 03 -> 05 00 01 identity transition.
        self.pak_status_label.setText(
            "Pak status: mounted/uploaded to Pico RAM. Port remains connected; reset/power-cycle the N64 game so it can identify the Controller Pak."
        )
        self.clear_binding_status(
            f"Loaded Controller Pak to Port {self.runtime.port_id + 1}: {pak_path}. Port stayed enabled; reset/power-cycle the N64 game before testing saves."
        )

        self.main_window.statusBar().showMessage(
            f"Controller Pak loaded to Port {self.runtime.port_id + 1}"
        )
        self.main_window.update_port_cards()

    def save_pak_from_pico(self):
        if not self.main_window.link:
            QMessageBox.warning(
                self,
                "Bridge not connected",
                "Connect to the Bridge Pico before saving Controller Pak data.",
            )
            return

        path = self.model.pak_file_path.strip()

        if not path:
            QMessageBox.warning(
                self,
                "No Pak file selected",
                "Select or load a 32 KB Controller Pak file before saving.",
            )
            return

        pak_path = Path(path)

        if not pak_path.exists():
            QMessageBox.warning(
                self,
                "Pak file not found",
                f"Could not find:\n{path}",
            )
            return

        try:
            image = bytearray(pak_path.read_bytes())
        except OSError as error:
            QMessageBox.critical(
                self,
                "Pak file error",
                f"Could not read Pak file:\n{error}",
            )
            return

        if len(image) != MEMPAK_SIZE_BYTES:
            QMessageBox.warning(
                self,
                "Invalid Pak size",
                "Controller Pak image must be exactly "
                f"{MEMPAK_SIZE_BYTES} bytes.\n\n"
                f"Selected file size: {len(image)} bytes",
            )
            return

        self.pak_save_button.setEnabled(False)
        self.pak_status_label.setText(
            "Pak status: requesting dirty chunks from Pico..."
        )
        self.clear_binding_status("Saving dirty Controller Pak chunks from Pico...")
        QApplication.processEvents()

        try:
            chunks = self.main_window.link.collect_pak_dirty_chunks(
                self.runtime.port_id,
                timeout=2.0,
            )
        except Exception as error:
            self.pak_status_label.setText("Pak status: save failed")
            QMessageBox.critical(
                self,
                "Controller Pak save failed",
                str(error),
            )
            self.clear_binding_status(f"Pak save failed: {error}")
            return
        finally:
            self.pak_save_button.setEnabled(True)

        if not chunks:
            self.pak_status_label.setText(
                "Pak status: no dirty chunks to save"
            )
            self.clear_binding_status(
                "No Controller Pak changes reported by Pico"
            )
            return

        try:
            for offset, data in chunks.items():
                end = offset + len(data)
                if offset < 0 or end > MEMPAK_SIZE_BYTES:
                    raise ValueError(
                        f"Invalid dirty chunk range: {offset}..{end}"
                    )
                image[offset:end] = data

            pak_path.write_bytes(image)

            self.main_window.link.send_pak_flush_ack(
                self.runtime.port_id
            )
        except Exception as error:
            self.pak_status_label.setText("Pak status: save failed")
            QMessageBox.critical(
                self,
                "Controller Pak save failed",
                str(error),
            )
            self.clear_binding_status(f"Pak save failed: {error}")
            return

        self.pak_status_label.setText(
            f"Pak status: saved {len(chunks)} dirty chunk(s) to file"
        )
        self.clear_binding_status(
            f"Saved {len(chunks)} Controller Pak dirty chunk(s): {pak_path}"
        )
        self.main_window.statusBar().showMessage(
            f"Controller Pak saved from Port {self.runtime.port_id + 1}"
        )
        self.main_window.update_port_cards()

    def clear_pak_file(self):
        self.model.pak_file_path = ""
        self.model.accessory_mode = ACC_NONE

        accessory_index = self.accessory_box.findData(ACC_NONE)
        if accessory_index >= 0:
            self.accessory_box.blockSignals(True)
            self.accessory_box.setCurrentIndex(accessory_index)
            self.accessory_box.blockSignals(False)

        self.refresh_pak_controls()

        redetecting = self.main_window.request_port_redetect(
            self.runtime.port_id,
            f"Controller Pak cleared on Port {self.runtime.port_id + 1}; briefly reconnecting port",
        )

        if redetecting:
            self.clear_binding_status(
                "Controller Pak file cleared; accessory mode set to None. Port is briefly reconnecting."
            )
        else:
            self.clear_binding_status(
                "Controller Pak file cleared; accessory mode set to None"
            )

        self.main_window.update_port_cards()

    def _device_changed(self, index):
        device_id = self.device_box.itemData(index)
        if not device_id:
            return

        new_device_id = str(device_id)
        old_device_id = self.model.device_id

        if new_device_id == old_device_id:
            return

        if self.model.bindings:
            answer = QMessageBox.question(
                self,
                "Change input device?",
                "Changing the assigned input device will clear all "
                "current mappings for this N64 port. Continue?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )

            if answer != QMessageBox.Yes:
                old_index = self.device_box.findData(old_device_id)
                if old_index >= 0:
                    self.device_box.blockSignals(True)
                    self.device_box.setCurrentIndex(old_index)
                    self.device_box.blockSignals(False)
                return

        if self.main_window.binding_port == self.runtime.port_id:
            self.main_window.cancel_binding(
                "Binding cancelled because the input device changed"
            )

        self.model.change_device(
            new_device_id,
            clear_bindings=True,
        )
        self.runtime.last_state = (0, 0, 0, 0)
        self.main_window.previous_snapshot = (
            self.main_window.device_manager.snapshot(
                self.main_window.held_keys
            )
        )
        self.refresh_binding_table()
        self.clear_binding_status(
            "Input device changed; all mappings cleared"
        )
        self.main_window.update_port_cards()

    def _enabled_changed(self, enabled):
        self.main_window.set_port_enabled(
            self.runtime.port_id,
            bool(enabled),
        )

    def set_live_state(self, state):
        buttons0, buttons1, stick_x, stick_y = state
        self.live_state_label.setText(
            "Live N64 state: "
            f"{buttons0:02X} {buttons1:02X} "
            f"{stick_x & 0xFF:02X} {stick_y & 0xFF:02X} "
            f"(x={stick_x:+d}, y={stick_y:+d})"
        )

    def show_binding(self, target):
        self.bind_status_label.setText(
            f"Binding {target}: activate a control on "
            f"{self.main_window.device_manager.device_name(self.model.device_id)}"
        )

    def clear_binding_status(self, message="Binding: idle"):
        self.bind_status_label.setText(message)

    def save_profile(self):
        suggested = (
            f"profiles/port_{self.runtime.port_id + 1}.json"
        )
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "Save port profile",
            suggested,
            "JSON profiles (*.json)",
        )
        if path:
            self.model.save(path)
            self.clear_binding_status(f"Saved {path}")

    def load_profile(self):
        path, _filter = QFileDialog.getOpenFileName(
            self,
            "Load port profile",
            "profiles/",
            "JSON profiles (*.json)",
        )
        if not path:
            return

        self.model.load(path)
        self.enabled_checkbox.setChecked(self.model.enabled)

        accessory_index = self.accessory_box.findData(
            self.model.accessory_mode
        )
        if accessory_index >= 0:
            self.accessory_box.setCurrentIndex(accessory_index)

        self.refresh_devices()
        self.refresh_binding_table()
        self.refresh_pak_controls()
        self.clear_binding_status(f"Loaded {path}")
        self.main_window.update_port_cards()

    def clear_target_mapping(self, target):
        self.model.clear_binding(target)
        self.refresh_binding_table()
        self.clear_binding_status(f"Cleared mapping for {target}")

    def clear_mappings(self):
        self.model.clear_all_bindings()
        self.refresh_binding_table()
        self.clear_binding_status("All mappings cleared")

    def closeEvent(self, event):
        if self.runtime.settings_dialog is self:
            self.runtime.settings_dialog = None
        super().closeEvent(event)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle(
            "N64 USB Controller Bridge"
        )
        self.resize(900, 660)
        self.setFocusPolicy(Qt.StrongFocus)

        self.device_manager = DeviceManager()
        self.link: Optional[N64Link] = None
        self.held_keys = set()

        # Prevent Space from activating a focused Qt button/checkbox/combo.
        # The same physical key still reaches Raw Input, and combined-keyboard
        # mode is forwarded into held_keys by eventFilter below.
        QApplication.instance().installEventFilter(self)

        self.binding_port: Optional[int] = None
        self.binding_target: Optional[str] = None

        self.ports = [
            PortRuntime(
                port_id=port_id,
                model=MappingModel(
                    port_id=port_id,
                    enabled=False,
                ),
            )
            for port_id in range(4)
        ]

        self.previous_snapshot = (
            self.device_manager.snapshot(self.held_keys)
        )

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)

        connection_row = QHBoxLayout()

        connection_row.addWidget(QLabel("Bridge COM port:"))

        self.com_port_box = QComboBox()
        self.refresh_serial_ports()
        connection_row.addWidget(self.com_port_box)

        rescan_ports_button = QPushButton("Rescan COM ports")
        rescan_ports_button.clicked.connect(
            self.refresh_serial_ports
        )
        connection_row.addWidget(rescan_ports_button)

        self.connect_button = QPushButton("Connect")
        self.connect_button.clicked.connect(
            self.toggle_connection
        )
        connection_row.addWidget(self.connect_button)

        connection_row.addStretch()
        layout.addLayout(connection_row)

        self.link_label = QLabel(
            "Pico link: not connected"
        )
        self.firmware_label = QLabel(
            "Firmware: unknown | ports: unknown | capabilities: unknown"
        )
        self.device_backend_label = QLabel()

        layout.addWidget(self.link_label)
        layout.addWidget(self.firmware_label)
        layout.addWidget(self.device_backend_label)

        rescan_devices_button = QPushButton(
            "Rescan keyboards and gamepads"
        )
        rescan_devices_button.clicked.connect(
            self.rescan_devices
        )
        layout.addWidget(rescan_devices_button)

        port_grid = QGridLayout()

        for port_id, runtime in enumerate(self.ports):
            card = QGroupBox(f"N64 Port {port_id + 1}")
            card_layout = QVBoxLayout(card)

            runtime.card_status = QLabel(
                "Firmware support: waiting for HELLO"
            )
            runtime.card_device = QLabel(
                "Device: Combined keyboard (GUI focus)"
            )
            runtime.card_state = QLabel(
                "State: 00 00 00 00"
            )

            runtime.card_enabled = QCheckBox("Enable this port")
            runtime.card_enabled.toggled.connect(
                lambda checked=False, pid=port_id:
                self.set_port_enabled(pid, checked)
            )

            open_button = QPushButton("Open Port Settings")
            open_button.clicked.connect(
                lambda _checked=False, pid=port_id:
                self.open_port_settings(pid)
            )

            card_layout.addWidget(runtime.card_status)
            card_layout.addWidget(runtime.card_device)
            card_layout.addWidget(runtime.card_state)
            card_layout.addWidget(runtime.card_enabled)
            card_layout.addWidget(open_button)

            port_grid.addWidget(
                card,
                port_id // 2,
                port_id % 2,
            )

        layout.addLayout(port_grid)


        self.statusBar().showMessage(
            "Connect the Bridge Pico. A binary HELLO handshake "
            "will determine available ports."
        )

        self.creator_label = QLabel(APP_CREDIT_LINE)
        self.creator_label.setObjectName("appCreditLabel")
        self.creator_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.creator_label.setStyleSheet("padding-right: 12px;")
        self.creator_label.setToolTip(APP_CREDIT_LINE)
        self.statusBar().addPermanentWidget(self.creator_label)

        # Supervisor-approved latency test:
        # 4 ms GUI tick ~= 250 Hz desktop update loop.
        # This is a test-branch setting, not the default spec setting.
        self.input_tick_interval_ms = 4
        self._send_stats_started = time.monotonic()
        self._send_stats_packets = 0
        self._send_stats_errors = 0

        self.tick_timer = QTimer(self)
        self.tick_timer.timeout.connect(self.tick)
        self.tick_timer.start(self.input_tick_interval_ms)

        self.apply_port_support(0)
        self.update_device_backend_label()
        self.update_port_cards()

        QTimer.singleShot(
            0,
            lambda: self.setFocus(Qt.OtherFocusReason),
        )

    def eventFilter(self, watched, event):
        """Key routing for the GUI.

        Two distinct cases:

        1. While a bind is active (binding_port set): swallow EVERY key so it
           cannot reach the focused table/combo (which would otherwise treat
           letters as cell-search and arrows as navigation - the "selection
           jumps" bug). For a combined-keyboard port, capture the first key as
           the binding here. For raw-keyboard / gamepad ports, the actual
           capture happens in tick() via detect_new_input, but we still swallow
           the key so the table never moves.

        2. When NOT binding: only swallow Space / arrows / Enter so a focused
           button or combo box isn't accidentally toggled. Other keys pass
           through normally.
        """
        if event.type() in (QEvent.KeyPress, QEvent.KeyRelease):
            key = event.key()

            # --- Case 1: a bind is in progress ---
            if self.binding_port is not None:
                if event.type() == QEvent.KeyPress and not event.isAutoRepeat():
                    if key == Qt.Key_Escape:
                        self.cancel_binding()
                    else:
                        runtime = self.ports[self.binding_port]
                        if runtime.model.device_id == "combined-keyboard":
                            # Combined keyboard binds immediately from Qt.
                            self.assign_binding(f"kb:{key}")
                        else:
                            # Raw-keyboard / gamepad: also feed held_keys so a
                            # combined fallback stays consistent; real capture
                            # is in tick(). Either way, do not let the key reach
                            # the table.
                            self.held_keys.add(key)
                elif (
                    event.type() == QEvent.KeyRelease
                    and not event.isAutoRepeat()
                ):
                    self.held_keys.discard(key)

                # Swallow the key entirely during binding.
                event.accept()
                return True

            # --- Case 2: not binding - only guard nav/activation keys ---
            is_nav_key = key in (
                Qt.Key_Space, Qt.Key_Up, Qt.Key_Down,
                Qt.Key_Left, Qt.Key_Right, Qt.Key_Enter, Qt.Key_Return,
            )
            if is_nav_key:
                if event.type() == QEvent.KeyPress:
                    if not event.isAutoRepeat():
                        self.held_keys.add(key)
                elif not event.isAutoRepeat():
                    self.held_keys.discard(key)

                event.accept()
                return True

        return super().eventFilter(watched, event)

    def changeEvent(self, event):
        if (
            event.type() == QEvent.ActivationChange
            and not self.isActiveWindow()
        ):
            self.held_keys.clear()
        super().changeEvent(event)

    def closeEvent(self, event):
        self.disconnect_bridge(notify_pico=True)
        self.device_manager.close()
        event.accept()

    def refresh_serial_ports(self):
        previous = self.com_port_box.currentText()
        self.com_port_box.clear()

        ports = [port.device for port in list_ports.comports()]
        self.com_port_box.addItems(ports)

        if previous in ports:
            self.com_port_box.setCurrentText(previous)

    def update_device_backend_label(self):
        if self.device_manager.raw_keyboard_available:
            count = len(
                self.device_manager.raw_keyboards.devices()
            )
            self.device_backend_label.setText(
                f"Physical-keyboard Raw Input: ready "
                f"({count} keyboard device(s))"
            )
        else:
            error = (
                self.device_manager.raw_keyboard_error
                or "not available"
            )
            self.device_backend_label.setText(
                f"Physical-keyboard Raw Input: {error}"
            )

    def rescan_devices(self):
        self.device_manager.rescan()
        self.previous_snapshot = (
            self.device_manager.snapshot(self.held_keys)
        )

        for runtime in self.ports:
            if runtime.settings_dialog:
                runtime.settings_dialog.refresh_devices()

        self.update_device_backend_label()
        self.update_port_cards()
        self.statusBar().showMessage("Input devices rescanned")

    def _sync_port_enable_widgets(self, runtime):
        wanted_enabled = bool(runtime.supported)
        wanted_checked = (
            bool(runtime.model.enabled)
            if runtime.supported
            else False
        )

        if runtime.card_enabled:
            if runtime.card_enabled.isEnabled() != wanted_enabled:
                runtime.card_enabled.setEnabled(wanted_enabled)

            if runtime.card_enabled.isChecked() != wanted_checked:
                runtime.card_enabled.blockSignals(True)
                runtime.card_enabled.setChecked(wanted_checked)
                runtime.card_enabled.blockSignals(False)

        if runtime.settings_dialog:
            checkbox = runtime.settings_dialog.enabled_checkbox

            if checkbox.isEnabled() != wanted_enabled:
                checkbox.setEnabled(wanted_enabled)

            if checkbox.isChecked() != wanted_checked:
                checkbox.blockSignals(True)
                checkbox.setChecked(wanted_checked)
                checkbox.blockSignals(False)

    def request_port_redetect(self, port_id, message=""):
        runtime = self.ports[port_id]

        if (
            not self.link
            or not runtime.supported
            or not runtime.model.enabled
        ):
            return False

        runtime.model.enabled = False
        self._sync_port_enable_widgets(runtime)
        self.update_port_cards()

        self.statusBar().showMessage(
            message
            or f"Port {port_id + 1}: briefly disconnected for console re-detect"
        )

        def restore_port():
            if not self.link or not runtime.supported:
                return

            runtime.model.enabled = True
            self._sync_port_enable_widgets(runtime)
            self.update_port_cards()
            self.statusBar().showMessage(
                f"Port {port_id + 1}: re-enabled; console should re-identify"
            )

            if runtime.settings_dialog:
                runtime.settings_dialog.clear_binding_status(
                    "Port re-enabled. If the game does not detect the Pak, reset/restart the game."
                )

        QTimer.singleShot(1000, restore_port)
        return True

    def set_port_enabled(self, port_id, enabled):
        runtime = self.ports[port_id]
        runtime.model.enabled = bool(enabled) if runtime.supported else False
        self._sync_port_enable_widgets(runtime)
        self.update_port_cards()

    def apply_port_support(self, port_count):
        for runtime in self.ports:
            supported = runtime.port_id < port_count
            runtime.supported = supported

            if not supported:
                runtime.model.enabled = False

            if runtime.settings_dialog:
                runtime.settings_dialog.set_supported(supported)

            self._sync_port_enable_widgets(runtime)

        self.update_port_cards()

    def update_port_cards(self):
        for runtime in self.ports:
            if runtime.card_status:
                if runtime.supported:
                    enabled = (
                        "enabled"
                        if runtime.model.enabled
                        else "disabled by user"
                    )
                    runtime.card_status.setText(
                        f"Firmware support: available ({enabled})"
                    )
                else:
                    runtime.card_status.setText(
                        "Firmware support: unavailable in current build"
                    )

            if runtime.card_device:
                runtime.card_device.setText(
                    "Device: "
                    + self.device_manager.device_name(
                        runtime.model.device_id
                    )
                )

            if runtime.card_state:
                b0, b1, x, y = runtime.last_state
                runtime.card_state.setText(
                    f"State: {b0:02X} {b1:02X} "
                    f"{x & 0xFF:02X} {y & 0xFF:02X}"
                )

    def open_port_settings(self, port_id):
        runtime = self.ports[port_id]

        if runtime.settings_dialog is None:
            runtime.settings_dialog = PortSettingsDialog(
                self,
                runtime,
            )

        runtime.settings_dialog.refresh_devices()
        runtime.settings_dialog.refresh_binding_table()
        runtime.settings_dialog.set_supported(runtime.supported)
        runtime.settings_dialog.show()
        runtime.settings_dialog.raise_()
        runtime.settings_dialog.activateWindow()

    def start_bind(self, port_id, target):
        runtime = self.ports[port_id]

        if not runtime.supported:
            self.statusBar().showMessage(
                f"Port {port_id + 1} is not supported "
                "by the connected firmware."
            )
            return

        self.binding_port = port_id
        self.binding_target = target
        self.previous_snapshot = (
            self.device_manager.snapshot(self.held_keys)
        )

        if runtime.settings_dialog:
            runtime.settings_dialog.show_binding(target)

        if runtime.model.device_id == "combined-keyboard":
            self.setFocus(Qt.OtherFocusReason)

        self.statusBar().showMessage(
            f"Binding Port {port_id + 1} {target}"
        )

    def cancel_binding(self, message="Binding cancelled"):
        if self.binding_port is not None:
            dialog = self.ports[
                self.binding_port
            ].settings_dialog
            if dialog:
                dialog.clear_binding_status(message)

        self.binding_port = None
        self.binding_target = None
        self.statusBar().showMessage(message)

    def assign_binding(self, source):
        if (
            self.binding_port is None
            or self.binding_target is None
        ):
            return

        runtime = self.ports[self.binding_port]
        runtime.model.add_binding(self.binding_target, source)

        if runtime.settings_dialog:
            runtime.settings_dialog.refresh_binding_table()
            runtime.settings_dialog.clear_binding_status(
                f"Added bind {self.binding_target} <- {source}"
            )

        self.statusBar().showMessage(
            f"Port {self.binding_port + 1}: "
            f"{self.binding_target} <- {source}"
        )
        self.binding_port = None
        self.binding_target = None

    def keyPressEvent(self, event):
        # Binding capture and nav-key handling are done in eventFilter (which
        # sees keys before any focused widget). This handler only tracks plain
        # held keys that the filter let through while NOT binding.
        if event.isAutoRepeat():
            return
        if self.binding_port is None:
            self.held_keys.add(event.key())

    def keyReleaseEvent(self, event):
        if not event.isAutoRepeat():
            self.held_keys.discard(event.key())

    def toggle_connection(self):
        if self.link:
            self.disconnect_bridge(notify_pico=True)
            return

        port = self.com_port_box.currentText()
        if not port:
            self.statusBar().showMessage(
                "No COM port selected"
            )
            return

        self.connect_button.setEnabled(False)
        self.link_label.setText(
            f"Pico link: opening {port} and waiting for HELLO..."
        )
        QApplication.processEvents()

        try:
            link = N64Link(port)
            self.link = link
            self._reset_send_stats()

            hello = link.hello_info
            self.connect_button.setText("Disconnect")
            self.link_label.setText(
                f"Pico link: connected on {port}"
            )
            self.firmware_label.setText(
                f"Firmware: {hello.firmware_major}."
                f"{hello.firmware_minor} | "
                f"ports: {hello.port_count} | "
                f"capabilities: 0x{hello.capabilities:08X}"
            )
            self.apply_port_support(hello.port_count)
            self.statusBar().showMessage(
                "Binary HELLO handshake passed"
            )

        except Exception as error:
            self.link = None
            self.apply_port_support(0)
            self.link_label.setText(
                f"Pico link: connection failed - {error}"
            )
            self.statusBar().showMessage(
                f"Connection failed: {error}"
            )

        finally:
            self.connect_button.setEnabled(True)

    def disconnect_bridge(self, notify_pico=True):
        link = self.link
        self.link = None
        self.held_keys.clear()
        self.cancel_binding("Binding idle")

        if link:
            try:
                if notify_pico and getattr(
                    link.ser,
                    "is_open",
                    False,
                ):
                    supported_ports = min(
                        link.port_count,
                        len(self.ports),
                    )

                    for _repeat in range(3):
                        for port_id in range(supported_ports):
                            link.send_input_state(
                                port_id,
                                False,
                                0,
                                0,
                                0,
                                0,
                                ACC_NONE,
                            )
                        try:
                            link.ser.flush()
                        except Exception:
                            pass
                        time.sleep(0.03)

                    time.sleep(0.05)

            except Exception:
                pass

            finally:
                link.close()

        self.connect_button.setText("Connect")
        self.link_label.setText(
            "Pico link: not connected"
        )
        self.firmware_label.setText(
            "Firmware: unknown | ports: unknown | "
            "capabilities: unknown"
        )
        self.apply_port_support(0)

    def _process_link_events(self):
        if not self.link:
            return

        for packet in self.link.drain_events():
            if packet.msg_type == MSG_ERROR:
                try:
                    error = parse_error(packet)
                    self.statusBar().showMessage(
                        f"Pico protocol error: {error}"
                    )
                except Exception:
                    self.statusBar().showMessage(
                        "Malformed ERROR packet from Pico"
                    )

    def _reset_send_stats(self):
        self._send_stats_started = time.monotonic()
        self._send_stats_packets = 0
        self._send_stats_errors = 0

    def _update_send_stats(self):
        now = time.monotonic()
        elapsed = now - self._send_stats_started

        if elapsed < 5.0:
            return

        packets_per_second = self._send_stats_packets / elapsed

        self.statusBar().showMessage(
            "250 Hz : "
            f"timer={self.input_tick_interval_ms} ms, "
            f"actual={packets_per_second:.1f} INPUT_STATE packets/s, "
            f"errors={self._send_stats_errors}"
        )

        self._reset_send_stats()

    def _update_link_health(self):
        if not self.link:
            return

        try:
            status = self.link.status_snapshot()
            if not isinstance(status, dict):
                return

            healthy = bool(status.get("healthy", False))
            port_status = status.get("port_status", (0, 0, 0, 0))

            if healthy:
                port_bits = ", ".join(
                    f"P{index + 1}=0x{value:02X}"
                    for index, value in enumerate(port_status)
                )
                self.link_label.setText(
                    f"Pico link: healthy | {port_bits}"
                )
            else:
                detail = (
                    status.get("reader_error")
                    or "heartbeat response missing"
                )
                self.link_label.setText(
                    f"Pico link: unhealthy - {detail}"
                )

        except Exception:
            return

    def tick(self):
        snapshot = self.device_manager.snapshot(
            self.held_keys
        )

        if (
            self.binding_port is not None
            and self.binding_target is not None
        ):
            runtime = self.ports[self.binding_port]
            source = detect_new_input(
                self.previous_snapshot,
                snapshot,
                runtime.model.device_id,
            )

            if source:
                if (
                    self.binding_target in ANALOG_STICK
                    and (":+" in source or ":-" in source)
                ):
                    source = source.rsplit(":", 1)[0]

                self.assign_binding(source)

        self.previous_snapshot = snapshot

        for runtime in self.ports:
            state = runtime.model.build_state(snapshot)
            runtime.last_state = state

            if runtime.settings_dialog:
                runtime.settings_dialog.set_live_state(state)

            if (
                self.link
                and runtime.supported
            ):
                buttons0, buttons1, stick_x, stick_y = state
                try:
                    self.link.send_input_state(
                        runtime.port_id,
                        runtime.model.enabled,
                        buttons0,
                        buttons1,
                        stick_x,
                        stick_y,
                        runtime.model.accessory_mode,
                    )
                    self._send_stats_packets += 1
                except (ProtocolError, OSError, ValueError) as error:
                    self._send_stats_errors += 1
                    self.statusBar().showMessage(
                        f"Port {runtime.port_id + 1} send error: {error}"
                    )
                except Exception as error:
                    self._send_stats_errors += 1
                    self.link_label.setText(
                        f"Pico link: ERROR {error}"
                    )
                    self.disconnect_bridge(
                        notify_pico=False
                    )
                    break

        self._process_link_events()
        self._update_link_health()
        self._update_send_stats()
        self.update_port_cards()


if __name__ == "__main__":
    application = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(application.exec())

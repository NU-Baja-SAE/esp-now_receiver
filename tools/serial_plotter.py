"""
Live serial plotter for ESP-NOW receiver.

Expects lines from COM8 in the format:
    KEY=VALUE\n
where KEY is one of the CAN channel names (case-insensitive) and VALUE is a number.

Install dependencies:
    pip install pyqtgraph pyserial PyQt6

Run:
    python tools/serial_plotter.py
    python tools/serial_plotter.py --port COM8 --baud 115200
"""

import sys
import argparse
import threading
import collections
import time
import re
import csv
import os
from datetime import datetime

import serial
import pyqtgraph as pg
from pyqtgraph.Qt import QtWidgets, QtCore

# ── CAN channel definitions (mirrors CanDatabase.h) ──────────────────────────

CAN_CHANNELS = [
    "ENGINE_RPM",
    "SECONDARY_RPM",
    "MODE",
    "STATUS",
    "TEMPERATURE",
    "FUEL_LEVEL",
    "LINEAR_SPEED",
    "BRAKE_POT",
    "FRONT_WHEELS",
    "MOTOR_SETPOINT",
    "MOTOR_POSITION",
]

KEY_ALIASES = {
    "SPEED_MPH": "LINEAR_SPEED",
}

HISTORY = 500       # samples kept per channel
MAX_PLOTS = 4       # max simultaneous subplots
COLORS = [
    "#e74c3c", "#3498db", "#2ecc71", "#f39c12", "#9b59b6",
    "#1abc9c", "#e67e22", "#34495e", "#e91e63", "#00bcd4",
    "#8bc34a", "#ff5722", "#607d8b",
]
CHANNEL_COLOR = {ch: COLORS[i % len(COLORS)] for i, ch in enumerate(CAN_CHANNELS)}


# ── Serial reader thread ──────────────────────────────────────────────────────

def _open_csv(port: str) -> tuple[object, csv.DictWriter]:
    os.makedirs("logs", exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_port = port.replace("/", "_").replace("\\", "_")
    path = os.path.join("logs", f"espnow_{safe_port}_{stamp}.csv")
    f = open(path, "w", newline="", buffering=1)
    writer = csv.DictWriter(f, fieldnames=["time_s", "channel", "value"])
    writer.writeheader()
    print(f"[csv] logging to {path}")
    return f, writer


class SerialReader(threading.Thread):
    def __init__(self, port, baud, buffers, lock, csv_writer, csv_lock):
        super().__init__(daemon=True)
        self.port = port
        self.baud = baud
        self.buffers = buffers
        self.lock = lock
        self.csv_writer = csv_writer
        self.csv_lock = csv_lock
        self.connected = False
        self.error_msg = ""
        self._t0 = time.monotonic()
        self._pat = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)$")

    def run(self):
        while True:
            try:
                with serial.Serial(self.port, self.baud, timeout=1) as ser:
                    self.connected = True
                    self.error_msg = ""
                    while True:
                        raw = ser.readline()
                        if not raw:
                            continue
                        line = raw.decode("utf-8", errors="replace").strip()
                        m = self._pat.match(line)
                        if not m:
                            continue
                        key = KEY_ALIASES.get(m.group(1).upper(), m.group(1).upper())
                        try:
                            value = float(m.group(2))
                        except ValueError:
                            continue
                        now = time.monotonic()
                        with self.lock:
                            if key in self.buffers:
                                self.buffers[key].append((now, value))
                        with self.csv_lock:
                            self.csv_writer.writerow({
                                "time_s":  f"{now - self._t0:.4f}",
                                "channel": key,
                                "value":   value,
                            })
            except serial.SerialException as e:
                self.connected = False
                self.error_msg = str(e)
                time.sleep(2)


# ── Plot panel (one per subplot row) ─────────────────────────────────────────

class PlotPanel:
    """One pyqtgraph PlotWidget that can hold multiple channels."""

    def __init__(self, index: int):
        self.index = index
        self.widget = pg.PlotWidget()
        self.widget.showGrid(x=True, y=True, alpha=0.3)
        self.widget.setLabel("bottom", "Time (s)")
        self.widget.setLabel("left", "Value")
        self.widget.addLegend(offset=(10, 10))
        self.curves: dict[str, pg.PlotDataItem] = {}   # channel → curve

    def add_channel(self, ch: str):
        if ch in self.curves:
            return
        pen = pg.mkPen(CHANNEL_COLOR[ch], width=2)
        self.curves[ch] = self.widget.plot([], [], name=ch, pen=pen)

    def remove_channel(self, ch: str):
        if ch not in self.curves:
            return
        self.widget.removeItem(self.curves.pop(ch))
        # rebuild legend
        self.widget.addLegend(offset=(10, 10))

    def update(self, ch: str, xs, ys):
        if ch in self.curves:
            self.curves[ch].setData(xs, ys)

    def is_empty(self):
        return len(self.curves) == 0


# ── Channel row widget (checkbox + plot-selector combo) ──────────────────────

class ChannelRow(QtWidgets.QWidget):
    """One row in the sidebar: [checkbox] [label] [plot combo]"""

    def __init__(self, ch: str, num_plots: int, on_change):
        super().__init__()
        self._ch = ch
        self._on_change = on_change

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 1, 0, 1)
        layout.setSpacing(4)

        color = CHANNEL_COLOR[ch]
        self.checkbox = QtWidgets.QCheckBox()
        self.checkbox.stateChanged.connect(self._changed)
        layout.addWidget(self.checkbox)

        lbl = QtWidgets.QLabel(ch)
        lbl.setStyleSheet(f"color: {color}; font-weight: bold; font-size: 11px;")
        lbl.setMinimumWidth(110)
        layout.addWidget(lbl, stretch=1)

        self.combo = QtWidgets.QComboBox()
        self.combo.setFixedWidth(52)
        self._populate_combo(num_plots)
        self.combo.currentIndexChanged.connect(self._changed)
        layout.addWidget(self.combo)

    def _populate_combo(self, num_plots: int):
        self.combo.blockSignals(True)
        self.combo.clear()
        for i in range(1, num_plots + 1):
            self.combo.addItem(f"P{i}")
        self.combo.blockSignals(False)

    def update_num_plots(self, num_plots: int):
        current = self.combo.currentIndex()
        self._populate_combo(num_plots)
        self.combo.setCurrentIndex(min(current, num_plots - 1))

    def is_enabled(self) -> bool:
        return self.checkbox.isChecked()

    def plot_index(self) -> int:
        return self.combo.currentIndex()   # 0-based

    def _changed(self, _=None):
        self._on_change(self._ch)


# ── Main window ──────────────────────────────────────────────────────────────

class PlotWindow(QtWidgets.QMainWindow):
    def __init__(self, port: str, baud: int):
        super().__init__()
        self.setWindowTitle(f"ESP-NOW Live Plotter  —  {port} @ {baud}")
        self.resize(1300, 800)

        self.lock = threading.Lock()
        self.buffers = {ch: collections.deque(maxlen=HISTORY) for ch in CAN_CHANNELS}
        self.t0: float | None = None   # time of first sample received

        self._num_plots = 2
        self._panels: list[PlotPanel] = []
        self._rows: dict[str, ChannelRow] = {}

        self._build_ui()
        self._rebuild_panels()

        self._csv_file, csv_writer = _open_csv(port)
        self._csv_lock = threading.Lock()
        self.reader = SerialReader(port, baud, self.buffers, self.lock, csv_writer, self._csv_lock)
        self.reader.start()

        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self._refresh)
        self.timer.start(50)

    # ── UI ────────────────────────────────────────────────────────────────────

    def _build_ui(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QHBoxLayout(central)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(6)

        # ── Left sidebar ──────────────────────────────────────────────────────
        sidebar = QtWidgets.QWidget()
        sidebar.setFixedWidth(210)
        sidebar_layout = QtWidgets.QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(4, 4, 4, 4)
        sidebar_layout.setSpacing(2)

        # Plot count spinner
        spin_row = QtWidgets.QHBoxLayout()
        spin_row.addWidget(QtWidgets.QLabel("Subplots:"))
        self.spin_plots = QtWidgets.QSpinBox()
        self.spin_plots.setRange(1, MAX_PLOTS)
        self.spin_plots.setValue(self._num_plots)
        self.spin_plots.valueChanged.connect(self._on_num_plots_changed)
        spin_row.addWidget(self.spin_plots)
        sidebar_layout.addLayout(spin_row)

        sidebar_layout.addWidget(_hline())

        hdr = QtWidgets.QHBoxLayout()
        hdr.addWidget(QtWidgets.QLabel("<b>Channel</b>"), stretch=1)
        hdr.addWidget(QtWidgets.QLabel("<b>Plot</b>"))
        sidebar_layout.addLayout(hdr)

        for ch in CAN_CHANNELS:
            row = ChannelRow(ch, self._num_plots, self._on_channel_changed)
            self._rows[ch] = row
            sidebar_layout.addWidget(row)

        sidebar_layout.addWidget(_hline())

        btn_row = QtWidgets.QHBoxLayout()
        btn_all = QtWidgets.QPushButton("All")
        btn_none = QtWidgets.QPushButton("None")
        btn_all.clicked.connect(self._select_all)
        btn_none.clicked.connect(self._select_none)
        btn_row.addWidget(btn_all)
        btn_row.addWidget(btn_none)
        sidebar_layout.addLayout(btn_row)

        sidebar_layout.addStretch()

        self.status_label = QtWidgets.QLabel("Connecting…")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: gray; font-size: 10px;")
        sidebar_layout.addWidget(self.status_label)

        root.addWidget(sidebar)

        # ── Right: stacked plot area ──────────────────────────────────────────
        self.plot_area = QtWidgets.QWidget()
        self.plot_layout = QtWidgets.QVBoxLayout(self.plot_area)
        self.plot_layout.setContentsMargins(0, 0, 0, 0)
        self.plot_layout.setSpacing(4)
        root.addWidget(self.plot_area, stretch=1)

    # ── Panel management ──────────────────────────────────────────────────────

    def _rebuild_panels(self):
        # Remove existing panels from layout
        for panel in self._panels:
            self.plot_layout.removeWidget(panel.widget)
            panel.widget.setParent(None)
        self._panels.clear()

        for i in range(self._num_plots):
            panel = PlotPanel(i)
            self._panels.append(panel)
            self.plot_layout.addWidget(panel.widget)

        # Link all X-axes to the first panel so panning/zooming stays in sync
        if len(self._panels) > 1:
            for panel in self._panels[1:]:
                panel.widget.setXLink(self._panels[0].widget)

        # Re-add channels that are currently enabled
        for ch, row in self._rows.items():
            if row.is_enabled():
                idx = min(row.plot_index(), self._num_plots - 1)
                self._panels[idx].add_channel(ch)

    def _sync_channel(self, ch: str):
        """Add/remove a channel from the correct panel based on sidebar state."""
        row = self._rows[ch]
        # Remove from all panels first
        for panel in self._panels:
            panel.remove_channel(ch)
        if row.is_enabled():
            idx = min(row.plot_index(), self._num_plots - 1)
            self._panels[idx].add_channel(ch)

    # ── Slots ─────────────────────────────────────────────────────────────────

    def _on_num_plots_changed(self, n: int):
        self._num_plots = n
        for row in self._rows.values():
            row.update_num_plots(n)
        self._rebuild_panels()

    def _on_channel_changed(self, ch: str):
        self._sync_channel(ch)

    def _select_all(self):
        for row in self._rows.values():
            row.checkbox.setChecked(True)

    def _select_none(self):
        for row in self._rows.values():
            row.checkbox.setChecked(False)

    # ── Refresh ───────────────────────────────────────────────────────────────

    def _refresh(self):
        if self.reader.connected:
            self.status_label.setText(f"Connected  {self.reader.port}")
            self.status_label.setStyleSheet("color: #2ecc71; font-size: 10px;")
        else:
            self.status_label.setText(f"Disconnected\n{self.reader.error_msg or ''}")
            self.status_label.setStyleSheet("color: #e74c3c; font-size: 10px;")

        with self.lock:
            snapshot = {ch: list(buf) for ch, buf in self.buffers.items()}

        # Determine t0 from the earliest sample we have
        for pts in snapshot.values():
            if pts:
                if self.t0 is None or pts[0][0] < self.t0:
                    self.t0 = pts[0][0]

        if self.t0 is None:
            return

        for ch, pts in snapshot.items():
            row = self._rows[ch]
            if not row.is_enabled():
                continue
            panel_idx = min(row.plot_index(), self._num_plots - 1)
            panel = self._panels[panel_idx]
            if not pts:
                panel.update(ch, [], [])
                continue
            xs = [p[0] - self.t0 for p in pts]
            ys = [p[1] for p in pts]
            panel.update(ch, xs, ys)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _hline():
    f = QtWidgets.QFrame()
    f.setFrameShape(QtWidgets.QFrame.Shape.HLine)
    f.setFrameShadow(QtWidgets.QFrame.Shadow.Sunken)
    return f


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Live serial plotter for ESP-NOW receiver")
    parser.add_argument("--port", default="COM8")
    parser.add_argument("--baud", type=int, default=115200)
    args = parser.parse_args()

    pg.setConfigOptions(antialias=True, background="k", foreground="w")
    app = QtWidgets.QApplication(sys.argv)
    win = PlotWindow(args.port, args.baud)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

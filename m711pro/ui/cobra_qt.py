"""Qt pages for the plain M711 (non-Pro, Holtek 04d9:fc30).

Same look and widgets as the M711 Pro pages (qt.py); the device behind them is
cobra_device. Every write goes to all five profiles unless "only the active
profile" is chosen, and is read back by the device layer. Pages read the mouse
only when first shown and never write on their own.
"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractSpinBox, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QFrame, QSpinBox, QVBoxLayout, QWidget)

from ..core import cobra_device, cobra_protocol as c, device
from .i18n import tr, tr_error
from .qt import (CheckBox, Combo, MouseDiagram, Slider, _combo_pick,
                 _combo_pick_raw)

# The drawing: same positions as the Pro's, slots from cobra_protocol.
DIAGRAM = {
    1: ((0.30, 0.20), 0, "left click"),
    2: ((0.70, 0.20), 1, "right click"),
    3: ((0.50, 0.17), 2, "wheel"),
    4: ((0.13, 0.45), 4, "side"),
    5: ((0.13, 0.34), 3, "side"),
    6: ((0.50, 0.38), 5, "top"),
    7: ((0.50, 0.48), 6, "top"),
    8: ((0.50, 0.58), 7, "top"),
}

# Offered actions: (label, cobra_protocol.ACTIONS key)
ACTION_CHOICES = [
    ("Left click", "left"), ("Right click", "right"), ("Middle click", "middle"),
    ("Back", "back"), ("Forward", "forward"),
    ("DPI up", "dpi+"), ("DPI down", "dpi-"), ("LED mode", "ledmode"),
    ("Play / pause", "playpause"), ("Next track", "next"),
    ("Previous track", "prev"), ("Stop", "stop"),
    ("Volume up", "volup"), ("Volume down", "voldown"), ("Mute", "mute"),
    ("Disabled", "none"),
]

DPI_PRESETS = (400, 800, 1600, 3200)


def _muted(text):
    label = QLabel(text); label.setObjectName("muted"); label.setWordWrap(True)
    return label


class _Page(QWidget):
    """Shared plumbing: title row, the profile scope, read and write helpers."""
    status = Signal(str, bool)

    def __init__(self, title):
        super().__init__()
        self.setObjectName("page")
        self._loaded = False
        self.state = None
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(26, 22, 26, 22); self.root.setSpacing(12)
        head = QHBoxLayout()
        t = QLabel(tr(title)); t.setObjectName("title")
        head.addWidget(t); head.addStretch()
        btn = QPushButton(tr("Read from mouse")); btn.setObjectName("action")
        btn.clicked.connect(self._reload); head.addWidget(btn)
        self.root.addLayout(head)

    def _scope_box(self):
        self.all_profiles = CheckBox(tr("Apply to all five profiles"))
        self.all_profiles.setChecked(True)
        self.all_profiles.setToolTip(tr(
            "The M711 keeps five profiles; writing all of them keeps the setting "
            "when the mouse switches profile."))
        return self.all_profiles

    def _profiles(self):
        if self.all_profiles.isChecked() or self.state is None:
            return None
        return [self.state.active]

    def ensure_loaded(self):
        if not self._loaded:
            self._reload()

    def _reload(self):
        try:
            with cobra_device.open_cobra() as m:
                self.state = m.read_state()
        except device.DeviceNotFound as exc:
            self._enable(False)
            self.status.emit(tr("Error: {error}", error=tr_error(exc)), True)
            return
        self._loaded = True
        self._enable(True)
        self._show()
        self.status.emit(tr("Read from the M711."), False)

    def _write(self, call, done):
        """Run call(m) on an open mouse, then re-read so the page shows the truth."""
        try:
            with cobra_device.open_cobra() as m:
                call(m)
                self.state = m.read_state()
        except (device.DeviceNotFound, ValueError) as exc:
            self.status.emit(tr("Error: {error}", error=tr_error(exc)), True)
            if self.state is not None:
                self._show()                    # undo the visual change
            return False
        self._show()
        self.status.emit(done, False)
        return True

    def _scope_text(self):
        return (tr("all five profiles") if self._profiles() is None
                else tr("profile {n}", n=self.state.active + 1))


# --- DPI ----------------------------------------------------------------------
class CobraDpiSpin(QSpinBox):
    """A DPI field holding only the number, in steps of 100."""

    def __init__(self):
        super().__init__()
        self.setRange(c.DPI_MIN, c.DPI_MAX); self.setSingleStep(c.DPI_STEP)
        self.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.setFixedWidth(84)

    def focusInEvent(self, e):
        super().focusInEvent(e)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self.selectAll)

    def wheelEvent(self, e):
        e.ignore()


class CobraDpiRow(QWidget):
    """Slider (steps of 100) + typed field + the real value the sensor runs at."""
    edited = Signal()

    def __init__(self, label=""):
        super().__init__()
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(10)
        if label:
            lb = QLabel(label); lb.setObjectName("muted"); lb.setMinimumWidth(28)
            lay.addWidget(lb)
        self.slider = Slider(); self.slider.setRange(c.DPI_MIN // c.DPI_STEP,
                                                     c.DPI_MAX // c.DPI_STEP)
        self.spin = CobraDpiSpin()
        unit = QLabel("DPI"); unit.setObjectName("unit")
        self.real = QLabel(""); self.real.setObjectName("muted"); self.real.setFixedWidth(84)
        lay.addWidget(self.slider, 1); lay.addWidget(self.spin)
        lay.addWidget(unit); lay.addWidget(self.real)
        self.slider.valueChanged.connect(lambda v: self._show(v * c.DPI_STEP))
        self.slider.settled.connect(self.edited)
        self.spin.editingFinished.connect(self._from_spin)
        self.setEnabled(False)

    def _from_spin(self):
        dpi = round(self.spin.value() / c.DPI_STEP) * c.DPI_STEP
        self.set_dpi(dpi)
        self.edited.emit()

    def _show(self, dpi):
        self.spin.blockSignals(True); self.spin.setValue(dpi); self.spin.blockSignals(False)
        real = c.real_dpi(c.dpi_to_code(dpi))
        self.real.setText("" if real == dpi else tr("≈{real} real", real=real))

    def set_dpi(self, dpi):
        self.slider.blockSignals(True)
        self.slider.setValue(dpi // c.DPI_STEP)
        self.slider.blockSignals(False)
        self._show(dpi)

    def set_code(self, code):
        """Show what the mouse holds; a code outside the table shows its real value."""
        dpi = c.dpi_from_code(code)
        if dpi is None:
            approx = min(max(round(c.real_dpi(code) / c.DPI_STEP) * c.DPI_STEP,
                             c.DPI_MIN), c.DPI_MAX)
            self.set_dpi(approx)
            self.real.setText(tr("now ≈{real}", real=c.real_dpi(code)))
        else:
            self.set_dpi(dpi)

    def dpi(self):
        return self.spin.value()


class CobraDpiPage(_Page):
    MODES = [("single", "Single DPI"), ("levels", "5 levels")]

    def __init__(self):
        super().__init__("SENSITIVITY (DPI)")
        mr = QHBoxLayout()
        mr.addWidget(_muted(tr("MODE"))); mr.addSpacing(8)
        self.mode = Combo()
        for _, text in self.MODES:
            self.mode.addItem(tr(text))
        self.mode.currentIndexChanged.connect(self._show_mode)
        mr.addWidget(self.mode); mr.addStretch()
        self.root.addLayout(mr)

        self.single_box = QWidget()
        sb = QVBoxLayout(self.single_box); sb.setContentsMargins(0, 0, 0, 0)
        self.single = CobraDpiRow()
        self.single.edited.connect(lambda: self._commit(self.single.dpi(), None))
        sb.addWidget(self.single)
        pr = QHBoxLayout(); pr.setSpacing(6)
        self.presets = {}
        for dpi in DPI_PRESETS:
            chip = QPushButton(str(dpi)); chip.setObjectName("preset")
            chip.setCursor(Qt.PointingHandCursor); chip.setEnabled(False)
            chip.clicked.connect(lambda _=False, v=dpi: self._preset(v))
            pr.addWidget(chip); self.presets[dpi] = chip
        pr.addStretch(); sb.addLayout(pr)
        self.root.addWidget(self.single_box)

        self.levels_box = QWidget()
        lb = QVBoxLayout(self.levels_box); lb.setContentsMargins(0, 0, 0, 0)
        self.rows = []
        for i in range(c.DPI_LEVELS):
            row = CobraDpiRow(f"  {i + 1}")
            row.edited.connect(lambda k=i: self._commit(self.rows[k].dpi(), k))
            lb.addWidget(row); self.rows.append(row)
        self.root.addWidget(self.levels_box)

        self.root.addWidget(self._scope_box())
        self.root.addWidget(_muted(tr(
            "The M711 stores DPI in steps of 100 (100-5000). Values are shown the "
            "way the official app shows them, with the real one beside them when it "
            "differs (700 is really ≈667).")))
        self.root.addStretch()
        self._show_mode()

    def _show_mode(self, *_):
        single = self.MODES[self.mode.currentIndex()][0] == "single"
        self.single_box.setVisible(single)
        self.levels_box.setVisible(not single)

    def _enable(self, flag):
        self.single.setEnabled(flag)
        for row in self.rows:
            row.setEnabled(flag)
        for chip in self.presets.values():
            chip.setEnabled(flag)

    def _show(self):
        levels = self.state.profiles[self.state.active].dpi
        for row, level in zip(self.rows, levels):
            row.set_code(level.code)
        self.single.set_code(levels[0].code)
        # open on the mode that matches what the mouse holds
        _combo_pick(self.mode, len(self.MODES),
                    0 if len({lvl.code for lvl in levels}) == 1 else 1)
        self._show_mode()

    def _preset(self, dpi):
        self.single.set_dpi(dpi)
        self._commit(dpi, None)

    def _commit(self, dpi, level):
        where = self._scope_text()
        text = c.dpi_text(c.dpi_to_code(dpi))
        what = (tr("DPI = {dpi} on every level, {where}", dpi=text, where=where)
                if level is None else
                tr("Level {n} = {dpi}, {where}", n=level + 1, dpi=text, where=where))
        self._write(lambda m: m.set_dpi(dpi, level=level, profiles=self._profiles()),
                    what)


# --- Buttons --------------------------------------------------------------------
class CobraButtonRow(QWidget):
    edited = Signal(int)          # emits the drawing number

    def __init__(self, number):
        super().__init__()
        self.number = number
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(10)
        role = DIAGRAM[number][2]
        self.name = QLabel(f"{tr('Button {n}', n=number)}  "
                           f"<span style='color:#8b9098'>{tr(role)}</span>")
        self.name.setFixedWidth(132)
        lay.addWidget(self.name)
        self.action = Combo(); self.action.setObjectName("buttonAction")
        for text, key in ACTION_CHOICES:
            self.action.addItem(tr(text), key)
        self.action.currentIndexChanged.connect(lambda _i: self.edited.emit(self.number))
        lay.addWidget(self.action, 1)
        self.setEnabled(False)

    def set_record(self, record):
        name = c.action_name(record)
        for i, (_, key) in enumerate(ACTION_CHOICES):
            if key == name:
                _combo_pick(self.action, len(ACTION_CHOICES), i)
                return
        # a function this app does not offer: shown, never sent back
        _combo_pick_raw(self.action, len(ACTION_CHOICES),
                        tr("unknown ({raw})", raw=bytes(record).hex(" ")))

    def current(self):
        i = self.action.currentIndex()
        return ACTION_CHOICES[i][1] if i < len(ACTION_CHOICES) else None


class CobraButtonsPage(_Page):
    def __init__(self):
        super().__init__("BUTTONS")
        self.root.addWidget(_muted(tr(
            "Click a number on the mouse to jump to its row. Buttons 6, 7 and 8 are "
            "the three on top, from the wheel back.")))
        body = QWidget(); body.setObjectName("rowsBody")
        rows = QVBoxLayout(body); rows.setContentsMargins(0, 0, 8, 0); rows.setSpacing(6)
        self.rows = {}
        for number in sorted(DIAGRAM):
            row = CobraButtonRow(number)
            row.edited.connect(self._commit)
            rows.addWidget(row); self.rows[number] = row
        rows.addStretch()
        area = QScrollArea(); area.setObjectName("rows")
        area.setWidgetResizable(True); area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setWidget(body)
        self.diagram = MouseDiagram(DIAGRAM)
        self.diagram.selected.connect(self._focus_slot)
        side = QVBoxLayout(); side.addWidget(self.diagram); side.addStretch()
        split = QHBoxLayout(); split.setSpacing(16)
        split.addLayout(side); split.addWidget(area, 1)
        self.root.addLayout(split, 1)
        self.root.addWidget(self._scope_box())

    def _focus_slot(self, slot):
        self.diagram.set_active(slot)
        for number, row in self.rows.items():
            focused = DIAGRAM[number][1] == slot
            row.setProperty("focused", focused)
            row.style().unpolish(row); row.style().polish(row)

    def _enable(self, flag):
        for row in self.rows.values():
            row.setEnabled(flag)

    def _show(self):
        buttons = self.state.profiles[self.state.active].buttons
        for number, row in self.rows.items():
            row.set_record(buttons[DIAGRAM[number][1]])

    def _commit(self, number):
        action = self.rows[number].current()
        if action is None:                       # the raw entry — never sent
            return
        label = self.rows[number].action.currentText()
        self._write(lambda m: m.set_button(DIAGRAM[number][1], action,
                                           profiles=self._profiles()),
                    tr("Button {n} = {action}, {where}", n=number, action=label,
                       where=self._scope_text()))


# --- Lighting --------------------------------------------------------------------
class CobraLightingPage(_Page):
    def __init__(self):
        super().__init__("LIGHTING")
        self.root.addWidget(_muted(tr("BRIGHTNESS")))
        br = QHBoxLayout()
        self.bright = Slider(); self.bright.setRange(min(c.BRIGHTNESS_LEVELS),
                                                     max(c.BRIGHTNESS_LEVELS))
        self.bright.setFixedWidth(220); self.bright.setPageStep(1)
        self.bright.settled.connect(self._commit)
        self.value = QLabel("—")
        br.addWidget(self.bright); br.addWidget(self.value); br.addStretch()
        self.root.addLayout(br)
        self.bright.valueChanged.connect(lambda v: self.value.setText(str(v)))
        self.root.addWidget(self._scope_box())
        self.root.addWidget(_muted(tr(
            "Colour and effect stay as they are: on this model only the brightness "
            "has been verified so far. The LED mode button on the mouse (if you kept "
            "it) still cycles the effects.")))
        self.root.addStretch()
        self._enable(False)

    def _enable(self, flag):
        self.bright.setEnabled(flag)

    def _show(self):
        level = self.state.leds[self.state.active].brightness
        self.bright.blockSignals(True)
        if level in c.BRIGHTNESS_LEVELS:
            self.bright.setValue(level)
        self.bright.blockSignals(False)
        self.value.setText(str(level))

    def _commit(self):
        level = self.bright.value()
        self._write(lambda m: m.set_brightness(level, profiles=self._profiles()),
                    tr("Brightness = {n}, {where}", n=level, where=self._scope_text()))

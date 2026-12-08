"""The Rim tab: the mounted rim, the 3-digit display and the rim's LEDs, as hid-fanatecff exposes them.

The driver only offers outputs: the display is write-only and nothing here reads game data, so this
page sets and tests them by hand. Games that use the Fanatec SDK drive them while they run.
"""

import errno

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QColorDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from .device import DISPLAY_MAX_BYTES, Led, display_digits, unsupported_chars
from .settings_ui import meta, rule, section
from .widgets import repolish

LIT = QColor("#2bb8aa")
UNLIT = QColor("#24262b")
COLORS = (("Red", (255, 0, 0)), ("Green", (0, 255, 0)), ("Blue", (0, 0, 255)), ("Yellow", (255, 255, 0)),
           ("Cyan", (0, 255, 255)), ("Magenta", (255, 0, 255)), ("White", (255, 255, 255)))


def _error_text(e: OSError) -> str:
    if e.errno == errno.EACCES:
        return "permission denied (are you in the games group?)"
    return e.strerror or str(e)


class SevenSegment(QWidget):
    """Three 7-segment digits with decimal points, painted from segment bits (bit 0 = a … bit 7 = point)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.digits = [0, 0, 0]
        self.setFixedSize(176, 92)

    def set_digits(self, digits: list[int]):
        self.digits = list(digits)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0e0f11"))
        p.drawRoundedRect(QRectF(self.rect()), 6, 6)
        w, h, t = 34, 60, 7  # digit width, height, segment thickness
        x0, y0, gap = 18, 16, 20
        for i, bits in enumerate(self.digits):
            x = x0 + i * (w + gap)
            half = h / 2
            segs = {  # (x, y, horizontal)
                "a": (x, y0, True), "g": (x, y0 + half, True), "d": (x, y0 + h, True),
                "f": (x, y0, False), "b": (x + w, y0, False), "e": (x, y0 + half, False), "c": (x + w, y0 + half, False),
            }
            for n, seg in enumerate("abcdefg"):
                sx, sy, horiz = segs[seg]
                p.setBrush(LIT if bits >> n & 1 else UNLIT)
                p.drawPath(self._segment(sx, sy, w if horiz else half, t, horiz))
            p.setBrush(LIT if bits & 0x80 else UNLIT)
            p.drawEllipse(QRectF(x + w + 5, y0 + h - 3, 7, 7))

    @staticmethod
    def _segment(x, y, length, t, horizontal) -> QPainterPath:
        """A hexagonal segment from (x, y) along its length, slightly shorter than the gap between corners."""
        path = QPainterPath()
        a, e = t / 2, 2.0
        if horizontal:
            pts = [(x + e, y), (x + e + a, y - a), (x + length - e - a, y - a), (x + length - e, y),
                   (x + length - e - a, y + a), (x + e + a, y + a)]
        else:
            pts = [(x, y + e), (x + a, y + e + a), (x + a, y + length - e - a), (x, y + length - e),
                   (x - a, y + length - e - a), (x - a, y + e + a)]
        path.moveTo(*pts[0])
        for pt in pts[1:]:
            path.lineTo(*pt)
        path.closeSubpath()
        return path


class LedButton(QWidget):
    """One LED: a round button that shows the LED's state and color; click to toggle it."""

    clicked = Signal(object)  # Led

    def __init__(self, led: Led, parent=None):
        super().__init__(parent)
        self.led = led
        self.on = False
        self.color = QColor("#2bb8aa")
        self.setFixedSize(30, 44)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(led.name)

    def set_state(self, on: bool, color: tuple[int, int, int] | None):
        self.on = on
        if color is not None:
            self.color = QColor(*color)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        circle = QRectF(4, 2, 22, 22)
        lit = self.on and self.isEnabled()
        p.setPen(QPen(QColor("#c9cacd") if lit else QColor("#45484e"), 1.5))
        p.setBrush(self.color if lit else QColor("#1d1f23"))
        p.drawEllipse(circle)
        p.setPen(QColor("#8a8d93"))
        font = p.font()
        font.setPixelSize(10)
        p.setFont(font)
        p.drawText(QRectF(0, 28, 30, 14), Qt.AlignCenter, str(self.led.number))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.isEnabled() and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.led)


class RimPage(QWidget):
    """Rim details, the display and the LEDs. `message` reports results for the status bar."""

    message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.base = None
        self.leds: list[Led] = []
        self.led_buttons: dict[str, LedButton] = {}
        self.color = (0, 255, 0)
        self._test_steps: list = []
        self._test_timer = QTimer(self, interval=90)
        self._test_timer.timeout.connect(self._test_step)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        holder = QWidget(objectName="scrollHolder")
        center = QHBoxLayout(holder)
        center.setContentsMargins(32, 32, 32, 48)
        column = QWidget()
        column.setMaximumWidth(880)
        center.addStretch(1)
        center.addWidget(column, 100)
        center.addStretch(1)
        v = QVBoxLayout(column)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(32)
        self.intro = QLabel(objectName="dim", wordWrap=True)
        self.intro.setText("Set and test the rim's display and LEDs by hand. While a game that supports Fanatec "
                           "wheels is running, it drives them itself (the gear on the display, shift lights).")
        v.addWidget(self.intro)
        v.addWidget(section("RIM", self._build_rim_panel()))
        v.addWidget(section("DISPLAY", self._build_display_panel()))
        v.addWidget(section("LEDS", self._build_led_panel()))
        v.addStretch(1)
        scroll.setWidget(holder)
        self.set_base(None)

    # ------------------------------------------------------------------------------- build
    def _build_rim_panel(self):
        frame = QFrame(objectName="panel")
        v = QVBoxLayout(frame)
        v.setContentsMargins(20, 16, 20, 16)
        v.setSpacing(12)
        row = QHBoxLayout()
        row.setSpacing(16)
        self.rim_name = QLabel(objectName="metaValue", textInteractionFlags=Qt.TextSelectableByMouse)
        self.rim_id = QLabel(objectName="metaMono", textInteractionFlags=Qt.TextSelectableByMouse)
        self.rim_fw = QLabel(objectName="metaMono", textInteractionFlags=Qt.TextSelectableByMouse)
        row.addWidget(meta("Rim", self.rim_name), 2)
        row.addWidget(meta("Rim id", self.rim_id), 1)
        row.addWidget(meta("Rim firmware", self.rim_fw), 1)
        v.addLayout(row)
        self.driver_note = QLabel(objectName="dim", wordWrap=True)
        self.driver_note.setText("The rim's name and LEDs need hid-fanatecff 0.3.0 or newer.")
        v.addWidget(self.driver_note)
        return frame

    def _build_display_panel(self):
        frame = QFrame(objectName="panel")
        h = QHBoxLayout(frame)
        h.setContentsMargins(20, 18, 20, 18)
        h.setSpacing(28)
        self.preview = SevenSegment()
        h.addWidget(self.preview, 0, Qt.AlignTop)
        right = QVBoxLayout()
        right.setSpacing(10)
        right.addWidget(QLabel("Text", objectName="rowTitle"))
        help_ = QLabel("Up to 3 characters: digits, most letters and - _ [ ]. A dot after a character lights its "
                       "point, e.g. 1.2.3. The display can't show K, M, V, W or X. The wheel base and games use the "
                       "display too and may replace your text; the driver can't read it back.",
                       objectName="dim", wordWrap=True)
        right.addWidget(help_)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.display_text = QLineEdit(objectName="codeField", maxLength=DISPLAY_MAX_BYTES)
        self.display_text.setPlaceholderText("P1")
        self.display_text.setFixedWidth(120)
        self.display_text.textChanged.connect(self._preview_text)
        self.display_text.returnPressed.connect(self._show_text)
        self.show_btn = QPushButton("Show on display")
        self.show_btn.clicked.connect(self._show_text)
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(lambda: self._send_text(""))
        for w in (self.display_text, self.show_btn, self.clear_btn):
            w.setCursor(Qt.PointingHandCursor if w is not self.display_text else Qt.IBeamCursor)
            row.addWidget(w)
        row.addStretch(1)
        right.addLayout(row)
        self.display_warning = QLabel(objectName="differsNote", wordWrap=True)
        self.display_warning.hide()
        right.addWidget(self.display_warning)
        right.addStretch(1)
        h.addLayout(right, 1)
        self.display_panel = frame
        return frame

    def _build_led_panel(self):
        frame = QFrame(objectName="panel")
        v = QVBoxLayout(frame)
        v.setContentsMargins(20, 18, 20, 18)
        v.setSpacing(14)
        self.no_leds = QLabel(objectName="dim", wordWrap=True)
        v.addWidget(self.no_leds)
        self.led_box = QWidget()
        lv = QVBoxLayout(self.led_box)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(14)
        self.led_row = QHBoxLayout()
        self.led_row.setSpacing(4)
        lv.addLayout(self.led_row)
        lv.addWidget(rule())
        self.color_box = QWidget()
        cr = QHBoxLayout(self.color_box)
        cr.setContentsMargins(0, 0, 0, 0)
        cr.setSpacing(8)
        cr.addWidget(QLabel("Color", objectName="toolbarLabel"))
        self.swatches = {}
        for name, rgb in COLORS:
            b = QPushButton(objectName="swatch", toolTip=name)
            b.setFixedSize(22, 22)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(f"QPushButton#swatch {{ background: rgb{rgb}; }}")
            b.clicked.connect(lambda _c=False, rgb=rgb: self._set_color(rgb))
            self.swatches[rgb] = b
            cr.addWidget(b)
        self.custom_btn = QPushButton("Custom…")
        self.custom_btn.clicked.connect(self._custom_color)
        cr.addWidget(self.custom_btn)
        cr.addStretch(1)
        lv.addWidget(self.color_box)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.all_on_btn = QPushButton("All on")
        self.all_on_btn.clicked.connect(lambda: self._set_all(True))
        self.all_off_btn = QPushButton("All off")
        self.all_off_btn.clicked.connect(lambda: self._set_all(False))
        self.test_btn = QPushButton("Test")
        self.test_btn.setToolTip("Lights each LED in turn, then puts them back as they were.")
        self.test_btn.clicked.connect(self._start_test)
        for b in (self.all_on_btn, self.all_off_btn, self.test_btn):
            b.setCursor(Qt.PointingHandCursor)
            actions.addWidget(b)
        actions.addStretch(1)
        lv.addLayout(actions)
        v.addWidget(self.led_box)
        return frame

    # ------------------------------------------------------------------------------- state
    def set_base(self, base):
        """Called when the wheel base appears, changes or goes away."""
        self._test_timer.stop()
        self.base = base
        rim = base.rim() if base else None
        new_driver = bool(base) and base.base_numbering
        self.rim_name.setText(rim if rim and not rim.startswith("Rim id") else "—" if not base else "Unknown")
        self.rim_id.setText((base.info("rim_id") or base.info("wheel_id") or "—") if base else "—")
        self.rim_fw.setText((base.info("fw_version_rim") or "—") if base else "—")
        self.rim_name.setToolTip(
            f"The name hid-fanatecff gives rim id {self.rim_id.text()}. Rims that share an id show the same "
            "name, e.g. the ClubSport Formula V2, V2.5 and V2.5 X." if new_driver and rim else "")
        self.driver_note.setVisible(bool(base) and not new_driver)
        can_display = bool(base) and base.can_display()
        for w in (self.display_text, self.show_btn, self.clear_btn):
            w.setEnabled(can_display)
        self._preview_text()
        self._load_leds()

    def _load_leds(self):
        while self.led_row.count():
            item = self.led_row.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self.led_buttons = {}
        self.leds = self.base.leds() if self.base else []
        if not self.base:
            self.no_leds.setText("No wheel base connected.")
        elif not self.leds:
            self.no_leds.setText("This rim has no LEDs the driver can control." if self.base.base_numbering else
                                 "No LEDs found.")
        self.no_leds.setVisible(not self.leds)
        self.led_box.setVisible(bool(self.leds))
        if not self.leds:
            return
        self.led_row.addStretch(1)
        group = None
        for led in self.leds:
            if group is not None and led.group != group:
                self.led_row.addSpacing(22)  # flag LEDs sit apart, either side of the strip
            group = led.group
            btn = LedButton(led)
            btn.clicked.connect(self._toggle)
            self.led_buttons[led.name] = btn
            self.led_row.addWidget(btn)
        self.led_row.addStretch(1)
        rgb = any(led.rgb for led in self.leds)
        self.color_box.setVisible(rgb)
        self.custom_btn.setVisible(any(led.rgb and not led.basic_colors for led in self.leds))
        self._set_color(self.color)
        self._read_leds()

    def _read_leds(self):
        for led in self.leds:
            self.led_buttons[led.name].set_state(led.is_on(), led.color())

    # ------------------------------------------------------------------------------- display
    def _preview_text(self):
        text = self.display_text.text()
        self.preview.set_digits(display_digits(text))
        bad = unsupported_chars(text)
        self.display_warning.setVisible(bool(bad))
        if bad:
            self.display_warning.setText(f"Can't be shown, stays blank: {' '.join(bad)}")

    def _show_text(self):
        self._send_text(self.display_text.text())

    def _send_text(self, text: str):
        if not self.base:
            return
        if not text:
            self.display_text.clear()
        try:
            self.base.show_text(text)
        except OSError as e:
            self.message.emit(f"Couldn't change the display: {_error_text(e)}")
            return
        self.message.emit(f"Display shows “{text}”." if text else "Display cleared.")

    # ------------------------------------------------------------------------------- LEDs
    def _set_color(self, rgb):
        self.color = tuple(rgb)
        for value, b in self.swatches.items():
            repolish(b, selected=value == self.color)

    def _custom_color(self):
        color = QColorDialog.getColor(QColor(*self.color), self, "LED color")
        if color.isValid():
            self._set_color((color.red(), color.green(), color.blue()))

    def _write(self, led: Led, on: bool) -> bool:
        try:
            led.set(on, self.color)
        except OSError as e:
            self._test_timer.stop()
            self.message.emit(f"Couldn't change {led.name}: {_error_text(e)}")
            return False
        return True

    def _toggle(self, led: Led):
        btn = self.led_buttons[led.name]
        same_color = not led.rgb or led.color() == self._effective(led)
        on = not (btn.on and same_color)  # a lit LED in another color takes the new color
        if self._write(led, on):
            btn.set_state(led.is_on(), led.color())

    def _effective(self, led: Led):
        return tuple(255 if c >= 128 else 0 for c in self.color) if led.basic_colors else self.color

    def _set_all(self, on: bool):
        for led in self.leds:
            if not self._write(led, on):
                break
        self._read_leds()

    def _start_test(self):
        if not self.leds or self._test_timer.isActive():
            return
        saved = [(led, led.is_on(), led.color()) for led in self.leds]
        steps = []
        for led in self.leds:
            steps += [(led, True), (led, False)]
        self._test_steps = steps + [("restore", saved)]
        self._test_timer.start()

    def _test_step(self):
        if not self._test_steps:
            self._test_timer.stop()
            return
        step = self._test_steps.pop(0)
        if step[0] == "restore":
            for led, on, color in step[1]:
                try:
                    led.set(on, color)
                except OSError:
                    pass
            self._test_timer.stop()
            self._read_leds()
            self.message.emit("LED test done.")
            return
        led, on = step
        if self._write(led, on):
            self.led_buttons[led.name].set_state(on, self._effective(led) if led.rgb else None)

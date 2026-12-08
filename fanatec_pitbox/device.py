"""Access to the wheel base through the hid-fanatecff sysfs interface."""

import errno
import os
import socket
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QSocketNotifier, Signal

from .params import PROFILE_KEYS

NETLINK_KOBJECT_UEVENT = 15  # not exported by the socket module

# Point at a fake tree for development/tests, e.g. FANATEC_PITBOX_SYSFS=/tmp/fake/ftec_tuning
SYSFS_ROOT = Path(os.environ.get("FANATEC_PITBOX_SYSFS", "/sys/class/ftec_tuning"))


# Values the driver has no (correct) sysfs file for, handled through the hidraw TuningLink instead.
# brF: the driver's `brF` file is tuning address 0x10, but the brake force the base applies (and the
# official app sets) is address 0x0f; see references/BRF_log.pcapng.
LINK_KEYS = {"brF": 0x0F}

# Setups are numbered as the base shows them: SET 1-5, and A SET as AUTO. The base's own slot byte (in
# hidraw reports) is 1 for A SET and 2-6 for SET 1-5. hid-fanatecff 0.2.3 shows that byte as-is in SLOT
# (so it can't select SET 5); 0.3.0 shows `auto` and 1-5, like the base (gotzl/hid-fanatecff#185).
AUTO = 6


def to_raw(slot: int) -> int:
    return 1 if slot == AUTO else slot + 1


def from_raw(raw: int) -> int | None:
    return AUTO if raw == 1 else raw - 1 if 2 <= raw <= 6 else None


class WheelBase:
    """One `ftec_tuning` class device, e.g. /sys/class/ftec_tuning/0003:0EB7:0020.0003."""

    def __init__(self, path: Path):
        self.path = path
        self.name = path.name
        self.product = int(path.name.split(":")[2].split(".")[0], 16)
        self.link: "TuningLink | None" = None
        # 0.3.0 replaced `wheel_id` with `rim_id`, in the same release that renumbered SLOT
        self.base_numbering = (self.hid_dir / "rim_id").exists()

    def ready(self) -> bool:
        """False until the driver has received tuning data from the base (e.g. right after boot)."""
        return self._slot() is not None

    def _slot(self) -> int | None:
        """The active setup, or None while the driver has no data from the base (0.2.3: 0, 0.3.0: -1)."""
        try:
            text = (self.path / "SLOT").read_text().strip()
        except OSError:
            return None
        if self.base_numbering:
            return AUTO if text == "auto" else int(text) if text in ("1", "2", "3", "4", "5") else None
        return from_raw(int(text)) if text.isdigit() else None

    def _raw_slot(self) -> int | None:
        slot = self._slot()
        return to_raw(slot) if slot else None

    @property
    def hid_dir(self) -> Path:
        return self.path / "device"

    def keys(self) -> list[str]:
        """Profile keys available for this base."""
        return [k for k in PROFILE_KEYS
                if (self.link is not None if k in LINK_KEYS else (self.path / k).exists())]

    def read(self, key: str) -> int | None:
        if key == "SLOT":
            return self._slot()
        if key in LINK_KEYS:
            return self.link.value(LINK_KEYS[key], self._raw_slot()) if self.link else None
        return self._read_file(key)

    def _read_file(self, key: str) -> int | None:
        try:
            return int((self.path / key).read_text().strip(), 0)
        except (OSError, ValueError):
            return None

    def read_all(self) -> dict[str, int]:
        values = {k: self.read(k) for k in self.keys()}
        values["SLOT"] = self.read("SLOT")
        values["advanced_mode"] = self.read("advanced_mode")
        return {k: v for k, v in values.items() if v is not None}

    def write(self, key: str, value: int) -> None:
        """Write a value; raises OSError (EINVAL for out-of-range, EACCES without `games`)."""
        if key in LINK_KEYS:
            if not self.link:
                raise OSError(errno.ENODEV, "no hidraw access to the wheel base")
            self.link.write(LINK_KEYS[key], int(value), self._raw_slot())
            return
        if key == "SLOT":
            self.select(int(value))
            return
        if key == "advanced_mode":
            # The driver toggles on any write whose value differs from the current mode.
            if self.read(key) == int(value):
                return
        with open(self.path / key, "w") as f:
            f.write(f"{int(value)}\n")

    def select(self, slot: int) -> None:
        """Make a setup active (SET 1-5 or AUTO)."""
        if self.base_numbering:
            text = "auto" if slot == AUTO else str(slot)
        elif to_raw(slot) <= 5:
            text = str(to_raw(slot))
        elif self.link:  # 0.2.3 refuses SET 5 (raw 6) in sysfs; the base itself accepts it
            self.link.select(to_raw(slot))
            return
        else:
            raise OSError(errno.EINVAL, "hid-fanatecff 0.2.3 can't select SET 5; update the driver")
        with open(self.path / "SLOT", "w") as f:
            f.write(f"{text}\n")

    def reset(self) -> None:
        with open(self.path / "RESET", "w") as f:
            f.write("1\n")

    def writable(self) -> bool:
        return os.access(self.path / "FF", os.W_OK)

    def info(self, attr: str) -> str | None:
        try:
            return (self.hid_dir / attr).read_text().strip()
        except OSError:
            return None

    def can_display(self) -> bool:
        return (self.hid_dir / "display").exists()

    def show_text(self, text: str) -> None:
        """Put text on the display (see display_digits); empty clears it. Raises OSError."""
        data = (text or " ").encode("ascii", "replace")[:DISPLAY_MAX_BYTES]
        with open(self.hid_dir / "display", "wb", buffering=0) as f:
            f.write(data)

    def can_center(self) -> bool:
        return (self.path / "CENTER").exists()

    def calibrate_center(self) -> None:
        """The wheel's current position becomes its center (hid-fanatecff 0.3.0). Raises OSError."""
        with open(self.path / "CENTER", "w") as f:
            f.write("1\n")

    def leds(self) -> list[Led]:
        """LEDs the driver exposes: the rim's (0.3.0, per rim) or the base's own (0.2.3: always 9)."""
        # A rim's LEDs are children of its ftec_wheel device; the base's sit in the HID device's leds/.
        dirs = []
        rim = self.rim_dir()
        if rim:
            dirs += sorted(rim.iterdir())
        dirs += sorted((self.hid_dir / "leds").glob("*"))
        out = []
        for d in dirs:
            try:
                top = int((d / "max_brightness").read_text())
            except (OSError, ValueError):
                continue
            out.append(Led(d, d.name.rsplit(":", 1)[-1], (d / "multi_intensity").exists(), top))
        return sorted(out, key=_led_order)

    def rim_dir(self) -> Path | None:
        """The mounted rim's ftec_wheel class device (0.3.0; only for rims the driver knows)."""
        dirs = sorted((self.hid_dir / "ftec_wheel").glob("*/"))
        return dirs[0] if dirs else None

    def rim(self) -> str | None:
        """'CSL Steering Wheel Universal Hub' (0.3.0), else the rim id."""
        rim = self.rim_dir()
        if rim:
            try:
                return (rim / "name").read_text().strip()
            except OSError:
                pass
        rim_id = self.info("rim_id") or self.info("wheel_id")
        return f"Rim id {rim_id}" if rim_id else None

    def rim_details(self) -> str:
        """Rim id and firmware, for a tooltip."""
        parts = []
        if self.info("rim_id"):
            parts.append(f"Rim id {self.info('rim_id')}")
        elif self.info("wheel_id"):
            parts.append(f"Wheel id {self.info('wheel_id')} (hid-fanatecff 0.2.3)")
        if self.info("fw_version_rim"):
            parts.append(f"rim firmware {self.info('fw_version_rim')}")
        return ", ".join(parts)


# The display: three 7-segment digits, each with a decimal point. Segments as usual: a top, b top right,
# c bottom right, d bottom, e bottom left, f top left, g middle; bit 0 = a ... bit 6 = g, bit 7 = point.
# These are the shapes hid-fanatecff 0.2.3/0.3.0 send; characters it has no shape for are blank.
SEGMENTS = {
    "0": "abcdef", "1": "bc", "2": "abdeg", "3": "abcdg", "4": "bcfg", "5": "acdfg", "6": "acdefg",
    "7": "abc", "8": "abcdefg", "9": "abcfg",
    "a": "abcefg", "b": "cdefg", "c": "deg", "d": "bcdeg", "e": "adefg", "f": "aefg", "g": "acdef",
    "h": "bcefg", "i": "ef", "j": "bcd", "l": "def", "n": "ceg", "o": "cdeg", "p": "abefg", "q": "abcfg",
    "r": "eg", "s": "acdfg", "t": "defg", "u": "bcdef", "y": "bcdfg", "z": "abdeg",
    "[": "adef", "]": "abcd", "-": "g", "_": "d",
}
DISPLAY_MAX_BYTES = 7  # the driver refuses longer writes


def display_digits(text: str) -> list[int]:
    """The three digits' segment bits for `text`, as the driver will light them: a '.' or ',' after a
    character sets that digit's point; one character is centered and two are right-aligned."""
    digits, i = [], 0
    while len(digits) < 3 and i < len(text):
        ch = text[i].lower()
        point = i + 1 < len(text) and text[i + 1] in ".,"
        bits = sum(1 << "abcdefg".index(seg) for seg in SEGMENTS.get(ch, ""))
        if ch == "." or point:
            bits |= 0x80
        digits.append(bits)
        i += 2 if point else 1
    digits += [0] * (3 - len(digits))
    if digits[0] and not digits[2]:
        digits = [0, digits[0], 0] if not digits[1] else [0, digits[0], digits[1]]
    return digits


def unsupported_chars(text: str) -> str:
    """Characters in `text` the display can't show (they stay blank)."""
    return "".join(dict.fromkeys(c for c in text if c.lower() not in SEGMENTS and c not in ".,"))


@dataclass
class Led:
    """One LED of the rim (or of a CSL Elite base), a Linux LED class device."""

    path: Path
    name: str  # RPM1-9 (strip above the display), LFLAG1-3 / RFLAG1-3 (left / right of it)
    rgb: bool  # multicolor: color through multi_intensity
    max_brightness: int

    @property
    def group(self) -> str:
        return "left" if self.name.startswith("LFLAG") else "right" if self.name.startswith("RFLAG") else "rpm"

    @property
    def number(self) -> int:
        digits = "".join(c for c in self.name if c.isdigit())
        return int(digits) if digits else 0

    @property
    def basic_colors(self) -> bool:
        """RGB LEDs of single-color-stripe rims (e.g. CSL P1) only mix full red, green and blue."""
        return self.rgb and self.max_brightness == 1

    def is_on(self) -> bool:
        """Lit: some brightness, and for RGB LEDs some color (the driver starts them at full brightness
        with color 0 0 0, which is dark)."""
        try:
            lit = int((self.path / "brightness").read_text()) > 0
        except (OSError, ValueError):
            return False
        return lit and (not self.rgb or any(self.color() or ()))

    def color(self) -> tuple[int, int, int] | None:
        try:
            r, g, b = (int(x) for x in (self.path / "multi_intensity").read_text().split()[:3])
            return r, g, b
        except (OSError, ValueError):
            return None

    def set(self, on: bool, color: tuple[int, int, int] | None = None) -> None:
        """Raises OSError (EACCES without the games group). RGB LEDs are switched off as the driver does it,
        with color 0 0 0 at full brightness, so tools that only set colors keep working."""
        if self.rgb:
            if not on:
                color = (0, 0, 0)
            elif color is None:
                color = self.color() or (255, 255, 255)
            if self.basic_colors:
                color = tuple(255 if c >= 128 else 0 for c in color)
            with open(self.path / "multi_intensity", "w") as f:
                f.write(" ".join(str(int(c)) for c in color))
        with open(self.path / "brightness", "w") as f:
            f.write(str(self.max_brightness if on or self.rgb else 0))


def _led_order(led: Led):
    return {"left": 0, "rpm": 1, "right": 2}[led.group], led.number


class TuningLink(QObject):
    """The base's tuning reports and commands over the driver's hidraw node.

    The driver forwards reports with id 0xff from hidraw straight to the base and passes every report
    from the base to hidraw while it is open. A tuning report is `ff 03 <slot> <values by address>`;
    a write is `ff 03 00 <slot> <values>` (one byte further), exactly what the official app sends.
    """

    report = Signal()

    def __init__(self, node: Path, parent=None):
        super().__init__(parent)
        self.node = node
        self.latest: bytes | None = None
        self.fd = os.open(node, os.O_RDWR | os.O_NONBLOCK)
        self._notifier = QSocketNotifier(self.fd, QSocketNotifier.Read, self)
        self._notifier.activated.connect(self._read)

    def _read(self):
        while True:
            try:
                data = os.read(self.fd, 64)
            except BlockingIOError:
                return
            except OSError:
                self.close()
                return
            if len(data) == 64 and data[0] == 0xFF and data[1] == 0x03:
                self.latest = data
                self.report.emit()

    @property
    def slot(self) -> int | None:
        return self.latest[2] & 0x0F if self.latest else None

    def value(self, addr: int, slot: int | None) -> int | None:
        """Value at a tuning address, if the last report is for raw slot `slot` (the active setup)."""
        if self.latest is None or (slot is not None and self.slot != slot):
            return None
        return self.latest[addr]

    def write(self, addr: int, value: int, slot: int | None):
        if self.latest is None or self.slot != slot:
            raise OSError(errno.EAGAIN, "no current tuning data from the base yet")
        out = bytearray([0xFF, 0x03, 0x00]) + self.latest[2:63]
        out[3] &= 0x0F
        out[addr + 1] = value
        os.write(self.fd, bytes(out))

    def select(self, raw: int):
        """Make a setup active by the base's slot byte (see to_raw); the base answers with a tuning report
        (unless it already was active)."""
        os.write(self.fd, bytes([0xFF, 0x03, 0x01, raw]) + bytes(60))

    def close(self):
        if self._notifier:
            self._notifier.setEnabled(False)
            self._notifier = None
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def find_hidraw(base: WheelBase) -> Path | None:
    """The driver's hidraw node for this base (a sibling HID device on the same USB interface)."""
    hid = (base.hid_dir).resolve()
    tag = f"{base.name.split('.')[0]}."
    for entry in sorted(Path("/sys/class/hidraw").glob("hidraw*")):
        dev = (entry / "device").resolve()
        if dev.parent == hid.parent and dev.name.upper().startswith(tag.upper()):
            node = Path("/dev") / entry.name
            if node.exists():
                return node
    return None


def open_tuning_link(base: WheelBase, parent=None) -> TuningLink | None:
    node = find_hidraw(base)
    if not node:
        return None
    try:
        return TuningLink(node, parent)
    except OSError:
        return None


def find_wheel_bases() -> list[WheelBase]:
    if not SYSFS_ROOT.is_dir():
        return []
    return [WheelBase(p) for p in sorted(SYSFS_ROOT.iterdir()) if (p / "SLOT").exists()]


class UeventWatcher(QObject):
    """Emits `changed` for kernel uevents of the ftec_tuning class.

    The driver sends a `change` uevent whenever the base reports new tuning data (a value or slot
    changed, from this app or from the wheel's own menu), and `add`/`remove` on (un)plug.
    """

    changed = Signal(str)  # action

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sock = None
        try:
            sock = socket.socket(socket.AF_NETLINK, socket.SOCK_DGRAM | socket.SOCK_NONBLOCK,
                                 NETLINK_KOBJECT_UEVENT)
            sock.bind((0, 1))  # group 1: kernel events
        except OSError:
            return  # caller falls back to polling
        self._sock = sock
        self._notifier = QSocketNotifier(sock.fileno(), QSocketNotifier.Read, self)
        self._notifier.activated.connect(self._drain)

    @property
    def active(self) -> bool:
        return self._sock is not None

    def _drain(self):
        while True:
            try:
                data = self._sock.recv(16384)
            except BlockingIOError:
                return
            except OSError:
                return
            fields = dict(f.split("=", 1) for f in data.decode(errors="replace").split("\0") if "=" in f)
            if fields.get("SUBSYSTEM") == "ftec_tuning":
                self.changed.emit(fields.get("ACTION", ""))

"""Fake /sys/class/ftec_tuning tree mirroring a CSL DD, for running without hardware.

FakeBase emulates the base's six setups (SET 1-5 and A SET): call sync() regularly (tests do it while
pumping events) and a change of the SLOT file swaps the value files to that setup's stored values, like
the real base does. `driver` picks the sysfs flavor: "0.3.0" (SLOT is auto/1-5, `rim_id`, a rim class
device) or "0.2.3" (SLOT is the base's raw slot byte, 1 = A SET, `wheel_id`, 9 single-color LEDs on the
HID device). `leds="rgb"` gives the rim a Formula-style set of 9 RGB rev LEDs and 3+3 flag LEDs (0.3.0).
"""
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from fanatec_pitbox.device import AUTO, from_raw, to_raw

KEYS = "SEN FF FFS NDP NFR NIN INT FEI FOR SPR DPR SHO BLI ACP brF FUL".split()
DEFAULT = dict(SEN=2530, FF=100, FFS=1, NDP=50, NFR=0, NIN=0, INT=11, FEI=100, FOR=100, SPR=100, DPR=100,
               SHO=100, BLI=101, ACP=1, brF=50, FUL=0)
CSL_DD_SLOT2 = dict(DEFAULT, SEN=1080, NDP=15, INT=6, brF=90)
SLOTS = (1, 2, 3, 4, 5, AUTO)


class FakeBase:
    def __init__(self, root: Path, name="0003:0EB7:0020.0003", active=2, driver="0.3.0",
                 rim="CSL Steering Wheel Universal Hub", leds=None):
        self.dev = root / name
        self.driver = driver
        hid = self.dev / "device"
        hid.mkdir(parents=True, exist_ok=True)
        self.slots = {n: dict(DEFAULT) for n in SLOTS}
        self.slots[2] = dict(CSL_DD_SLOT2)
        self.slots[AUTO]["FUL"] = 100
        self.active = active
        self._put(self.slots[active])
        self.write_slot(active)
        (self.dev / "advanced_mode").write_text("1\n")
        (self.dev / "RESET").write_text("")
        (hid / "fw_version").write_text("2305\n")
        (hid / "display").write_text("")
        if driver == "0.2.3":
            (hid / "wheel_id").write_text("0x08\n")
            for n in range(1, 10):
                self._led(hid / "leds" / f"{name}::RPM{n}", 1, rgb=False)
        else:
            (self.dev / "CENTER").write_text("")
            (hid / "rim_id").write_text("17\n")
            (hid / "fw_version_rim").write_text("8\n")
            if rim:
                wheel = hid / "ftec_wheel" / name
                wheel.mkdir(parents=True, exist_ok=True)
                (wheel / "name").write_text(rim + "\n")
                if leds == "rgb":
                    for led in [f"RPM{n}" for n in range(1, 10)] + [f"{s}FLAG{n}" for s in "RL" for n in (1, 2, 3)]:
                        self._led(wheel / f"{name}:0a:RGB:{led}", 255, rgb=True)

    @staticmethod
    def _led(path: Path, top: int, rgb: bool):
        path.mkdir(parents=True)
        # as the driver starts them: RGB LEDs at full brightness but color 0 0 0 (dark)
        (path / "brightness").write_text(f"{top if rgb else 0}\n")
        (path / "max_brightness").write_text(f"{top}\n")
        if rgb:
            (path / "multi_intensity").write_text("0 0 0\n")

    def _put(self, values):
        for k, v in values.items():
            (self.dev / k).write_text(f"{v}\n")

    def write_slot(self, slot):
        """Put a setup number (SET 1-5 / AUTO) into SLOT the way this driver version shows it."""
        if self.driver == "0.2.3":
            text = str(to_raw(slot))
        else:
            text = "auto" if slot == AUTO else str(slot)
        (self.dev / "SLOT").write_text(text + "\n")

    def not_ready(self):
        """As after a reboot: the driver has no data from the base yet."""
        (self.dev / "SLOT").write_text("0\n" if self.driver == "0.2.3" else "-1\n")

    def read(self, key):
        text = (self.dev / key).read_text().strip()
        if key == "SLOT":
            if self.driver == "0.2.3":
                return from_raw(int(text)) or 0
            return AUTO if text == "auto" else max(int(text), 0)
        return int(text)

    def sync(self):
        if not self.dev.exists():
            return
        slot = self.read("SLOT")
        if slot == 0:
            return  # driver has no data from the base yet (after a reboot)
        self.slots[self.active] = {k: self.read(k) for k in KEYS}
        if slot != self.active:
            self.active = slot
            self._put(self.slots[slot])
        self.write_slot(slot)  # the driver shows what the base reports, whatever was written


class FakeLink(QObject):
    """Stands in for the hidraw TuningLink: the real brake force (address 0x0f) per setup.

    Like the real link it speaks the base's raw slot byte (1 = A SET, 2-6 = SET 1-5)."""

    report = Signal()

    def __init__(self, base: "FakeBase"):
        super().__init__()
        self.base = base
        self.brf = {n: 50 for n in SLOTS}  # by setup number, for readable tests
        self.brf[2] = 90
        self.writes = []
        self.seen_report = False  # like the real link: nothing known until the base sends a report

    @property
    def latest(self):
        if not self.seen_report or not self.base.dev.exists() or self.base.read("SLOT") == 0:
            return None
        data = bytearray(64)
        data[0], data[1], data[2] = 0xFF, 0x03, to_raw(self.base.active)
        data[0x0F] = self.brf[self.base.active]
        return bytes(data)

    @property
    def slot(self):
        return to_raw(self.base.active)

    def value(self, addr, slot):
        latest = self.latest
        if latest is None or (slot is not None and slot != self.slot):
            return None
        return latest[addr]

    def write(self, addr, value, slot):
        assert addr == 0x0F and slot == self.slot
        self.brf[self.base.active] = value
        self.writes.append((self.base.active, value))
        self.seen_report = True
        self.report.emit()

    def select(self, raw):
        # like the real base: switching makes it report the new setup, which also fills the driver's data
        slot = from_raw(raw)
        self.base.active = slot
        self.base._put(self.base.slots[slot])
        self.base.write_slot(slot)
        self.seen_report = True
        self.report.emit()

    def close(self):
        pass

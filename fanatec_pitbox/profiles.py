"""App-side storage in ~/.config/fanatec-pitbox.

- state.json: setup names (aliases), the last values seen per setup, and the loaded profile.
- profiles/*.toml: a profile is a snapshot of SET 1-5 of the wheel base plus their names, used to back
  up the base or swap a complete set. Only one profile is "loaded" at a time.

Setups are numbered as the base shows them: SET 1-5, plus A SET (AUTO here), which the app doesn't
offer or keep in profiles (the base can still be on it, picked on the wheel). Data saved before version 0.2 used the
numbers of hid-fanatecff 0.2.3, which were one off (1 = A SET, 2-5 = SET 1-4); see migrate_numbering().
"""

import json
import os
import re
import shutil
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .params import PROFILE_KEYS

CONFIG_DIR = Path(os.environ.get("FANATEC_PITBOX_CONFIG",
                                  Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "fanatec-pitbox"))
PROFILE_DIR = CONFIG_DIR / "profiles"
_OLD_CONFIG_DIR = CONFIG_DIR.parent / "fanatec-dash"  # the app's name before it became Fanatec Pitbox
STATE_FILE = CONFIG_DIR / "state.json"
SLOTS = range(1, 6)  # SET 1-5: editable, in profiles
AUTO = 6  # A SET: not offered in the app, but the base can be on it
NUMBERING = 2  # stored setup numbers match the base (see migrate_numbering)


def slot_label(n: int) -> str:
    return "A SET" if n == AUTO else f"Setup {n}"


def _old_to_new(n: int) -> int | None:
    """A setup number saved with hid-fanatecff 0.2.3's numbering, as the base numbers it."""
    return AUTO if n == 1 else n - 1 if 2 <= n <= 6 else None


@dataclass
class Profile:
    name: str
    slots: dict[int, dict[str, int]] = field(default_factory=dict)  # slot -> tuning values
    aliases: dict[int, str] = field(default_factory=dict)
    saved: str = ""
    path: Path | None = None

    def differs(self, slot_values: dict[int, dict[str, int]]) -> list[int]:
        """Setups whose known values differ from this profile."""
        out = []
        for slot, values in self.slots.items():
            seen = slot_values.get(slot)
            if seen and any(k in seen and seen[k] != v for k, v in values.items()):
                out.append(slot)
        return out


def _slug(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name.strip()).strip("-.")
    return slug or "profile"


def _toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)  # JSON string escaping is valid TOML basic-string syntax


def migrate_old_config() -> None:
    """Carry over setup names and profiles saved under the app's previous name."""
    if "FANATEC_PITBOX_CONFIG" not in os.environ and _OLD_CONFIG_DIR.is_dir() and not CONFIG_DIR.exists():
        _OLD_CONFIG_DIR.rename(CONFIG_DIR)


def migrate_numbering() -> None:
    """Renumber setups saved before NUMBERING 2 (hid-fanatecff 0.2.3's numbers, one off from the base).

    Names, last seen values and the last active setup move to the base's numbers; profiles too, after
    a copy of the profiles folder is kept in profiles-old-numbering/. A profile's old setup 1 was A SET,
    which profiles no longer hold, so it is dropped."""
    try:
        data = json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return  # nothing saved yet: new data is numbered right from the start
    if data.get("numbering", 1) >= NUMBERING:
        return
    for key in ("aliases", "seen"):
        data[key] = {str(new): v for k, v in data.get(key, {}).items()
                     if (new := _old_to_new(int(k))) is not None}
    if data.get("last_slot"):
        data["last_slot"] = _old_to_new(int(data["last_slot"]))
    if PROFILE_DIR.is_dir() and any(PROFILE_DIR.glob("*.toml")):
        backup = CONFIG_DIR / "profiles-old-numbering"
        if not backup.exists():
            shutil.copytree(PROFILE_DIR, backup)
        for path in PROFILE_DIR.glob("*.toml"):
            try:
                old = tomllib.loads(path.read_text())
            except (OSError, tomllib.TOMLDecodeError):
                continue
            slots, aliases = {}, {}
            for k in range(2, 7):
                table = old.get(f"setup{k}")
                if isinstance(table, dict):
                    n = _old_to_new(k)
                    slots[n] = {key: int(v) for key, v in table.items() if key in PROFILE_KEYS}
                    if table.get("name"):
                        aliases[n] = str(table["name"])
            save(Profile(old.get("name", path.stem), slots, aliases, old.get("saved", ""), path))
    data["numbering"] = NUMBERING
    STATE_FILE.write_text(json.dumps(data, indent=2) + "\n")


def load_all() -> list[Profile]:
    profiles = []
    for path in sorted(PROFILE_DIR.glob("*.toml")):
        try:
            data = tomllib.loads(path.read_text())
        except (OSError, tomllib.TOMLDecodeError):
            continue
        slots, aliases = {}, {}
        for n in SLOTS:
            table = data.get(f"setup{n}")
            if not isinstance(table, dict):
                continue
            if table.get("name"):
                aliases[n] = str(table["name"])
            slots[n] = {k: int(v) for k, v in table.items() if k in PROFILE_KEYS}
        if slots:
            profiles.append(Profile(data.get("name", path.stem), slots, aliases, data.get("saved", ""), path))
    return sorted(profiles, key=lambda p: p.name.lower())


def save(profile: Profile) -> Path:
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    path = profile.path or _free_path(profile.name)
    profile.saved = profile.saved or time.strftime("%Y-%m-%d %H:%M")
    lines = [f"name = {_toml_str(profile.name)}", f"saved = {_toml_str(profile.saved)}"]
    for n in SLOTS:
        if n not in profile.slots:
            continue
        lines += ["", f"[setup{n}]"]
        if profile.aliases.get(n):
            lines.append(f"name = {_toml_str(profile.aliases[n])}")
        lines += [f"{k} = {profile.slots[n][k]}" for k in PROFILE_KEYS if k in profile.slots[n]]
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n")
    tmp.replace(path)
    profile.path = path
    return path


def rename(profile: Profile, new_name: str) -> None:
    old = profile.path
    profile.name = new_name
    profile.path = _free_path(new_name, keep=old)
    save(profile)
    if old and old != profile.path:
        old.unlink(missing_ok=True)


def delete(profile: Profile) -> None:
    if profile.path:
        profile.path.unlink(missing_ok=True)


def _free_path(name: str, keep: Path | None = None) -> Path:
    base = _slug(name)
    path, n = PROFILE_DIR / f"{base}.toml", 2
    while path.exists() and path != keep:
        path, n = PROFILE_DIR / f"{base}-{n}.toml", n + 1
    return path


class State:
    """Small persisted app state; JSON keys are strings, exposed here with int slot numbers."""

    def __init__(self):
        try:
            data = json.loads(STATE_FILE.read_text())
        except (OSError, ValueError):
            data = {}
        self.aliases: dict[int, str] = {int(k): v for k, v in data.get("aliases", {}).items() if v}
        self.seen: dict[int, dict[str, int]] = {int(k): v for k, v in data.get("seen", {}).items()}
        self.loaded: str | None = data.get("loaded")
        self.last_slot: int | None = data.get("last_slot")  # to ask the base for its data after a reboot
        self.last_advanced: bool = data.get("last_advanced", True)
        self.onboarded: bool = data.get("onboarded", False)  # first-run baseline offer was shown
        self.models: dict[str, str] = data.get("models", {})  # USB product id (hex) -> chosen model key

    def save(self):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        data = {"aliases": {str(k): v for k, v in self.aliases.items()},
                "seen": {str(k): v for k, v in self.seen.items()},
                "loaded": self.loaded,
                "last_slot": self.last_slot,
                "last_advanced": self.last_advanced,
                "onboarded": self.onboarded,
                "models": self.models,
                "numbering": NUMBERING}
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n")
        tmp.replace(STATE_FILE)

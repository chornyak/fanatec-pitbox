<img src="fanatec_pitbox/icons/fanatec-pitbox.svg" width="96" align="right" alt="">

# Fanatec Pitbox

A small Linux desktop app for tuning Fanatec wheel bases: the tuning menu, the base's 5 setups, a live input
test, the rim's display and LEDs, and backups of your setups. It is a graphical helper on top of the
**[hid-fanatecff](https://github.com/gotzl/hid-fanatecff)** kernel driver.

![Tuning: the base's 5 setups and every tuning setting, with unwritten changes highlighted](docs/screenshots/tuning.png)

| Input test | Rim: display and LEDs |
|---|---|
| ![Live steering, pedals and shifter, and center calibration](docs/screenshots/input-test.png) | ![The rim's 3-digit display and its rev and flag LEDs](docs/screenshots/rim.png) |
| **Settings, profiles & backup** | |
| ![Wheel base info, system check and profiles of all 5 setups](docs/screenshots/settings.png) | |
| **Welcome: system check** | **Recommended baseline** |
| ![First start: a check of everything the app needs, then your wheel base and a starting point](docs/screenshots/welcome.png) | ![Current vs recommended values, with what changes highlighted](docs/screenshots/baseline.png) |

## Credit where it's due

All the hard work is done by **[hid-fanatecff](https://github.com/gotzl/hid-fanatecff)** by
[gotzl](https://github.com/gotzl) and its contributors: the driver that makes Fanatec wheel bases, force
feedback and the tuning menu work on Linux at all. Fanatec Pitbox only reads and writes what that driver
exposes, so you can tune your base with sliders instead of editing sysfs files. If this app is useful to you,
please consider supporting and starring the driver project.

The recommended baseline comes from Fanatec's own
[Recommended Settings](https://forum.fanatec.com/topic/541-iracing-pc-fanatec-recommended-settings/) post on the
Fanatec Community forum (its values are close to Fanatec's recommendations for other sims too); the app links to it as
the source.

## Why this exists

I built this for my own sim racing setup on Linux, because tuning the base meant writing values into sysfs files
one by one. It was created together with [Claude](https://claude.com/claude-code) (Anthropic's AI coding
assistant), out of personal need. I'm sharing it in case others find it helpful, or want to build on it. It is
not affiliated with or endorsed by Fanatec / Endor AG.

## Features

- **Tuning.** All tuning menu settings of your base (SEN, FF, FFS, NDP, NFR, NIN, INT, FEI, FOR, SPR, DPR, SHO,
  BLI, BRF, …), laid out like Fanatec's own app, with a short explanation of each setting on hover.
  Nothing is written until you click *Write to wheel base*; unwritten changes are highlighted and can be reverted.
- **Setups.** The base stores 5 setups (SET 1–5) and runs the active one. Switch between them in the app (or on
  the wheel; the app follows) and give them names such as the game they are for. The base also has an A SET; the
  app doesn't offer it, since no game we tested uses it, but shows its values if it's picked on the wheel.
- **Input test.** Live view of steering (angle and position within your SEN range), clutch, brake, throttle and
  handbrake, plus shifter and paddle inputs. The brake bar turns yellow at 100%, which makes setting BRF easy.
  *Set center…* makes the wheel's current position its center (hid-fanatecff 0.3.0).
- **Rim.** The mounted rim's name and firmware, the 3-digit display (type text and see exactly what the rim will
  show) and the rim's LEDs: switch each rev and flag LED on or off, pick colors on RGB rims, or run a test.
  Games that support Fanatec wheels drive these themselves while they run.
- **Profiles & backup.** Save all 5 setups (and their names) as a profile and load them back. The current setups
  are backed up automatically before a profile is loaded or the tuning mode is changed.
- **Recommended baseline.** Never tuned your wheel base? On first start the app asks which wheel base you have and
  offers to start from Fanatec's recommended baseline, with your current values shown next to the recommended ones
  so you can see what changes. It's written to your current setup after a backup, or you keep your settings as they
  are. Available any time under *Setup tools → Recommended baseline…* on the Tuning page, next to *Reset to factory
  defaults…*.
- **System check.** On first start, and any time with *Check* on the Settings page: the app checks the driver, the
  wheel base, permissions and the axis deadzone, and shows the exact command to fix anything that's missing.
- **Switch setups from Steam.** Put `fanatec-pitbox --setup 3 %command%` in a game's launch options and the wheel base
  switches to that setup when the game starts (*Settings → Launch from Steam* has the line for each setup, ready
  to copy). If anything goes wrong, the game still starts.
- **Standard / Advanced mode** mirrors the base's own tuning menu.

## Requirements

- Linux with the [hid-fanatecff](https://github.com/gotzl/hid-fanatecff) driver installed and working
  (on Arch/CachyOS: the AUR package `hid-fanatecff-dkms`). Version 0.3.0 or newer is recommended: the rim's
  name and LEDs and center calibration need it. 0.2.3 works for everything else.
- Your user in the `games` group, which the driver's udev rule gives write access to the tuning settings:
  `sudo usermod -aG games $USER`, then log out and in again (on KDE Plasma a reboot may be needed).
- Python 3.11+ and PySide6 (Arch/CachyOS: `sudo pacman -S pyside6`).
- Recommended: `evdev-joystick` (Arch: `joyutils`), so the driver's udev rule can remove the axis deadzone.

## Install and run

**Arch / CachyOS:** build and install it as a package with the included PKGBUILD. That gives you the
`fanatec-pitbox` command and a launcher entry, and pacman can remove it cleanly. It builds the latest release.

```
git clone https://github.com/chornyak/fanatec-pitbox.git
cd fanatec-pitbox/packaging/arch
makepkg -si
```

**Any distribution:** run it straight from the checkout.

```
git clone https://github.com/chornyak/fanatec-pitbox.git
cd fanatec-pitbox
./fanatec-pitbox          # start the app
./install-desktop.sh      # optional: add "Fanatec Pitbox" to your application launcher
```

From the command line (no window): `fanatec-pitbox --list` shows the setups, and
`fanatec-pitbox --setup 3 [game command]` makes SETUP 3 active (a setup name you gave it in the app works too), then
runs the game command if one is given.

## Tested hardware

- CSL DD wheel base (driver 0.2.3 and 0.3.0), ClubSport Pedals V3 and ClubSport Shifter SQ connected to the base.
- Rims: CSL Universal Hub V2 (display) and ClubSport Formula V2.5 X (display, 9 RGB rev LEDs and 3+3 flag LEDs;
  the driver names it "ClubSport Steering Wheel Formula V2", which shares its rim id).

Other bases supported by the driver should work for tuning, since the app only shows the settings the driver
exposes for your base. The input test's mapping was captured on the hardware above; other pedals, handbrakes or
bases may report their inputs differently. Reports and contributions are welcome.

## Notes on the driver

A few things found while building this, which may help others (and may be fixed in the driver in future):

- **Brake force (BRF).** The driver's `brF` file (0.2.3 and 0.3.0) writes tuning address 0x10, which the base
  stores but does not apply. The brake force the base actually uses, and that Fanatec's own app sets, is at
  address 0x0f. Fanatec Pitbox reads and writes it through the driver's hidraw device. This was found with a USB
  capture of the official app (`references/BRF_log.pcapng`).
- **After a reboot**, if the base stayed powered on, the driver has no tuning data until the base reports it,
  and every value reads 0. The base only reports when something changes, so the app briefly selects another
  setup and switches back (Advanced mode only).
- **Setup numbers.** hid-fanatecff 0.2.3 showed the base's raw setup byte (1 = A SET, 2 = SET 1, …); 0.3.0
  shows the numbers the base itself shows. The app uses the base's numbers with either driver. Setup names,
  profiles and Steam lines saved by app version 0.1 are converted on first start (a copy of the old profiles is
  kept in `profiles-old-numbering/`); check any `--setup N` launch options you set up: N is now the number shown
  on the base.
- On the CSL DD, switching the base to Standard mode and back can overwrite the active setup. The app asks first
  and backs up all setups before changing the mode.

## Configuration

Setup names, the last-seen values of each setup and profiles are stored in `~/.config/fanatec-pitbox/`.
Profiles are small TOML files, one per profile.

## Development

```
QT_QPA_PLATFORM=offscreen python -m unittest discover tests   # runs against a fake wheel base, no hardware needed
FANATEC_PITBOX_SYSFS=/path/to/fake FANATEC_PITBOX_CONFIG=/tmp/cfg python -m fanatec_pitbox
python tools/probe_inputs.py                                  # step-by-step check of which input is which
```

## License

GPL-2.0, the same license as the [hid-fanatecff](https://github.com/gotzl/hid-fanatecff) driver; see
[LICENSE](LICENSE). Forks and improvements are very welcome.

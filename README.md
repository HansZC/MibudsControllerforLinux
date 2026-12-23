# MiBudsController Linux

> Unofficial Linux controller for Xiaomi / Redmi earbuds, built on BlueZ and the RCSP protocol over Bluetooth Classic RFCOMM. Tested with Redmi Buds 8 Pro.

MiBudsController Linux is a desktop application written in Python with GTK 4 and libadwaita. It is inspired by [FallenLeeee/MiBudsController](https://github.com/FallenLeeee/MiBudsController) (Windows) and follows the feature ideas of [OpenFreebuds](https://github.com/melianmiko/OpenFreebuds) (desktop tray controller for wireless earbuds): a live system tray icon, battery readouts, quick noise-control actions, background refresh, notifications and a local HTTP API for scripting.

Current version: **0.3.4**

中文文档：[README.zh-CN.md](README.zh-CN.md)

## Release highlights (0.3.4)

- **Touch gesture customization**: customize single tap, double tap, triple tap, long press and swipe actions for the left and right earbuds separately (RCSP config `0x0002`), including which noise control modes the long press cycles through (config `0x000A`, at least two modes). Verified on Redmi Buds 8 Pro firmware 1.3.8.3.
- **Find earbuds**: ring the left, right or both earbuds with their built-in locator tone (config `0x0009`), with a hearing-safety confirmation before ringing, a stop button and 30-second auto-stop.
- **Faster disconnect detection**: a BlueZ watchdog checks the system Bluetooth connection every 5 seconds and reports a dropped session within about 10 seconds, instead of showing stale battery readings for up to an hour. Query errors never mark the session lost, and the poll fallback now needs two consecutive fully unanswered polls.
- **Auto-reconnect fix**: reconnecting during automatic retry could discard the successful reconnect and leak the RFCOMM session, after which every attempt failed with `Errno 16` (device or resource busy) and all controls stayed greyed out. Fixed.
- Includes all 0.3.3 features: tray battery icon, manual noise cancelling level slider and Bluetooth audio detection fixes.

## 0.3.3 highlights

- **Battery level in the tray icon**: the lower earbud's battery percentage (or the charging case when no earbud reports) is drawn directly into the tray icon through `IconPixmap`, so the level is visible on KDE Plasma where `XAyatanaLabel` is ignored. Panels with label support still show the left / right / case label; the static mode icon returns when the battery display is off, no level is known or the earbuds are disconnected.
- **Manual noise cancelling level**: Redmi Buds 8 Pro users get a 20-step noise cancelling strength slider (wire values 0–19, shown as levels 1–20, light to deep; config `0x0B`). The encoding, range and write/read-back were verified on firmware 1.3.8.3. It is shown only in Noise cancelling mode and disabled while Adaptive ANC is active; adjusting the slider disables Adaptive ANC first.
- **Bluetooth audio and codec detection**: audio probing now matches BlueZ addresses case-insensitively, accepts more Bluetooth sink node layouts, falls back to `pactl` when `pw-dump` misses the sink, and prefers the negotiated PCM sample specification over format capability lists. When detection still fails, the Audio page shows a visible diagnostics result instead of only "No Bluetooth audio output detected".
- **Faster control changes**: changing noise cancelling or another configuration now re-reads only the changed item instead of the full state, so controls become responsive again in about a second; partial read-backs keep the previous battery and configuration readings.
- **More robust connection handling**: a single failed write/read-back or one unanswered poll no longer marks the session as lost; the session only goes offline after three consecutive polls with no answer at all, and background worker failures always restore control sensitivity.
- **EasyEffects**: when EasyEffects is not installed, the button now opens its Flathub page in the default browser; when installed, it launches EasyEffects directly.
- Includes all 0.3.2 features: KDE Plasma tray refresh fix and mini panel behavior.

## 0.3.2 highlights

- **KDE Plasma tray fix**: tray properties now use the standard StatusNotifierItem types, emit the `NewIcon` / `NewTitle` / `NewToolTip` signals KDE listens to, and ship theme-aware symbolic icons, so the icon refreshes correctly and stays visible on dark panels.
- **Mini panel**: clicking "Main window" now closes the mini panel automatically.
- Includes all 0.3.1 features: Adaptive ANC, the Spatial audio sub-menu, UI refinements, Arch Linux packaging and experimental ARM64 builds.

## 0.3.1 highlights

- **Adaptive ANC**: the Adaptive ANC switch now reads and writes the earbuds' configuration and is verified on Redmi Buds 8 Pro; the duplicate "Smart noise" entry was removed because it aliases Adaptive ANC on tested firmware.
- **Spatial audio**: a dedicated Spatial audio sub-menu is available under Sound, covering immersive sound, Xiaomi / Dolby audio mode, head tracking, virtual surround and scene rendering. It uses the correct write and readback channels so the interface stays in sync with the earbuds.
- **UI refinements**: device controls are grouped more clearly, unsupported controls are disabled automatically, and the interface refreshes after each readback.
- **Arch Linux package**: a prebuilt architecture-independent (`any`) package and PKGBUILD / `.SRCINFO` are available for Arch Linux users.
- **Experimental ARM64 packages**: ARM64 AppImage and deb builds are published for testing. No real ARM64 Linux device was available, so they have not been verified on physical hardware yet; see [Experimental ARM64 packages](#experimental-arm64-packages).

## Features

- Localized interface: **English by default**, Simplified Chinese available in Settings (restart required to apply)
- Discover paired Xiaomi / Redmi earbuds through BlueZ and look up the vendor control service RFCOMM channel dynamically
- RFCOMM connection with SAFER+ authentication and RCSP session handling
- Live battery levels for both earbuds and the charging case
- Firmware version, VID/PID and RFCOMM channel display
- Noise cancelling modes: Off / Noise cancelling / Transparency
- Manual noise cancelling strength slider with 20 levels (light to deep) on Redmi Buds 8 Pro
- Low latency mode toggle
- Extra device controls over RCSP: Adaptive ANC and a Spatial audio sub-menu (immersive sound, Xiaomi / Dolby audio mode, head tracking, virtual surround and scene rendering; verified on Redmi Buds 8 Pro and shown only when the earbuds report them)
- Find earbuds: ring the left, right or both earbuds with their built-in locator tone (RCSP config `0x09`), with a hearing-safety confirmation before ringing and automatic stop after 30 seconds
- Touch gestures: customize single tap, double tap, triple tap, long press and swipe actions for the left and right earbuds, plus the long-press noise control cycle (RCSP configs `0x02` and `0x0A`)
- Disconnect detection: a BlueZ watchdog checks the system Bluetooth connection every 5 seconds so a dropped session is reported within about 10 seconds instead of showing stale battery readings
- Automatic reconnect with exponential backoff, connect on startup
- System tray (StatusNotifierItem + DBusMenu):
  - icon changes with the active noise cancelling mode
  - battery percentage drawn into the tray icon (works on KDE Plasma); optional left / right / case label for AppIndicator-based panels
  - menu with battery levels, noise cancelling modes, low latency, reconnect, disconnect and quit
- Background status polling (configurable interval) so the tray and window stay up to date
- Low battery system notifications with configurable threshold
- Mini panel with battery, noise cancelling and a close button
- Custom title bar minimize button that always hides to the window tray on GNOME Wayland
- Start at login (user-level `~/.config/autostart`, no sudo)
- Bluetooth audio information from PipeWire with a `pactl` fallback and visible diagnostics (negotiated codec, profile, sample rate, channels, PCM format)
- EasyEffects detection, launch and Flathub installation link
- Built-in local HTTP JSON API on `127.0.0.1` for scripting and remote control
- RCSP frame / protocol log viewer
- Demo mode that never connects to or writes real earbuds
- KDE Plasma integration: the tray uses the native KDE StatusNotifierItem + com.canonical.dbusmenu protocol, desktop entry includes KDE categories and StartupWMClass, and the "System sound settings" action opens `systemsettings multimedia`
- Packages: AppImage, deb, RPM (GPG signed), Arch Linux package (`any`), plus experimental ARM64 AppImage and deb builds

## Screenshots

The screenshots below were taken from an earlier Chinese build; the layout is the same.

### Device page
![Device page](docs/screenshots/device.png)

### Sound settings
![Sound settings](docs/screenshots/sound.png)

### Protocol log
![Protocol log](docs/screenshots/log.png)

### Audio management
![Audio management](docs/screenshots/audio-v02.png)

### Mini panel
![Mini panel](docs/screenshots/mini-v02.png)

## Supported devices

### Verified device
- **Redmi Buds 8 Pro**
- Tested firmware: `1.3.8.3`
- Tested on Fedora Linux 45, BlueZ, Bluetooth Classic

Other Xiaomi / Redmi earbuds may support a subset of features. Protocol, firmware and feature mapping may differ; compatibility is not guaranteed.

### System requirements
- Linux desktop (GNOME or KDE Plasma)
- BlueZ Bluetooth service
- Bluetooth adapter supporting Bluetooth Classic RFCOMM
- Earbuds already paired through system Bluetooth
- x86_64 or ARM64 architecture (x86_64 builds are verified; ARM64 builds are experimental)

> BLE-only adapters cannot be used: the vendor control service is not exposed via plain BLE GATT.

## How it works

1. The app lists paired devices through BlueZ D-Bus.
2. It queries the SDP record of control service `0000fd2d-0000-1000-8000-00805f9b34fb` with `libbluetooth`.
3. It reads the RFCOMM channel from the protocol descriptor and opens a socket.
4. SAFER+ challenge/response authentication is performed.
5. RCSP frames read device info, run info and configuration values.
6. Noise cancelling, low latency and other configuration values are written and then read back.

The RFCOMM channel is resolved dynamically. Redmi Buds 8 Pro used channel `28` on the test device; other devices or firmware may differ.

## Installation

### AppImage
```bash
chmod +x MiBudsController-0.3.4-x86_64.AppImage
./MiBudsController-0.3.4-x86_64.AppImage
```

The AppImage bundles Python, GTK 4, libadwaita and Bluetooth libraries, but still needs a compatible glibc, D-Bus and BlueZ from the host. It was built on Fedora 45; older systems may fail due to the glibc version. An experimental ARM64 build is also published as `MiBudsController-0.3.4-aarch64.AppImage`; see [Experimental ARM64 packages](#experimental-arm64-packages).

### Fedora / RHEL RPM
The RPM is GPG signed. If you have the public key file (`mibuds-controller-signing-key.asc`), import it first:
```bash
sudo rpmkeys --import ./mibuds-controller-signing-key.asc
```
Then install:
```bash
sudo dnf install ./mibuds-controller-0.3.4-1.fc45.noarch.rpm
```
Signing key fingerprint:
```text
EAC41C9F4C8C63F97F98710A7CCBE5B4D4FED2BE
```

### Debian / Ubuntu DEB
```bash
sudo apt install ./mibuds-controller_0.3.4-1_amd64.deb
```

For ARM64, an experimental `mibuds-controller_0.3.4-1_arm64.deb` build is available; see [Experimental ARM64 packages](#experimental-arm64-packages).

### Arch Linux
Install the prebuilt package:
```bash
sudo pacman -U ./mibuds-controller-0.3.4-1-any.pkg.tar.zst
```

Or build it from source with the included PKGBUILD:
```bash
cd packaging/arch
makepkg -si
```

The package is architecture-independent (`any`) and can also be installed on Arch Linux ARM systems, subject to the same ARM64 experimental caveat.

### Experimental ARM64 packages
Experimental ARM64 builds are published on the Releases page:

- `MiBudsController-0.3.4-aarch64.AppImage`
- `mibuds-controller_0.3.4-1_arm64.deb`

These packages were assembled without access to a physical ARM64 Linux device. They were only smoke-checked under emulation (Python, GTK 4 / libadwaita / Gio imports and package structure), and have **not been tested on real ARM64 hardware**. Bluetooth / BlueZ integration, host library compatibility, tray behavior and real earbud control may differ from the verified x86_64 builds. Feedback and issue reports from ARM64 testers are welcome.

The `noarch` RPM and the `any` Arch Linux package can also be installed on ARM64 systems, with the same caveat that ARM64 runtime behavior is untested on physical hardware.

### From source
Fedora:
```bash
sudo dnf install python3 python3-gobject gtk4 libadwaita python3-dbus bluez bluez-libs
./mibuds-gui
```
Debian / Ubuntu:
```bash
sudo apt install python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-dbus bluez libbluetooth3
./mibuds-gui
```
Package names and versions may vary between distributions.

## Usage

1. Pair and connect Redmi Buds 8 Pro in system Bluetooth settings.
2. Start `mibuds-gui`.
3. Select the earbuds under "Devices" and click "Connect".
4. View battery, firmware and noise cancelling state on the device page, and adjust the manual noise cancelling level slider when Noise cancelling mode is active.
5. Use "Sound" to toggle low latency and Adaptive ANC, and open the "Spatial audio" sub-menu for immersive sound, audio mode, head tracking, virtual surround and scene rendering.
6. Use "Audio" to inspect the PipeWire codec, profile and sample rate, or launch EasyEffects (or open its Flathub page) for Linux system EQ.
7. Use "Settings" to configure auto reconnect, startup connection, minimize to tray, autostart, language, refresh interval, tray battery display, low battery notifications and the local HTTP API.

"Disconnect" only closes the RCSP session held by the app and does **not** disconnect system Bluetooth audio. After an unexpected session loss the app retries with exponential backoff by default; click "Stop retry" or turn off "Auto reconnect" to stop.

The tray menu provides "Open main window", "Mini panel", battery levels, noise cancelling modes, "Low latency", "Reconnect", "Disconnect" and "Quit". The title bar minimize button always hides the window to the tray. On GNOME Wayland the compositor does not report native minimize state, so native minimize (window menu / Super+H) only goes to the taskbar; use the title bar minimize button to hide to the tray.

### Local HTTP API

Enable "Local HTTP API" in Settings. The server binds to `127.0.0.1` only (default port `8765`).

```bash
curl http://127.0.0.1:8765/status
curl -X POST http://127.0.0.1:8765/anc -H 'Content-Type: application/json' -d '{"mode": "anc"}'
curl -X POST http://127.0.0.1:8765/noise_level -H 'Content-Type: application/json' -d '{"level": 10}'
curl -X POST http://127.0.0.1:8765/low_latency -H 'Content-Type: application/json' -d '{"enabled": true}'
curl -X POST http://127.0.0.1:8765/config/0x25 -H 'Content-Type: application/json' -d '{"value": "01"}'
```

Endpoints:
- `GET /status` → connection state, device, battery, ANC mode, low latency and configs
- `POST /anc` → `{"mode": "off" | "anc" | "transparency"}` or `0 | 1 | 2`
- `POST /noise_level` → `{"level": 1..20}` (manual noise cancelling strength, light to deep; turns off Adaptive ANC first)
- `POST /low_latency` → `{"enabled": true | false}`
- `POST /config/<hex id>` → `{"value": "<hex bytes>"}` (for example `0x25`)
- `POST /reconnect`, `POST /disconnect`, `POST /refresh`, `POST /show`, `POST /mini`

Actions are queued onto the GUI thread and return `202 Accepted` with `{"ok": true, ...}`; invalid requests return `400`, unavailable actions (not connected / busy) return `409`.

### Demo mode
```bash
./mibuds-gui --demo
```

### CLI probe
The CLI probe is read-only and does not expose write commands.
```bash
./mibuds-probe list
./mibuds-probe inspect --address 24:B2:31:96:68:50 --json
./mibuds-probe --verbose probe --address 24:B2:31:96:68:50 --no-connect --timeout 8 --json
```
If SDP fails but the channel is known:
```bash
./mibuds-probe --verbose probe --address 24:B2:31:96:68:50 --channel 28 --no-connect --json
```
`--no-connect` uses the current system connection state and does not ask BlueZ to connect.

## Project structure

```text
.
├── mibuds-gui                 # GTK GUI entry point
├── mibuds-probe               # Read-only protocol probe entry point
├── mibuds_probe/
│   ├── audio.py               # PipeWire codec info and EasyEffects helpers
│   ├── bluez.py               # BlueZ D-Bus, SDP lookup and RFCOMM transport
│   ├── client.py              # RCSP session, authentication and state/config I/O
│   ├── cli.py                 # Command line interface
│   ├── gui.py                 # GTK 4 / libadwaita GUI
│   ├── http_api.py            # Local HTTP JSON control API
│   ├── i18n.py                # English (default) / Simplified Chinese strings
│   ├── protocol.py            # RCSP frames, SAFER+, TLV and config constants
│   ├── settings.py            # User settings and autostart
│   ├── tray.py                # StatusNotifierItem tray and DBusMenu
│   ├── assets/tray-icons/     # Custom tray icons (hicolor theme) per ANC mode
│   └── __init__.py            # Version
├── packaging/                 # Desktop entry, icons, Arch PKGBUILD, RPM spec and build script
├── tests/                     # Protocol, session, GUI, tray, HTTP API and i18n tests
├── docs/screenshots/          # README screenshots
└── LICENSE                    # MIT
```

## Development and testing
```bash
python3 -m unittest discover -s tests -v
```
GUI tests need an available display (`DISPLAY` or `WAYLAND_DISPLAY`) and tray tests need a session D-Bus; otherwise they are skipped automatically.

## Known limitations

- GNOME Wayland does not expose native minimize state, so native minimize cannot hide to the tray.
- Global hotkeys are not implemented; on Wayland global shortcuts are restricted. Use the HTTP API together with desktop shortcut tools if needed.
- The interface is GTK 4 / libadwaita. KDE Plasma integration relies on the native StatusNotifierItem/DBusMenu protocols and desktop entry integration; there is no separate Qt build yet.
- In-ear detection, gesture configuration and in-device EQ are not exposed by the currently known RCSP implementation; EQ is provided via EasyEffects for Linux system audio.
- Multi-device profiles and a pairing wizard are not included.
- ARM64 packages are experimental: they were built and smoke-tested under emulation but have not been verified on physical ARM64 hardware.
- "Smart noise" is not exposed separately: on tested firmware it maps to the same configuration as Adaptive ANC (`0x25`).
- The manual noise cancelling level slider is enabled only for Redmi Buds 8 Pro (`VID/PID 2717:50e3`) and hidden as unsupported on other models.

## Troubleshooting

### Earbuds not found
- Confirm the earbuds are paired in system Bluetooth.
- Confirm the device name contains `Redmi`, `Xiaomi` or `Buds`.
- Run `./mibuds-probe list` to check whether BlueZ sees the device.
- Use `--address` to specify the Bluetooth MAC address.

### Tray icon missing or not updating
- Make sure the "AppIndicator and KStatusNotifierItem Support" extension is enabled on GNOME (KDE Plasma supports StatusNotifierItem natively).
- The app registers with `org.kde.StatusNotifierWatcher`; the icon stays visible while disconnected.
- Property and icon changes are sent through standard `PropertiesChanged` signals. If the icon stays offline after connecting, use 0.2.5 or newer and restart the app.
- Check registration:
```bash
gdbus call --session --dest org.kde.StatusNotifierWatcher \
  --object-path /StatusNotifierWatcher \
  --method org.freedesktop.DBus.Properties.Get \
  org.kde.StatusNotifierWatcher RegisteredStatusNotifierItems
```

### Connection timeout
- Make sure the earbuds are powered on (open the charging case if needed).
- Connect once manually in system Bluetooth.
- Disconnect the earbuds from other phones or computers.
- Check `bluetoothctl info <MAC>` for `Connected`.

### Bluetooth audio information is not detected
- Make sure `pw-dump` (PipeWire) or `pactl` (PulseAudio / pipewire-pulse) is installed.
- When no Bluetooth sink is found, the Audio page shows an "Audio diagnostics" row with the probe result.
- Refresh after connecting both the earbuds and the Bluetooth audio profile.
- On KDE, verify the profile in System Settings; the app only reads the negotiated state.

### SDP lookup fails or "Host is down"
- SDP usually requires the earbuds to be connectable.
- Connect through system Bluetooth first, then run `inspect` or `probe`.
- Check `systemctl status bluetooth`.

### fd2d service not found
- The current model may not expose the vendor control service.
- Firmware or regional versions may differ.
- Check `has_control_service` in `./mibuds-probe list --json`.

### SAFER+ authentication fails
- Use `--verbose` to save and inspect TX/RX frames.
- Make sure no other app is holding the vendor control channel.
- Different firmware may use authentication variants that need further adaptation.

### State does not change after writing
- Wait for the automatic read-back to finish.
- Check the log for an unexpected ACK with opcode `0x00`.
- Some capabilities are limited by firmware, region or current earbud state.

## Safety and privacy
- Unofficial project; not affiliated with Xiaomi / Redmi.
- Only sends RCSP commands to the paired earbuds selected by the user.
- The CLI probe only reads data and never writes earbud settings.
- The HTTP API binds to `127.0.0.1` by default and is disabled unless enabled in Settings.
- No telemetry, cloud services or remote uploads.
- Protocol logs only live in the current process and are not persisted automatically.

Use at your own risk and back up important earbud settings.

## License
MIT License, see [LICENSE](LICENSE).

SAFER+ implementation derived from Gadgetbridge authentication code; protocol reference from FallenLeeee/MiBudsController.

## Acknowledgements
- [FallenLeeee/MiBudsController](https://github.com/FallenLeeee/MiBudsController)
- [melianmiko/OpenFreebuds](https://github.com/melianmiko/OpenFreebuds)
- [Gadgetbridge](https://github.com/Freeyourgadget/Gadgetbridge)
- [BlueZ](https://github.com/bluez/bluez)
- GTK 4, libadwaita and KDE communities

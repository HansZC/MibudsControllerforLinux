Name:           mibuds-controller
Version:        0.3.4
Release:        1%{?dist}
Summary:        Linux controller for Redmi Buds 8 Pro

License:        MIT
URL:            https://github.com/FallenLeeee/MiBudsController
BuildArch:      noarch
Source0:        %{name}-%{version}.tar.gz

Requires:       python3
Requires:       python3-gobject
Requires:       gtk4
Requires:       libadwaita
Requires:       python3-dbus
Requires:       bluez-libs
Requires:       bluez

%description
Unofficial Linux controller for Redmi Buds 8 Pro and compatible
Xiaomi / Redmi earbuds. Uses BlueZ and the RCSP protocol over
Bluetooth Classic RFCOMM. Includes an English-default localized
GTK GUI, system tray, background polling, notifications and a
local HTTP control API.

%prep
%setup -q
%build
%install
mkdir -p %{buildroot}%{_bindir}
mkdir -p %{buildroot}%{_libdir}/mibuds-controller
mkdir -p %{buildroot}%{_datadir}/applications
mkdir -p %{buildroot}%{_datadir}/icons/hicolor/scalable/apps
cp -a %{_builddir}/%{name}-%{version}/. %{buildroot}%{_libdir}/mibuds-controller/
rm -f %{buildroot}%{_libdir}/mibuds-controller/HANDOFF.md
find %{buildroot}%{_libdir}/mibuds-controller -type d -name __pycache__ -prune -exec rm -rf {} +
install -m 0755 packaging/mibuds-gui %{buildroot}%{_bindir}/mibuds-gui
install -m 0755 packaging/mibuds-probe %{buildroot}%{_bindir}/mibuds-probe
install -m 0644 packaging/mibuds-controller.desktop %{buildroot}%{_datadir}/applications/mibuds-controller.desktop
install -m 0644 packaging/mibuds-controller.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/mibuds-controller.svg

%files
%{_bindir}/mibuds-gui
%{_bindir}/mibuds-probe
%{_libdir}/mibuds-controller
%{_datadir}/applications/mibuds-controller.desktop
%{_datadir}/icons/hicolor/scalable/apps/mibuds-controller.svg

%changelog
* Wed Dec 23 2026 MiBudsController Linux Contributors - 0.3.4-1
- Add touch gesture customization for left/right earbuds (single, double,
  triple, long press and swipe) with long-press noise cycle selection
- Add find-earbuds ringing for left, right or both earbuds with a
  hearing-safety confirmation and 30-second auto-stop
- Detect disconnects within about 10 seconds via a BlueZ watchdog instead
  of showing stale battery readings
- Fix auto-reconnect discarding a successful retry and leaking the RFCOMM
  session, which caused Errno 16 (EBUSY) with greyed-out controls

* Tue Dec 22 2026 MiBudsController Linux Contributors - 0.3.3-1
- Add a 20-step manual noise cancelling level slider for Redmi Buds 8 Pro
- Improve Bluetooth audio probing with pactl fallback and diagnostics
- Draw the lower earbud battery level into the tray icon via IconPixmap
  so KDE Plasma can display it
- Refresh only changed state after writes and keep last readings on
  partial refreshes
- Only mark the session lost after three consecutive unanswered polls
- Restore control sensitivity after any background worker finishes
- Open the Flathub page for EasyEffects instead of installing in-process

* Mon Dec 21 2026 MiBudsController Linux Contributors - 0.3.2-1
- Fix KDE Plasma tray icon refresh: use standard SNI property types, emit
  NewIcon/NewTitle/NewToolTip signals and ship theme-aware symbolic icons
- Close the mini panel automatically when opening the main window

* Mon Dec 21 2026 MiBudsController Linux Contributors - 0.3.1-1
- Fix Adaptive ANC config readback and remove duplicate Smart noise control
- Fix Spatial audio write/read channels (write 0x1D, read back 0x1E)
- Add a Spatial audio sub-menu with immersive sound, Xiaomi/Dolby audio mode,
  head tracking, virtual surround and scene rendering
- Add protocol test coverage for Adaptive ANC configuration

* Mon Dec 21 2026 MiBudsController Linux Contributors - 0.3.0-1
- Localize the interface: English by default, Simplified Chinese selectable
- Add dynamic tray icon per ANC mode, battery label, low latency menu item
- Add background polling, low battery notifications and extra device controls
- Add local HTTP JSON API for scripting and remote control
- Add KDE-friendly desktop entry and hicolor tray icon theme

* Tue Dec 08 2026 MiBudsController Linux Contributors - 0.2.6-1
- Add a close button to the mini panel header

* Tue Dec 08 2026 MiBudsController Linux Contributors - 0.2.5-1
- Return the canonical com.canonical.dbusmenu GetLayout layout (ia{sv}av)
  so the AppIndicator extension can parse it and open the tray menu

* Tue Dec 08 2026 MiBudsController Linux Contributors - 0.2.4-1
- Emit standard org.freedesktop.DBus.Properties.PropertiesChanged so tray icons refresh
- Add battery readouts and noise-control quick actions to the tray menu

* Tue Dec 08 2026 MiBudsController Linux Contributors - 0.2.3-1
- Register the StatusNotifierItem with org.kde.StatusNotifierWatcher
- Expose the SNI Menu property and keep Status active so the icon stays visible

* Tue Dec 08 2026 MiBudsController Linux Contributors - 0.2.2-1
- Add custom title bar minimize button that always hides to tray
- Restore the main window from the tray reliably on Wayland

* Wed Nov 25 2026 MiBudsController Linux Contributors - 0.2.0-1
- Add automatic reconnect, system tray, mini panel and autostart
- Add PipeWire codec status and EasyEffects integration

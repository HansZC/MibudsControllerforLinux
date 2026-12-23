from __future__ import annotations

import copy
import shutil
import sys
import threading
import time
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .bluez import BlueZ, Device, RfcommTransport, find_rfcomm_channel
from .audio import (
    EASYEFFECTS_FLATHUB_URL,
    AudioInfo,
    AudioProbe,
    easyeffects_installed,
    launch_easyeffects,
    open_audio_settings,
    open_easyeffects_flathub_page,
    probe_audio_info,
)
from .client import ProtocolError, RcspClient
from .http_api import ControlApiServer
from .i18n import set_language, t
from .protocol import (
    ANC_LEVEL_COUNT,
    ANC_LEVEL_MAX,
    ConfigId,
    FindDeviceSide,
    RcspAncModes,
    encode_anc_level,
    encode_find_device,
    encode_gesture_assignment,
    encode_noise_cycle,
    parse_anc_level,
    parse_gesture_assignments,
    parse_noise_cycle,
)
from .settings import Settings

CONFIG_CONTROLS = (
    ("0x25", "Adaptive ANC", "Let the earbuds adjust noise cancelling to your surroundings.", int(ConfigId.ADAPTIVE_ANC)),
)
BATTERY_NAMES = {"left": "Left earbud", "right": "Right earbud", "case": "Charging case"}
ANC_LEVEL_MODELS = {("0x2717", "0x50e3"): ANC_LEVEL_COUNT}
ANC_LEVEL_DEBOUNCE_MS = 300
SPATIAL_AUDIO_MODES = (("Xiaomi spatial audio", 0), ("Dolby spatial audio", 1))
SPATIAL_SCENES = (
    ("Off", None),
    ("Standard", 1),
    ("Music", 2),
    ("Video", 3),
    ("Game", 4),
    ("Audiobook", 5),
)
GESTURE_TYPES = (
    ("Single tap", 4),
    ("Double tap", 1),
    ("Triple tap", 2),
    ("Long press", 3),
    ("Swipe", 5),
)
GESTURE_ACTIONS = (
    ("No action", 8),
    ("Play / pause", 1),
    ("Previous track", 2),
    ("Next track", 3),
    ("Volume up", 4),
    ("Volume down", 5),
    ("Noise control cycle", 6),
)
SWIPE_ACTIONS = (
    ("Volume control", 11),
    ("No action", 8),
)
NOISE_CYCLE_MODES = (
    ("Off", 0),
    ("Noise cancelling", 1),
    ("Transparency", 2),
)
GESTURE_CONFIG_ORDER = (4, 1, 2, 3, 5)


def _gesture_actions_for(gesture_type: int) -> tuple[tuple[str, int], ...]:
    return SWIPE_ACTIONS if gesture_type == 5 else GESTURE_ACTIONS


def _gesture_config_value(assignments: dict[int, tuple[int, int]]) -> bytes:
    order = [gesture_type for gesture_type in GESTURE_CONFIG_ORDER if gesture_type in assignments]
    order.extend(sorted(t for t in assignments if t not in GESTURE_CONFIG_ORDER))
    return b"".join(
        bytes((gesture_type, assignments[gesture_type][0] & 0xFF, assignments[gesture_type][1] & 0xFF))
        for gesture_type in order
    )
POLL_TIMEOUT_SECONDS = 2.5
BLUEZ_WATCHDOG_INTERVAL_SECONDS = 5
BLUEZ_WATCHDOG_FAILURE_THRESHOLD = 2
FIND_AUTO_STOP_SECONDS = 30
FIND_AUTO_STOP_RETRY_SECONDS = 1


def _config_hex(configs: object, key: str) -> str:
    if not isinstance(configs, dict):
        return ""
    entry = configs.get(key)
    if not isinstance(entry, dict):
        return ""
    return str(entry.get("value", ""))


def _first_hex_byte(value: str) -> int | None:
    if not value:
        return None
    try:
        return int(value[:2], 16)
    except ValueError:
        return None


class DemoSession:
    is_connected = True

    def __init__(self) -> None:
        self._anc_strength = 0
        self.find_ringing_side: int | None = None
        self._gesture_assignments: dict[int, tuple[int, int]] = {
            4: (8, 8),
            1: (1, 1),
            2: (3, 3),
            3: (6, 6),
            5: (11, 11),
        }
        self._noise_cycle_masks = {"left": 0b110, "right": 0b110}
        self.state = {
            "errors": [],
            "device_info": {
                "firmware_1": "1.3.8.3",
                "firmware_2": "1.3.8.3",
                "vid": "0x2717",
                "pid": "0x50E3",
                "battery": {
                    "left": [86, True],
                    "right": [84, True],
                    "case": [65, False],
                },
            },
            "run_info": {"anc_mode": int(RcspAncModes.OFF)},
            "configs": {
                "0x02": {
                    "reported_id": int(ConfigId.GESTURES),
                    "value": _gesture_config_value(self._gesture_assignments).hex(),
                },
                "0x0A": {
                    "reported_id": int(ConfigId.NOISE_CYCLE),
                    "value": bytes((self._noise_cycle_masks["left"], self._noise_cycle_masks["right"])).hex(),
                },
                "0x0B": {"reported_id": 0x0B, "value": "0000"},
                "0x1D": {"reported_id": 0x1D, "value": "00"},
                "0x1E": {"reported_id": 0x1E, "value": "00"},
                "0x25": {"reported_id": 0x25, "value": "00"},
                "0x2F": {"reported_id": 0x2F, "value": "00"},
                "0x36": {"reported_id": 0x36, "value": "00"},
                "0x68": {"reported_id": 0x68, "value": "00"},
            },
        }

    def authenticate(self) -> str:
        return "demo"

    def read_state(self, timeout: float | None = None) -> dict[str, object]:
        return copy.deepcopy(self.state)

    def read_run_info(self, timeout: float | None = None) -> dict[str, object]:
        return copy.deepcopy(self.state["run_info"])

    def read_config(self, config_id: int, timeout: float | None = None) -> dict[str, object]:
        return copy.deepcopy(self.state["configs"][f"0x{config_id:02X}"])

    def set_anc_mode(self, mode: int) -> int:
        self.state["run_info"]["anc_mode"] = mode
        if mode == int(RcspAncModes.OFF):
            value = encode_anc_level(0, 0)
        elif mode == int(RcspAncModes.TRANSPARENCY):
            value = encode_anc_level(2, 0)
        else:
            value = encode_anc_level(1, self._anc_strength)
        self.state["configs"][f"0x{int(ConfigId.ANC_LEVEL):02X}"] = {
            "reported_id": int(ConfigId.ANC_LEVEL),
            "value": value.hex(),
        }
        return 0

    def set_anc_level(self, mode: int, strength: int) -> int:
        return self.set_config(int(ConfigId.ANC_LEVEL), encode_anc_level(mode, strength))

    def set_config(self, config_id: int, value: bytes) -> int:
        self.state["configs"][f"0x{config_id:02X}"] = {
            "reported_id": config_id,
            "value": value.hex(),
        }
        if config_id == int(ConfigId.ANC_LEVEL):
            parsed = parse_anc_level(value)
            if parsed is not None:
                mode, strength = parsed
                self.state["run_info"]["anc_mode"] = mode
                if mode == 1:
                    self._anc_strength = strength
        elif config_id == int(ConfigId.ADAPTIVE_ANC) and value == b"\x01":
            self.state["run_info"]["anc_mode"] = int(RcspAncModes.NOISE_CANCELLING)
            self.state["configs"][f"0x{int(ConfigId.ANC_LEVEL):02X}"] = {
                "reported_id": int(ConfigId.ANC_LEVEL),
                "value": encode_anc_level(1, self._anc_strength).hex(),
            }
        if config_id == int(ConfigId.SPATIAL_AUDIO_SWITCH):
            self.state["configs"]["0x1E"] = {
                "reported_id": int(ConfigId.SPATIAL_AUDIO_BITMAP),
                "value": value.hex(),
            }
        return 0

    def set_low_latency(self, enabled: bool) -> int:
        return self.set_config(0x2F, bytes((1 if enabled else 0,)))

    def set_find_device(self, ringing: bool, side: int) -> int:
        encoded = encode_find_device(ringing, side)
        self.find_ringing_side = side if ringing else None
        return self.set_config(int(ConfigId.FIND_DEVICE), encoded)

    def set_gesture(self, gesture_type: int, side: str, action: int) -> int:
        encode_gesture_assignment(gesture_type, side, action)
        left, right = self._gesture_assignments.get(gesture_type, (8, 8))
        if side == "left":
            left = action
        else:
            right = action
        self._gesture_assignments[gesture_type] = (left, right)
        self.state["configs"][f"0x{int(ConfigId.GESTURES):02X}"] = {
            "reported_id": int(ConfigId.GESTURES),
            "value": _gesture_config_value(self._gesture_assignments).hex(),
        }
        return 0

    def set_noise_cycle(self, side: str, mask: int) -> int:
        encode_noise_cycle(side, mask)
        self._noise_cycle_masks[side] = mask
        self.state["configs"][f"0x{int(ConfigId.NOISE_CYCLE):02X}"] = {
            "reported_id": int(ConfigId.NOISE_CYCLE),
            "value": bytes((
                self._noise_cycle_masks["left"],
                self._noise_cycle_masks["right"],
            )).hex(),
        }
        return 0

    def close(self) -> None:
        return None


class ControllerWindow(Adw.ApplicationWindow):
    def __init__(self, demo: bool = False, start_minimized: bool = False, settings_store: Settings | None = None) -> None:
        super().__init__()
        self.settings = settings_store or Settings()
        set_language(self.settings.language)
        self.demo = demo
        self.start_minimized = start_minimized
        self.tray = None
        self.http_server: ControlApiServer | None = None
        self.retry_timeout_id = 0
        self.retry_attempt = 0
        self.retry_pending = False
        self.closing = False
        self.client: RcspClient | DemoSession | None = None
        self.device: Device | None = None
        self.channel: int | None = None
        self.devices: list[Device] = []
        self.last_state: dict[str, object] = {}
        self.busy = False
        self._session_lost = False
        self._empty_poll_count = 0
        self._bluez_disconnect_count = 0
        self._bluez_watchdog_timer_id = 0
        self._bluez_watchdog_checking = False
        self.syncing = False
        self.low_latency = False
        self._log_lines = 0
        self._poll_timer_id = 0
        self._polling = False
        self._audio_refreshing = False
        self._io_lock = threading.Lock()
        self._low_notified: set[str] = set()
        self.config_switches: dict[str, tuple[Adw.SwitchRow, int]] = {}
        self._config_supported: dict[str, bool] = {}
        self.anc_level_row: Adw.ActionRow | None = None
        self.anc_level_scale: Gtk.Scale | None = None
        self._anc_level_supported = False
        self._anc_level_remembered = 0
        self._anc_level_timer_id = 0
        self._pending_anc_level: int | None = None
        self._find_ringing_side: int | None = None
        self._find_timer_id = 0
        self._find_dialog: Adw.AlertDialog | None = None
        self.find_buttons: dict[int, Gtk.Button] = {}
        self.find_stop_button: Gtk.Button | None = None
        self._language_choices: list[tuple[str, str]] = []
        self.spatial_row: Adw.ActionRow | None = None
        self.spatial_dialog: Adw.Dialog | None = None
        self.spatial_switch: Adw.SwitchRow | None = None
        self.spatial_audio_mode_row: Adw.ComboRow | None = None
        self.spatial_head_row: Adw.SwitchRow | None = None
        self.spatial_surround_row: Adw.SwitchRow | None = None
        self.spatial_scene_row: Adw.ComboRow | None = None
        self._spatial_supported = False
        self._spatial_mode_supported = False
        self._spatial_scene_supported = False
        self._spatial_state = False
        self._spatial_audio_mode = 0
        self.gesture_row: Adw.ActionRow | None = None
        self.gesture_group: Adw.PreferencesGroup | None = None
        self.gesture_dialog: Adw.Dialog | None = None
        self._gesture_rows: dict[tuple[str, int], Adw.ComboRow] = {}
        self._noise_cycle_checks: dict[tuple[str, int], Gtk.CheckButton] = {}
        self._gestures_supported = False
        self._noise_cycle_supported = False
        self._gesture_assignments: dict[int, tuple[int, int]] = {}
        self._noise_cycle_masks: tuple[int, int] | None = None

        self.set_title(t("MiBuds Controller"))
        self.set_default_size(980, 720)
        self.set_size_request(820, 600)
        self.set_icon_name("audio-headphones-symbolic")
        self.connect("realize", self._on_realize)
        self._install_css()

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_content(root)
        header = Adw.HeaderBar()
        header.set_title_widget(self._build_header_title())
        header.set_show_end_title_buttons(False)
        header.pack_end(self._build_header_controls())
        root.append(header)

        self.banner = Adw.Banner()
        self.banner.set_revealed(False)
        root.append(self.banner)

        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, hexpand=True, vexpand=True)
        root.append(content)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.stack.set_transition_duration(180)
        sidebar = Gtk.StackSidebar()
        sidebar.set_stack(self.stack)
        sidebar.set_size_request(176, -1)
        content.append(sidebar)
        content.append(self.stack)

        self._build_device_page()
        self._build_sound_page()
        self._build_audio_page()
        self._build_settings_page()
        self._build_log_page()
        self._build_mini_panel()
        self._setup_tray()
        self._set_connected(False)
        self._append_log("MiBuds Controller for Linux")
        if demo:
            self._start_demo()
        else:
            self.refresh_devices()
        self._schedule_polling()
        self._start_bluez_watchdog()
        self._start_http_server()

    def _install_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_string("""
            .battery-level { font-size: 28px; font-weight: 700; }
            .device-title { font-size: 18px; font-weight: 700; }
            .status-connected { color: @success_color; }
            .status-disconnected { color: @error_color; }
            .log-view { font-family: monospace; font-size: 12px; }
        """)
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _build_header_title(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = Gtk.Label(label=t("MiBuds Controller"), xalign=0.0)
        title.add_css_class("device-title")
        self.header_status = Gtk.Label(label=t("Disconnected"), xalign=0.0)
        self.header_status.add_css_class("caption")
        box.append(title)
        box.append(self.header_status)
        return box

    def _build_header_controls(self) -> Gtk.Widget:
        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        controls.add_css_class("linked")
        self.minimize_button = Gtk.Button(icon_name="window-minimize-symbolic")
        self.minimize_button.add_css_class("flat")
        self.minimize_button.add_css_class("circular")
        self.minimize_button.set_tooltip_text(t("Hide to tray"))
        self.minimize_button.connect("clicked", self._on_minimize_clicked)
        self.maximize_button = Gtk.Button(icon_name="window-maximize-symbolic")
        self.maximize_button.add_css_class("flat")
        self.maximize_button.add_css_class("circular")
        self.maximize_button.set_tooltip_text(t("Maximize / Restore"))
        self.maximize_button.connect("clicked", self._on_maximize_clicked)
        close = Gtk.Button(icon_name="window-close-symbolic")
        close.add_css_class("flat")
        close.add_css_class("circular")
        close.set_tooltip_text(t("Close"))
        close.connect("clicked", lambda _button: self.close())
        controls.append(self.minimize_button)
        controls.append(self.maximize_button)
        controls.append(close)
        return controls

    def _on_minimize_clicked(self, _button) -> None:
        if not self._hide_to_tray():
            self.minimize()

    def _on_maximize_clicked(self, _button) -> None:
        if self.is_maximized():
            self.unmaximize()
        else:
            self.maximize()

    @staticmethod
    def _page(title: str, name: str, icon: str) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage()
        page.set_title(title)
        page.set_icon_name(icon)
        return page

    def _build_device_page(self) -> None:
        page = self._page(t("Devices"), "device", "audio-headphones-symbolic")
        connection = Adw.PreferencesGroup(
            title=t("Device connection"),
            description=t("Discover paired Xiaomi / Redmi earbuds through BlueZ. Connecting does not change system Bluetooth pairing."),
        )
        device_row = Adw.ActionRow(title=t("Earbuds"))
        self.device_model = Gtk.StringList()
        self.device_dropdown = Gtk.DropDown(model=self.device_model)
        self.device_dropdown.set_size_request(250, -1)
        self.device_dropdown.connect("notify::selected", self._on_device_selected)
        device_row.add_suffix(self.device_dropdown)
        connection.add(device_row)

        action_row = Adw.ActionRow(title=t("Session state"), subtitle=t("Select an earbud and connect."))
        self.connection_status_row = action_row
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.refresh_button = Gtk.Button(label=t("Rescan"))
        self.refresh_button.connect("clicked", lambda _button: self.refresh_devices())
        self.connect_button = Gtk.Button(label=t("Connect"))
        self.connect_button.add_css_class("suggested-action")
        self.connect_button.connect("clicked", self._on_connect_clicked)
        actions.append(self.refresh_button)
        actions.append(self.connect_button)
        action_row.add_suffix(actions)
        connection.add(action_row)
        page.add(connection)

        battery_group = Adw.PreferencesGroup(title=t("Battery"), description=t("Live battery levels for both earbuds and the charging case."))
        self.battery_widgets: dict[str, tuple[Gtk.Label, Gtk.Label, Gtk.LevelBar]] = {}
        for key, title, icon in (
            ("left", t("Left earbud"), "headphones-symbolic"),
            ("right", t("Right earbud"), "headphones-symbolic"),
            ("case", t("Charging case"), "battery-symbolic"),
        ):
            row = Adw.ActionRow(title=title, subtitle=t("Live reading"))
            row.add_prefix(Gtk.Image.new_from_icon_name(icon))
            suffix = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            level = Gtk.Label(label="--")
            level.add_css_class("battery-level")
            state = Gtk.Label(label="")
            state.add_css_class("caption")
            bar = Gtk.LevelBar()
            bar.set_min_value(0)
            bar.set_max_value(100)
            bar.set_value(0)
            bar.set_size_request(92, 8)
            bar.set_mode(Gtk.LevelBarMode.CONTINUOUS)
            values = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            values.append(level)
            values.append(bar)
            suffix.append(values)
            suffix.append(state)
            row.add_suffix(suffix)
            battery_group.add(row)
            self.battery_widgets[key] = (level, state, bar)
        page.add(battery_group)

        noise_group = Adw.PreferencesGroup(
            title=t("Noise control"),
            description=t("Off, Noise cancelling and Transparency are mutually exclusive. The earbuds state is read back after each change."),
        )
        mode_row = Adw.ActionRow(title=t("Mode"))
        modes = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        modes.add_css_class("linked")
        self.anc_buttons: dict[int, Gtk.ToggleButton] = {}
        first_button = None
        for mode, label in (
            (int(RcspAncModes.OFF), t("Off")),
            (int(RcspAncModes.NOISE_CANCELLING), t("Noise cancelling")),
            (int(RcspAncModes.TRANSPARENCY), t("Transparency")),
        ):
            button = Gtk.ToggleButton(label=label)
            if first_button is not None:
                button.set_group(first_button)
            else:
                first_button = button
            button.connect("clicked", lambda _widget, value=mode: self._on_anc_clicked(value))
            modes.append(button)
            self.anc_buttons[mode] = button
        self.anc_buttons[int(RcspAncModes.OFF)].set_active(True)
        mode_row.add_suffix(modes)
        noise_group.add(mode_row)
        self.noise_summary = Adw.ActionRow(title=t("Current state"), subtitle=t("Ambient sound off"))
        noise_group.add(self.noise_summary)
        self.anc_level_row = Adw.ActionRow(title=t("Noise cancelling level"), subtitle=t("Light to deep"))
        self.anc_level_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL,
            1,
            ANC_LEVEL_COUNT,
            1,
        )
        self.anc_level_scale.set_digits(0)
        self.anc_level_scale.set_draw_value(True)
        self.anc_level_scale.set_value_pos(Gtk.PositionType.RIGHT)
        self.anc_level_scale.set_size_request(220, -1)
        self.anc_level_scale.set_sensitive(False)
        self.anc_level_scale.connect("value-changed", self._on_anc_level_changed)
        self.anc_level_row.add_suffix(self.anc_level_scale)
        noise_group.add(self.anc_level_row)
        page.add(noise_group)

        gestures_group = Adw.PreferencesGroup(title=t("Touch gestures"))
        self.gesture_row = Adw.ActionRow(
            title=t("Touch gestures"),
            subtitle=t("Customize left and right earbud gestures."),
        )
        self.gesture_row.set_activatable(True)
        self.gesture_row.set_sensitive(False)
        self.gesture_row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        self.gesture_row.connect("activated", self._open_gesture_dialog)
        gestures_group.add(self.gesture_row)
        self.gesture_group = gestures_group
        page.add(gestures_group)

        find_group = Adw.PreferencesGroup(
            title=t("Find earbuds"),
            description=t("Ring one or both earbuds with their built-in locator tone. The tone is very loud, so remove the earbuds from your ears first."),
        )
        find_row = Adw.ActionRow(
            title=t("Ring earbuds"),
            subtitle=t("Choose which side to ring. Press Stop ringing to silence them."),
        )
        find_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        find_linked = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        find_linked.add_css_class("linked")
        for side, label in (
            (int(FindDeviceSide.LEFT), t("Find left")),
            (int(FindDeviceSide.RIGHT), t("Find right")),
            (int(FindDeviceSide.BOTH), t("Find both")),
        ):
            button = Gtk.Button(label=label)
            button.set_sensitive(False)
            button.connect("clicked", lambda _widget, value=side: self._on_find_clicked(value))
            find_linked.append(button)
            self.find_buttons[side] = button
        self.find_stop_button = Gtk.Button(label=t("Stop ringing"))
        self.find_stop_button.set_sensitive(False)
        self.find_stop_button.connect("clicked", self._on_find_stop_clicked)
        find_actions.append(find_linked)
        find_actions.append(self.find_stop_button)
        find_row.add_suffix(find_actions)
        find_group.add(find_row)
        page.add(find_group)

        info_group = Adw.PreferencesGroup(title=t("Device information"))
        self.firmware_row = Adw.ActionRow(title=t("Firmware version"), subtitle="--")
        self.vidpid_row = Adw.ActionRow(title="VID / PID", subtitle="--")
        self.channel_row = Adw.ActionRow(title=t("RFCOMM channel"), subtitle="--")
        info_group.add(self.firmware_row)
        info_group.add(self.vidpid_row)
        info_group.add(self.channel_row)
        page.add(info_group)
        self.stack.add_named(page, "device")
        stack_page = self.stack.get_page(page)
        stack_page.set_title(t("Devices"))
        stack_page.set_icon_name("audio-headphones-symbolic")

    def _build_sound_page(self) -> None:
        page = self._page(t("Sound"), "sound", "multimedia-volume-control-symbolic")
        group = Adw.PreferencesGroup(title=t("Sound experience"))
        self.low_latency_row = Adw.SwitchRow(
            title=t("Low latency"),
            subtitle=t("Reduces audio latency for gaming and video."),
        )
        self.low_latency_row.set_sensitive(False)
        self.low_latency_row.connect("notify::active", self._on_low_latency_changed)
        group.add(self.low_latency_row)
        page.add(group)

        controls = Adw.PreferencesGroup(
            title=t("Device controls"),
            description=t("Extra device settings read from and written to the earbuds over RCSP."),
        )
        for key, title_key, subtitle_key, config_id in CONFIG_CONTROLS:
            row = Adw.SwitchRow(title=t(title_key), subtitle=t(subtitle_key))
            row.set_sensitive(False)
            row.connect("notify::active", self._on_config_switch_changed, key, config_id)
            controls.add(row)
            self.config_switches[key] = (row, config_id)
            self._config_supported[key] = False
        self.spatial_row = Adw.ActionRow(
            title=t("Spatial audio"),
            subtitle=t("Enable spatial audio rendering."),
        )
        self.spatial_row.set_activatable(True)
        self.spatial_row.set_sensitive(False)
        self.spatial_row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        self.spatial_row.connect("activated", self._open_spatial_dialog)
        controls.add(self.spatial_row)
        page.add(controls)
        self.stack.add_named(page, "sound")
        stack_page = self.stack.get_page(page)
        stack_page.set_title(t("Sound"))
        stack_page.set_icon_name("multimedia-volume-control-symbolic")

    def _build_audio_page(self) -> None:
        page = self._page(t("Audio"), "audio", "multimedia-volume-control-symbolic")
        group = Adw.PreferencesGroup(
            title=t("Bluetooth audio"),
            description=t("The codec is negotiated by BlueZ / PipeWire; the current RCSP protocol does not provide a codec write interface."),
        )
        self.codec_row = Adw.ActionRow(title=t("Current codec"), subtitle="--")
        self.profile_row = Adw.ActionRow(title=t("Audio profile"), subtitle="--")
        self.sample_rate_row = Adw.ActionRow(title=t("Sample rate / channels"), subtitle="--")
        self.audio_format_row = Adw.ActionRow(title=t("PCM format"), subtitle="--")
        for row in (self.codec_row, self.profile_row, self.sample_rate_row, self.audio_format_row):
            group.add(row)
        self.audio_diag_row = Adw.ActionRow(title=t("Audio diagnostics"), subtitle="")
        self.audio_diag_row.set_visible(False)
        group.add(self.audio_diag_row)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        refresh = Gtk.Button(label=t("Refresh"))
        refresh.connect("clicked", lambda _button: self.refresh_audio_info())
        system = Gtk.Button(label=t("System sound settings"))
        system.connect("clicked", lambda _button: self._open_audio_settings())
        actions.append(refresh)
        actions.append(system)
        self.codec_row.add_suffix(actions)
        page.add(group)

        eq_group = Adw.PreferencesGroup(
            title=t("Equalizer"),
            description=t("EQ is handled by EasyEffects for Linux system audio and is not written to the earbuds."),
        )
        self.easy_status_row = Adw.ActionRow(title="EasyEffects", subtitle=t("Detecting"))
        self.easy_button = Gtk.Button(label=t("Launch EasyEffects"))
        self.easy_button.connect("clicked", self._on_easyeffects_clicked)
        self.easy_status_row.add_suffix(self.easy_button)
        eq_group.add(self.easy_status_row)
        page.add(eq_group)
        self.stack.add_named(page, "audio")
        stack_page = self.stack.get_page(page)
        stack_page.set_title(t("Audio"))
        stack_page.set_icon_name("multimedia-volume-control-symbolic")

    def _build_settings_page(self) -> None:
        page = self._page(t("Settings"), "settings", "preferences-system-symbolic")
        group = Adw.PreferencesGroup(title=t("Connection and window"))
        self.auto_reconnect_row = Adw.SwitchRow(
            title=t("Auto reconnect"),
            subtitle=t("Retry with exponential backoff after a dropped session until it succeeds or is stopped manually."),
        )
        self.auto_connect_row = Adw.SwitchRow(
            title=t("Connect to last device on startup"),
            subtitle=t("Automatically connect to the last successfully used earbuds when the app starts."),
        )
        self.minimize_row = Adw.SwitchRow(
            title=t("Minimize to tray on close"),
            subtitle=t("The minimize button always hides to the tray; when enabled, closing the main window also keeps the background session alive. Quit from the tray to exit."),
        )
        self.autostart_row = Adw.SwitchRow(
            title=t("Start at login"),
            subtitle=t("Start automatically in the current user's desktop session without sudo."),
        )
        for row, key in (
            (self.auto_reconnect_row, "auto_reconnect"),
            (self.auto_connect_row, "auto_connect"),
            (self.minimize_row, "minimize_to_tray"),
        ):
            row.set_active(bool(self.settings.data[key]))
            row.connect("notify::active", self._on_setting_changed, key)
            group.add(row)
        self.autostart_row.set_active(self.settings.autostart_enabled)
        self.autostart_row.connect("notify::active", self._on_autostart_changed)
        group.add(self.autostart_row)
        page.add(group)

        interface = Adw.PreferencesGroup(title=t("Interface and notifications"))
        self.language_row = Adw.ComboRow(
            title=t("Language"),
            subtitle=t("Changes take effect after restarting the application."),
        )
        self._language_choices = [("en", "English"), ("zh_CN", "简体中文"), ("system", t("System language"))]
        language_model = Gtk.StringList()
        for _preference, label in self._language_choices:
            language_model.append(label)
        self.language_row.set_model(language_model)
        selected = 0
        for index, (preference, _label) in enumerate(self._language_choices):
            if preference == self.settings.language:
                selected = index
                break
        self.syncing = True
        self.language_row.set_selected(selected)
        self.syncing = False
        self.language_row.connect("notify::selected", self._on_language_changed)
        interface.add(self.language_row)

        self.refresh_spin = Adw.SpinRow.new_with_range(0, 300, 5)
        self.refresh_spin.set_title(t("Status refresh interval (seconds)"))
        self.refresh_spin.set_subtitle(t("Poll the earbuds periodically so the tray and window stay up to date. 0 disables background refresh."))
        self.refresh_spin.set_value(int(self.settings.refresh_interval))
        self.refresh_spin.connect("notify::value", self._on_refresh_interval_changed)
        interface.add(self.refresh_spin)

        self.tray_battery_row = Adw.SwitchRow(
            title=t("Show battery in tray"),
            subtitle=t("Draw the lowest earbud battery level into the tray icon; panels with label support also show left/right/case next to it."),
        )
        self.tray_battery_row.set_active(self.settings.show_battery_in_tray)
        self.tray_battery_row.connect("notify::active", self._on_tray_battery_changed)
        interface.add(self.tray_battery_row)

        self.low_battery_row = Adw.SwitchRow(
            title=t("Low battery notification"),
            subtitle=t("Notify when an earbud or the charging case drops below the threshold."),
        )
        self.low_battery_row.set_active(self.settings.low_battery_notify)
        self.low_battery_row.connect("notify::active", self._on_low_battery_notify_changed)
        interface.add(self.low_battery_row)

        self.low_battery_threshold_spin = Adw.SpinRow.new_with_range(5, 50, 5)
        self.low_battery_threshold_spin.set_title(t("Low battery threshold (%)"))
        self.low_battery_threshold_spin.set_value(int(self.settings.low_battery_threshold))
        self.low_battery_threshold_spin.connect("notify::value", self._on_low_battery_threshold_changed)
        interface.add(self.low_battery_threshold_spin)
        page.add(interface)

        automation = Adw.PreferencesGroup(title=t("Automation"))
        self.http_row = Adw.SwitchRow(
            title=t("Local HTTP API"),
            subtitle=t("Expose a JSON API on 127.0.0.1 for scripting and remote control."),
        )
        self.http_row.set_active(self.settings.http_enabled)
        self.http_row.connect("notify::active", self._on_http_enabled_changed)
        automation.add(self.http_row)
        self.http_port_spin = Adw.SpinRow.new_with_range(1024, 65535, 1)
        self.http_port_spin.set_title(t("HTTP port"))
        self.http_port_spin.set_value(int(self.settings.http_port))
        self.http_port_spin.connect("notify::value", self._on_http_port_changed)
        automation.add(self.http_port_spin)
        page.add(automation)

        self.stack.add_named(page, "settings")
        stack_page = self.stack.get_page(page)
        stack_page.set_title(t("Settings"))
        stack_page.set_icon_name("preferences-system-symbolic")

    def _build_mini_panel(self) -> None:
        self.mini_window = Adw.Window(transient_for=self)
        self.mini_window.set_title(t("Earbuds mini panel"))
        self.mini_window.set_default_size(380, 430)
        self.mini_window.set_size_request(340, 380)
        self.mini_window.connect("close-request", self._on_mini_close)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=16, margin_bottom=16, margin_start=16, margin_end=16)
        self.mini_window.set_content(root)
        self.mini_title = Gtk.Label(label=t("Xiaomi earbuds"), xalign=0.0)
        self.mini_title.add_css_class("title-2")
        self.mini_status = Gtk.Label(label=t("Disconnected"), xalign=0.0)
        self.mini_status.add_css_class("caption")
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        titles.append(self.mini_title)
        titles.append(self.mini_status)
        self.mini_close = Gtk.Button(icon_name="window-close-symbolic")
        self.mini_close.add_css_class("flat")
        self.mini_close.add_css_class("circular")
        self.mini_close.set_valign(Gtk.Align.START)
        self.mini_close.set_tooltip_text(t("Close mini panel"))
        self.mini_close.connect("clicked", lambda _button: self.mini_window.set_visible(False))
        header.append(titles)
        header.append(self.mini_close)
        root.append(header)

        batteries = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.mini_battery_labels: dict[str, Gtk.Label] = {}
        for key, title in (("left", t("Left")), ("right", t("Right")), ("case", t("Case"))):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            caption = Gtk.Label(label=title)
            caption.add_css_class("caption")
            value = Gtk.Label(label="--")
            value.add_css_class("title-3")
            box.append(caption)
            box.append(value)
            batteries.append(box)
            self.mini_battery_labels[key] = value
        root.append(batteries)

        noise = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        noise.append(Gtk.Label(label=t("Noise cancelling"), xalign=0.0))
        modes = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        modes.add_css_class("linked")
        self.mini_anc_buttons: dict[int, Gtk.ToggleButton] = {}
        first = None
        for mode, label in (
            (int(RcspAncModes.OFF), t("Off")),
            (int(RcspAncModes.NOISE_CANCELLING), t("Noise cancelling")),
            (int(RcspAncModes.TRANSPARENCY), t("Transparency")),
        ):
            button = Gtk.ToggleButton(label=label)
            if first is not None:
                button.set_group(first)
            else:
                first = button
            button.connect("clicked", lambda _widget, value=mode: self._on_anc_clicked(value))
            modes.append(button)
            self.mini_anc_buttons[mode] = button
        self.mini_anc_buttons[int(RcspAncModes.OFF)].set_active(True)
        noise.append(modes)
        root.append(noise)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.mini_main = Gtk.Button(label=t("Main window"), hexpand=True)
        self.mini_main.connect("clicked", lambda _button: self.show_main())
        self.mini_disconnect = Gtk.Button(label=t("Disconnect"))
        self.mini_disconnect.connect("clicked", self._on_connect_clicked)
        actions.append(self.mini_main)
        actions.append(self.mini_disconnect)
        root.append(actions)

    def _setup_tray(self) -> None:
        try:
            from .tray import TrayService
            self.tray = TrayService(self._on_tray_action, show_battery=self.settings.show_battery_in_tray)
            self._append_log("SYSTEM tray available")
        except Exception as exc:
            self.tray = None
            self._append_log(f"SYSTEM tray unavailable: {exc}")

    def _on_tray_action(self, action: str) -> None:
        GLib.idle_add(self._handle_tray_action, action)

    def _handle_tray_action(self, action: str) -> bool:
        if action == "show":
            self.show_main()
        elif action == "mini":
            self.toggle_mini()
        elif action == "reconnect":
            self.reconnect()
        elif action.startswith("anc:"):
            if self.client is not None and not self.busy:
                self._on_anc_clicked(int(action[4:]))
        elif action == "low_latency:toggle":
            if self.client is not None and not self.busy:
                desired = not self.low_latency
                if self.low_latency_row.get_active() == desired:
                    self._on_low_latency_changed(self.low_latency_row, None)
                else:
                    self.low_latency_row.set_active(desired)
        elif action == "disconnect":
            if self.client is not None and not self.busy:
                self._on_connect_clicked(None)
        elif action == "quit":
            self.quit_application()
        return False

    def _start_http_server(self) -> None:
        if self.http_server is not None or not self.settings.http_enabled:
            return
        server = ControlApiServer(self, port=self.settings.http_port)
        try:
            server.start()
        except OSError as exc:
            message = t("HTTP API failed to start: {message}", message=exc)
            self._append_log(f"SYSTEM {message}")
            self._show_banner(message)
            return
        self.http_server = server
        self._append_log(f"SYSTEM {t('HTTP API listening on 127.0.0.1:{port}', port=server.port)}")

    def _stop_http_server(self) -> None:
        if self.http_server is not None:
            self.http_server.stop()
            self.http_server = None

    def _restart_http_server(self) -> None:
        self._stop_http_server()
        self._start_http_server()

    def _build_log_page(self) -> None:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=18, margin_bottom=18, margin_start=18, margin_end=18)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = Gtk.Label(label=t("Protocol log"), xalign=0.0, hexpand=True)
        title.add_css_class("title-2")
        clear = Gtk.Button(label=t("Clear"))
        clear.connect("clicked", lambda _button: self._clear_log())
        toolbar.append(title)
        toolbar.append(clear)
        page.append(toolbar)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.log_view = Gtk.TextView()
        self.log_view.set_editable(False)
        self.log_view.set_cursor_visible(False)
        self.log_view.set_monospace(True)
        self.log_view.add_css_class("log-view")
        self.log_buffer = self.log_view.get_buffer()
        scroll.set_child(self.log_view)
        page.append(scroll)
        self.stack.add_named(page, "log")
        stack_page = self.stack.get_page(page)
        stack_page.set_title(t("Logs"))
        stack_page.set_icon_name("document-open-symbolic")

    def refresh_audio_info(self) -> None:
        # Audio/EasyEffects probing does not touch the earbuds, so it
        # must not take the busy lock that greys out every earbud
        # control; run it as a background worker instead.
        if self._audio_refreshing:
            return
        if self.demo:
            self._apply_audio_info((AudioProbe(None), True))
            return
        device = self.device or self._selected_device()
        if device is None:
            self._show_banner(t("Please select an earbud first, then read audio information."))
            return
        self._audio_refreshing = True
        self._run_worker(
            t("Reading PipeWire audio information"),
            lambda: (probe_audio_info(device.address), easyeffects_installed()),
            self._apply_audio_info,
            lambda _error: setattr(self, "_audio_refreshing", False),
            lock_controls=False,
        )

    def _apply_audio_info(self, result: tuple[AudioProbe, bool]) -> None:
        self._audio_refreshing = False
        probe, easy_installed = result
        info = probe.info
        if info is None:
            self.codec_row.set_subtitle(t("No Bluetooth audio output detected"))
            self.profile_row.set_subtitle("--")
            self.sample_rate_row.set_subtitle("--")
            self.audio_format_row.set_subtitle("--")
            self.audio_diag_row.set_subtitle(probe.diagnostic)
            self.audio_diag_row.set_visible(bool(probe.diagnostic))
        else:
            self.codec_row.set_subtitle(str(info.codec))
            self.profile_row.set_subtitle(str(info.profile))
            rate = f"{info.sample_rate / 1000:.1f} kHz" if info.sample_rate else "--"
            self.sample_rate_row.set_subtitle(t("{rate} / {channels} channels", rate=rate, channels=info.channels or "--"))
            self.audio_format_row.set_subtitle(str(info.format))
            self.audio_diag_row.set_subtitle("")
            self.audio_diag_row.set_visible(False)
        self.easy_status_row.set_subtitle(
            t("Installed") if easy_installed
            else t("Not installed (get it from Flathub, then refresh)")
        )
        self.easy_button.set_label(
            t("Launch EasyEffects") if easy_installed
            else t("Get EasyEffects on Flathub")
        )

    def _open_audio_settings(self) -> None:
        if not open_audio_settings():
            self._show_banner(t("Could not open system sound settings automatically; open your desktop audio settings manually."))

    def _on_easyeffects_clicked(self, _button) -> None:
        if easyeffects_installed():
            if not launch_easyeffects():
                self._show_banner(t("Failed to launch EasyEffects; check the Flatpak or package installation."))
            return
        # Not installed: hand installation over to the user in their
        # browser instead of running a long Flatpak install in-process.
        if not open_easyeffects_flathub_page():
            self._show_banner(t(
                "Could not open a browser automatically; install EasyEffects from {url}",
                url=EASYEFFECTS_FLATHUB_URL,
            ))

    def _on_setting_changed(self, row: Adw.SwitchRow, _param, key: str) -> None:
        self.settings.data[key] = row.get_active()
        self.settings.save()
        if key == "auto_reconnect" and not row.get_active():
            self._cancel_retry()
            self._show_banner("")

    def _on_autostart_changed(self, row: Adw.SwitchRow, _param) -> None:
        executable = shutil.which("mibuds-gui") or sys.argv[0]
        try:
            self.settings.set_autostart(row.get_active(), executable)
        except OSError as exc:
            self.syncing = True
            row.set_active(False)
            self.syncing = False
            self._show_banner(t("Failed to enable autostart: {exc}", exc=exc))

    def _on_language_changed(self, row: Adw.ComboRow, _param) -> None:
        if self.syncing:
            return
        index = row.get_selected()
        if 0 <= index < len(self._language_choices):
            self.settings.data["language"] = self._language_choices[index][0]
            self.settings.save()
            self._show_banner(t("Changes take effect after restarting the application."))

    def _on_refresh_interval_changed(self, row: Adw.SpinRow, _param) -> None:
        if self.syncing:
            return
        self.settings.data["refresh_interval"] = int(row.get_value())
        self.settings.save()
        self._schedule_polling()

    def _on_tray_battery_changed(self, row: Adw.SwitchRow, _param) -> None:
        if self.syncing:
            return
        self.settings.data["show_battery_in_tray"] = row.get_active()
        self.settings.save()
        if self.tray is not None:
            self.tray.set_show_battery(row.get_active())

    def _on_low_battery_notify_changed(self, row: Adw.SwitchRow, _param) -> None:
        if self.syncing:
            return
        self.settings.data["low_battery_notify"] = row.get_active()
        self.settings.save()
        if not row.get_active():
            self._low_notified.clear()

    def _on_low_battery_threshold_changed(self, row: Adw.SpinRow, _param) -> None:
        if self.syncing:
            return
        self.settings.data["low_battery_threshold"] = int(row.get_value())
        self.settings.save()

    def _on_http_enabled_changed(self, row: Adw.SwitchRow, _param) -> None:
        if self.syncing:
            return
        self.settings.data["http_enabled"] = row.get_active()
        self.settings.save()
        self._restart_http_server()

    def _on_http_port_changed(self, row: Adw.SpinRow, _param) -> None:
        if self.syncing:
            return
        self.settings.data["http_port"] = int(row.get_value())
        self.settings.save()
        if self.settings.http_enabled:
            self._restart_http_server()

    def _on_mini_close(self, _window) -> bool:
        self.mini_window.set_visible(False)
        return True

    def _on_realize(self, _window) -> None:
        surface = self.get_surface()
        if surface is not None:
            surface.connect("notify::state", self._on_surface_state)

    def _on_surface_state(self, surface: Gdk.Surface, _param) -> None:
        # Wayland does not report the minimized state; this path only works on X11.
        minimized = bool(surface.get_state() & Gdk.ToplevelState.MINIMIZED)
        if minimized and self.settings.minimize_to_tray and not self.closing:
            GLib.idle_add(self._hide_to_tray)

    def show_main(self) -> None:
        self.mini_window.set_visible(False)
        self.set_visible(True)
        self.unminimize()
        self.present()

    def _hide_to_tray(self) -> bool:
        if self.tray is None or self.closing:
            return False
        self.set_visible(False)
        self._append_log("WINDOW hidden to system tray")
        return True

    def minimize_on_close(self) -> bool:
        if not self.settings.minimize_to_tray:
            return False
        return self._hide_to_tray()

    def toggle_mini(self) -> None:
        if self.mini_window.get_visible():
            self.mini_window.set_visible(False)
        else:
            self.mini_window.present()

    def quit_application(self) -> None:
        self.closing = True
        self._cancel_retry()
        self.shutdown_session()
        application = self.get_application()
        if application is not None:
            application.quit()

    def reconnect(self) -> None:
        if self.demo or self.busy:
            return
        device = self.device or self._selected_device()
        if device is None:
            self._show_banner(t("Please select the earbuds to reconnect."))
            return
        self.device = device
        self._cancel_retry()
        if self.client is not None:
            self._run_worker(
                t("Reconnecting to {name}", name=device.name),
                lambda: self._reconnect_session(device),
                self._after_connect,
                lambda error: self._schedule_reconnect(str(error)),
            )
        else:
            self._run_worker(
                t("Connecting to {name}", name=device.name),
                lambda: self._connect(device),
                self._after_connect,
                lambda error: self._schedule_reconnect(str(error)),
            )

    def _reconnect_session(self, device: Device) -> tuple[Device, int, RcspClient, dict[str, object]]:
        if self.client is not None:
            self.client.close()
        return self._connect(device)

    def _start_demo(self) -> None:
        self.client = DemoSession()
        self.device = Device(
            path="/demo/redmi-buds-8-pro",
            address="24:B2:31:96:68:50",
            name=t("REDMI Buds 8 Pro (demo)"),
            connected=True,
            paired=True,
            trusted=True,
            service_uuids=(),
        )
        self.devices = [self.device]
        self.channel = 28
        self._populate_devices(self.devices)
        self.last_state = self.client.read_state()
        self._apply_state(self.last_state)
        self._set_connected(True)
        self.connect_button.set_label(t("Demo connected"))
        self.connect_button.set_sensitive(False)
        self.refresh_button.set_sensitive(False)
        self.device_dropdown.set_sensitive(False)
        self._show_banner(t("Demo mode: all changes are simulated locally and are not sent to the earbuds."))
        self._append_log("DEMO session ready")
        self._apply_audio_info((AudioProbe(AudioInfo(
            sink_id=112,
            sink_name="bluez_output.demo",
            device_name="REDMI Buds 8 Pro",
            codec="AAC",
            profile="a2dp-sink",
            sample_rate=48000,
            channels=2,
            format="S16LE",
        )), True))

    def refresh_devices(self) -> None:
        if self.demo or self.busy:
            return
        self._run_worker(
            t("Scanning for paired devices"),
            self._scan_devices,
            self._populate_devices,
        )

    def _scan_devices(self) -> list[Device]:
        return [
            device for device in BlueZ().list_devices()
            if device.paired and any(
                word in device.name.casefold() for word in ("redmi", "xiaomi", "buds")
            )
        ]

    def _populate_devices(self, devices: list[Device]) -> None:
        self.devices = devices
        self.syncing = True
        self.device_model = Gtk.StringList()
        self.device_dropdown.set_model(self.device_model)
        for device in devices:
            state = t("Connected") if device.connected else t("Disconnected")
            self.device_model.append(f"{device.name} · {state} · {device.address}")
        selected_index = 0 if devices else Gtk.INVALID_LIST_POSITION
        if self.settings.last_device_address:
            for index, device in enumerate(devices):
                if device.address == self.settings.last_device_address:
                    selected_index = index
                    break
        self.device_dropdown.set_selected(selected_index)
        self.syncing = False
        if not devices:
            self._show_banner(t("No paired Xiaomi / Redmi earbuds found. Pair them in system Bluetooth first."))
        elif self.settings.auto_connect and self.client is None and not self.demo:
            GLib.timeout_add(500, self._auto_connect_selected)

    def _on_device_selected(self, _dropdown, _param) -> None:
        if self.syncing or self.busy:
            return
        if self.retry_pending:
            self._cancel_retry()
        device = self._selected_device()
        if device is not None:
            self.device = device

    def _auto_connect_selected(self) -> bool:
        if self.client is not None or self.busy or self.closing:
            return False
        device = self._selected_device()
        if device is None:
            return False
        self.reconnect()
        return False

    def _selected_device(self) -> Device | None:
        index = self.device_dropdown.get_selected()
        if 0 <= index < len(self.devices):
            return self.devices[index]
        return None

    def _on_connect_clicked(self, _button) -> None:
        if self.demo:
            return
        if self.retry_pending:
            self._cancel_retry()
            self._show_banner(t("Automatic retry stopped"))
            return
        if self.client is not None:
            self._cancel_retry()
            self._run_worker(t("Closing session"), self._disconnect, lambda: self._after_disconnect())
            return
        device = self._selected_device()
        if device is None:
            self._show_banner(t("Select a paired earbud first."))
            return
        self.reconnect()

    def _connect(self, selected: Device) -> tuple[Device, int, RcspClient, dict[str, object]]:
        bluez = BlueZ()
        device = bluez.ensure_connected(selected)
        channel = find_rfcomm_channel(device.address)
        transport = RfcommTransport(device.address, channel, timeout=1.0)
        client = RcspClient(
            transport,
            timeout=8.0,
            logger=self._log_from_worker,
            on_disconnect=lambda reason: GLib.idle_add(self._on_session_disconnected, reason),
        )
        try:
            client.start()
            auth = client.authenticate()
            state = client.read_state()
        except BaseException:
            client.close()
            raise
        self._log_from_worker(f"AUTH confirmed via {auth}; RFCOMM channel={channel}")
        return device, channel, client, state

    def _after_connect(self, result: tuple[Device, int, RcspClient, dict[str, object]]) -> None:
        self._session_lost = False
        self._empty_poll_count = 0
        self._bluez_disconnect_count = 0
        if self._find_ringing_side is not None:
            # Reconnected while the earbuds may still be ringing from
            # before the disconnect: restart the auto-stop countdown so
            # Stop stays available and the tone cannot run forever.
            self._cancel_find_timer()
            self._find_timer_id = GLib.timeout_add_seconds(
                FIND_AUTO_STOP_SECONDS, self._on_find_timeout
            )
        self._cancel_retry()
        self.device, self.channel, self.client, self.last_state = result
        self.settings.set_last_device_address(self.device.address)
        self._apply_state(self.last_state)
        self._set_connected(True)
        self.device_dropdown.set_sensitive(False)
        self._show_banner("")
        self.refresh_audio_info()
        if self.last_state.get("errors"):
            self._show_banner(t("Connected, but some state could not be read; check the protocol log for details."))

    def _on_session_disconnected(self, reason: str) -> bool:
        if self.closing:
            return False
        self._append_log(f"SESSION interrupted: {reason}")
        # Only a worker already in flight needs _worker_done to start
        # recovery later; when idle, _schedule_reconnect below owns it
        # and the flag must stay clear or it would discard the retry
        # worker's successful reconnect as stale (leaking its session).
        self._session_lost = self.busy
        self._bluez_disconnect_count = 0
        self._cancel_find_timer()
        if self.client is not None:
            self.client.close()
        self.client = None
        self.channel = None
        self.last_state = {}
        self._apply_state({})
        self._set_connected(False)
        self.device_dropdown.set_sensitive(True)
        self._schedule_reconnect(reason)
        return False

    def _schedule_reconnect(self, reason: str) -> None:
        if self.demo or self.closing or not self.settings.auto_reconnect or self.device is None:
            return
        if self.retry_pending or self.busy:
            return
        self.retry_pending = True
        self._session_lost = False
        self.retry_attempt += 1
        delay = min(30, 2 ** min(self.retry_attempt, 5))
        self._show_banner(t("Connection lost: {reason}; retrying in {delay} seconds (attempt {attempt}).", reason=reason, delay=delay, attempt=self.retry_attempt))
        self.connect_button.set_label(t("Stop retry"))
        self.connect_button.set_sensitive(True)
        self.device_dropdown.set_sensitive(True)
        self.retry_timeout_id = GLib.timeout_add_seconds(delay, self._retry_tick)

    def _retry_tick(self) -> bool:
        self.retry_timeout_id = 0
        if not self.retry_pending or self.closing:
            self.retry_pending = False
            return False
        self.retry_pending = False
        device = self.device
        if device is None:
            return False
        self._run_worker(
            t("Retrying {name}", name=device.name),
            lambda: self._connect(device),
            self._after_connect,
            lambda error: self._schedule_reconnect(str(error)),
        )
        return False

    def _cancel_retry(self) -> None:
        if self.retry_timeout_id:
            GLib.source_remove(self.retry_timeout_id)
            self.retry_timeout_id = 0
        self.retry_pending = False
        self.retry_attempt = 0
        if not self.busy and self.client is None and not self.demo:
            self.connect_button.set_label(t("Connect"))
            self.connect_button.set_sensitive(True)

    def _disconnect(self) -> None:
        if self.client is not None:
            self.client.close()
        return None

    def _after_disconnect(self) -> None:
        self._cancel_anc_level_timer()
        self._cancel_find_timer()
        self._bluez_disconnect_count = 0
        self.client = None
        self.device = None
        self.channel = None
        self.last_state = {}
        self._set_connected(False)
        self.device_dropdown.set_sensitive(True)
        self._apply_state({})
        self._append_log("SESSION closed; system Bluetooth audio was not disconnected")

    def _merged_state(
        self,
        run_info: dict[str, object] | None = None,
        configs: dict[str, object] | None = None,
    ) -> dict[str, object]:
        """Copy of last_state with a targeted read-back merged in.

        Write operations refresh only what they changed instead of running a
        full read_state() (10 sequential requests, each with its own timeout)
        while every control sits disabled behind the busy flag.
        """
        state = copy.deepcopy(self.last_state) if isinstance(self.last_state, dict) else {}
        if run_info is not None:
            state["run_info"] = run_info
        if configs:
            merged = dict(state.get("configs", {})) if isinstance(state.get("configs"), dict) else {}
            merged.update(configs)
            state["configs"] = merged
        return state

    def _on_write_failed(self, error: BaseException) -> None:
        # Never judge the session dead from a failed write: set commands are
        # fire-and-forget and read-backs can time out or return short
        # payloads on a perfectly healthy link (e.g. while the earbuds
        # reconfigure audio after an ANC switch). Restore the last known
        # state and let the transport's own disconnect notification, or
        # several consecutive fully unanswered polls, decide the session
        # is really gone.
        self._apply_state(self.last_state)

    def _on_anc_clicked(self, mode: int) -> None:
        if self.syncing or self.busy or self.client is None:
            self._restore_anc_button()
            return
        self._run_worker(
            t("Setting noise cancelling mode"),
            lambda: self._write_anc(mode),
            self._apply_state,
            self._on_write_failed,
        )

    def _write_anc(self, mode: int) -> dict[str, object]:
        assert self.client is not None
        self.client.set_anc_mode(mode)
        time.sleep(0.3)
        try:
            # Bounded read-back so a slow answer does not keep every control
            # grey, but a failed read-back is not a lost session: reflect
            # the requested mode and let the next poll reconcile.
            run_info = self.client.read_run_info(timeout=2.5)
        except ProtocolError:
            previous = self.last_state.get("run_info", {}) if isinstance(self.last_state, dict) else {}
            run_info = {**(previous if isinstance(previous, dict) else {}), "anc_mode": mode}
        configs: dict[str, object] = {}
        level_id = int(ConfigId.ANC_LEVEL)
        try:
            configs[f"0x{level_id:02X}"] = self.client.read_config(level_id, timeout=2.5)
        except ProtocolError:
            pass
        return self._merged_state(run_info=run_info, configs=configs)

    def _on_anc_level_changed(self, scale: Gtk.Scale) -> None:
        if self.syncing or not self._anc_level_supported:
            return
        if self.busy or self.client is None:
            self._update_anc_level_control(self.last_state)
            return
        level = int(round(scale.get_value())) - 1
        if not 0 <= level <= ANC_LEVEL_MAX:
            return
        if self._anc_level_timer_id:
            GLib.source_remove(self._anc_level_timer_id)
        self._pending_anc_level = level
        self._anc_level_timer_id = GLib.timeout_add(ANC_LEVEL_DEBOUNCE_MS, self._apply_pending_anc_level)

    def _apply_pending_anc_level(self) -> bool:
        self._anc_level_timer_id = 0
        level = self._pending_anc_level
        self._pending_anc_level = None
        if level is None:
            return False
        if self.closing or self.client is None or self.busy or not self._anc_level_supported:
            self._update_anc_level_control(self.last_state)
            return False
        self._run_worker(
            t("Setting noise cancelling level"),
            lambda: self._write_anc_level(level),
            self._apply_state,
            self._on_write_failed,
        )
        return False

    def _cancel_anc_level_timer(self) -> None:
        if self._anc_level_timer_id:
            GLib.source_remove(self._anc_level_timer_id)
            self._anc_level_timer_id = 0
        self._pending_anc_level = None

    def _write_anc_level(self, strength: int) -> dict[str, object]:
        assert self.client is not None
        configs: dict[str, object] = {}
        previous_configs = self.last_state.get("configs", {}) if isinstance(self.last_state, dict) else {}
        adaptive_id = int(ConfigId.ADAPTIVE_ANC)
        if _first_hex_byte(_config_hex(previous_configs, "0x25")) not in (None, 0):
            self.client.set_config(adaptive_id, b"\x00")
            time.sleep(0.4)
            try:
                configs[f"0x{adaptive_id:02X}"] = self.client.read_config(adaptive_id, timeout=2.5)
            except ProtocolError:
                configs[f"0x{adaptive_id:02X}"] = {"reported_id": adaptive_id, "value": "00"}
        mode = int(RcspAncModes.NOISE_CANCELLING)
        level_id = int(ConfigId.ANC_LEVEL)
        self.client.set_anc_level(mode, strength)
        time.sleep(0.4)
        try:
            configs[f"0x{level_id:02X}"] = self.client.read_config(level_id, timeout=2.5)
        except ProtocolError:
            configs[f"0x{level_id:02X}"] = {
                "reported_id": level_id,
                "value": encode_anc_level(mode, strength).hex(),
            }
        try:
            run_info = self.client.read_run_info(timeout=2.5)
        except ProtocolError:
            previous = self.last_state.get("run_info", {}) if isinstance(self.last_state, dict) else {}
            run_info = {**(previous if isinstance(previous, dict) else {}), "anc_mode": mode}
        return self._merged_state(run_info=run_info, configs=configs)

    def _on_low_latency_changed(self, _row, _param) -> None:
        if self.syncing or self.busy or self.client is None:
            return
        enabled = self.low_latency_row.get_active()
        self._run_worker(
            t("Setting low latency"),
            lambda: self._write_low_latency(enabled),
            self._apply_state,
            self._on_write_failed,
        )

    def _write_low_latency(self, enabled: bool) -> dict[str, object]:
        return self._write_config(int(ConfigId.LOW_LATENCY), bytes((1 if enabled else 0,)))

    def _on_config_switch_changed(self, row: Adw.SwitchRow, _param, key: str, config_id: int) -> None:
        if self.syncing or self.busy or self.client is None:
            if self.client is None or self.busy:
                self._restore_config_switch(key)
            return
        enabled = row.get_active()
        title = row.get_title()
        self._run_worker(
            t("Updating {name}", name=title),
            lambda: self._write_config_switch(config_id, enabled),
            self._apply_state,
            self._on_write_failed,
        )

    def _restore_config_switch(self, key: str) -> None:
        if key not in self.config_switches:
            return
        row, _config_id = self.config_switches[key]
        configs = self.last_state.get("configs", {}) if isinstance(self.last_state, dict) else {}
        value = _config_hex(configs, key)
        self.syncing = True
        try:
            row.set_active(bool(value) and int(value[:2], 16) != 0)
        finally:
            self.syncing = False

    def _write_config_switch(self, config_id: int, enabled: bool) -> dict[str, object]:
        if config_id == int(ConfigId.ADAPTIVE_ANC):
            return self._write_adaptive_anc(enabled)
        return self._write_config(config_id, bytes((1 if enabled else 0,)))

    def _write_adaptive_anc(self, enabled: bool) -> dict[str, object]:
        assert self.client is not None
        config_id = int(ConfigId.ADAPTIVE_ANC)
        value = bytes((1 if enabled else 0,))
        self.client.set_config(config_id, value)
        time.sleep(0.4)
        configs: dict[str, object] = {}
        try:
            configs[f"0x{config_id:02X}"] = self.client.read_config(config_id, timeout=2.5)
        except ProtocolError:
            configs[f"0x{config_id:02X}"] = {"reported_id": config_id, "value": value.hex()}
        run_info: dict[str, object] | None = None
        if enabled:
            level_id = int(ConfigId.ANC_LEVEL)
            try:
                configs[f"0x{level_id:02X}"] = self.client.read_config(level_id, timeout=2.5)
            except ProtocolError:
                pass
            try:
                run_info = self.client.read_run_info(timeout=2.5)
            except ProtocolError:
                previous = self.last_state.get("run_info", {}) if isinstance(self.last_state, dict) else {}
                run_info = {**(previous if isinstance(previous, dict) else {}),
                            "anc_mode": int(RcspAncModes.NOISE_CANCELLING)}
        return self._merged_state(run_info=run_info, configs=configs)

    def _write_config(self, config_id: int, value: bytes, delay: float = 0.3) -> dict[str, object]:
        assert self.client is not None
        self.client.set_config(config_id, value)
        time.sleep(delay)
        key = f"0x{config_id:02X}"
        try:
            entry = self.client.read_config(config_id, timeout=2.5)
        except ProtocolError:
            # Unsupported/slow config read-back: keep the requested value,
            # keep the session; the next poll reconciles.
            entry = {"reported_id": config_id, "value": value.hex()}
        return self._merged_state(configs={key: entry})

    def _on_find_clicked(self, side: int) -> None:
        if self.client is None or self.busy or self._find_ringing_side is not None:
            return
        self._show_find_confirm(side)

    def _show_find_confirm(self, side: int) -> None:
        dialog = Adw.AlertDialog(
            heading=t("Ring earbuds?"),
            body=t("The locator tone is very loud. Remove the earbuds from your ears first to avoid hearing damage. Continue?"),
        )
        dialog.add_response("cancel", t("Cancel"))
        dialog.add_response("ring", t("Ring now"))
        dialog.set_response_appearance("ring", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_find_dialog_response, side)
        self._find_dialog = dialog
        dialog.present(self)

    def _on_find_dialog_response(self, _dialog, response: str, side: int) -> None:
        self._find_dialog = None
        if response != "ring":
            return
        self._start_find(side)

    def _start_find(self, side: int) -> None:
        if self.client is None or self.busy or self._find_ringing_side is not None:
            return
        self._run_worker(
            t("Ringing earbuds"),
            lambda: self._write_find_start(side),
            lambda _result: self._after_find_start(side),
            self._on_write_failed,
        )

    def _write_find_start(self, side: int) -> None:
        assert self.client is not None
        self.client.set_find_device(True, side)

    def _after_find_start(self, side: int) -> None:
        if self.client is None or self.closing:
            return
        self._cancel_find_timer()
        self._find_ringing_side = side
        self._find_timer_id = GLib.timeout_add_seconds(FIND_AUTO_STOP_SECONDS, self._on_find_timeout)
        self._update_find_controls()

    def _on_find_stop_clicked(self, _button) -> None:
        if self.client is None or self.busy or self._find_ringing_side is None:
            return
        self._stop_find()

    def _stop_find(self, auto: bool = False) -> None:
        side = self._find_ringing_side
        if side is None:
            return
        if self.client is None or self.closing:
            self._reset_find_state()
            self._update_find_controls()
            return
        if self.busy:
            if auto:
                self._find_timer_id = GLib.timeout_add_seconds(FIND_AUTO_STOP_RETRY_SECONDS, self._on_find_timeout)
            return
        self._cancel_find_timer()
        self._run_worker(
            t("Stopping ringing"),
            lambda: self._write_find_stop(side),
            lambda _result: self._after_find_stop(side),
            self._on_find_stop_failed,
        )

    def _write_find_stop(self, side: int) -> None:
        assert self.client is not None
        self.client.set_find_device(False, side)

    def _after_find_stop(self, side: int) -> None:
        if self._find_ringing_side == side:
            self._find_ringing_side = None
        self._update_find_controls()

    def _on_find_stop_failed(self, error: BaseException) -> None:
        self._find_ringing_side = None
        self._on_write_failed(error)

    def _on_find_timeout(self) -> bool:
        self._find_timer_id = 0
        if self._find_ringing_side is None:
            return False
        if self.busy:
            self._find_timer_id = GLib.timeout_add_seconds(FIND_AUTO_STOP_RETRY_SECONDS, self._on_find_timeout)
            return False
        self._stop_find(auto=True)
        return False

    def _cancel_find_timer(self) -> None:
        if self._find_timer_id:
            GLib.source_remove(self._find_timer_id)
            self._find_timer_id = 0

    def _reset_find_state(self) -> None:
        self._cancel_find_timer()
        self._find_ringing_side = None

    def _update_find_controls(self) -> None:
        control_sensitive = self.client is not None and not self.busy
        ringing = self._find_ringing_side is not None
        for button in self.find_buttons.values():
            button.set_sensitive(control_sensitive and not ringing)
        if self.find_stop_button is not None:
            self.find_stop_button.set_sensitive(control_sensitive and ringing)

    def _open_gesture_dialog(self, _row=None) -> None:
        if self.gesture_dialog is None:
            self._build_gesture_dialog()
        assert self.gesture_dialog is not None
        self._update_gesture_dialog(self.last_state)
        self.gesture_dialog.present(self)

    def _build_gesture_dialog(self) -> None:
        dialog = Adw.Dialog()
        dialog.set_title(t("Touch gestures"))
        dialog.set_content_width(440)
        dialog.set_content_height(640)
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title=t("Touch gestures")))
        toolbar.add_top_bar(header)
        page = Adw.PreferencesPage()
        for side, title_key in (("left", "Left earbud"), ("right", "Right earbud")):
            group = Adw.PreferencesGroup(title=t(title_key))
            for label_key, gesture_type in GESTURE_TYPES:
                row = Adw.ComboRow(title=t(label_key))
                actions = _gesture_actions_for(gesture_type)
                row.set_model(Gtk.StringList.new([t(label) for label, _value in actions]))
                row.connect("notify::selected", self._on_gesture_changed, side, gesture_type)
                group.add(row)
                self._gesture_rows[(side, gesture_type)] = row
            page.add(group)
        noise_group = Adw.PreferencesGroup(
            title=t("Long-press noise cycle"),
            description=t("Choose at least two noise control modes for each earbud."),
        )
        for side, title_key in (("left", "Left"), ("right", "Right")):
            row = Adw.ActionRow(title=t(title_key))
            choices = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            for label_key, bit in NOISE_CYCLE_MODES:
                check = Gtk.CheckButton(label=t(label_key))
                check.connect("toggled", self._on_noise_cycle_toggled, side, bit)
                choices.append(check)
                self._noise_cycle_checks[(side, bit)] = check
            row.add_suffix(choices)
            noise_group.add(row)
        page.add(noise_group)
        toolbar.set_content(page)
        dialog.set_child(toolbar)
        self.gesture_dialog = dialog

    def _update_gesture_dialog(self, state: dict[str, object]) -> None:
        was_syncing = self.syncing
        self.syncing = True
        try:
            configs = state.get("configs", {}) if isinstance(state, dict) else {}
            gesture_hex = _config_hex(configs, "0x02")
            parsed: dict[int, tuple[int, int]] | None = None
            if gesture_hex:
                try:
                    parsed = parse_gesture_assignments(bytes.fromhex(gesture_hex))
                except ValueError:
                    parsed = None
            noise_hex = _config_hex(configs, "0x0A")
            noise_masks: tuple[int, int] | None = None
            if noise_hex:
                try:
                    noise_masks = parse_noise_cycle(bytes.fromhex(noise_hex))
                except ValueError:
                    noise_masks = None
            connected = self.client is not None
            busy = self.busy
            gestures_supported = parsed is not None
            noise_supported = noise_masks is not None
            self._gestures_supported = gestures_supported
            self._noise_cycle_supported = noise_supported
            self._gesture_assignments = dict(parsed) if parsed is not None else {}
            self._noise_cycle_masks = noise_masks
            if self.gesture_row is not None:
                self.gesture_row.set_sensitive(connected and not busy and gestures_supported)
                if connected and not gestures_supported:
                    self.gesture_row.set_subtitle(t("Not supported by this device"))
                else:
                    self.gesture_row.set_subtitle(t("Customize left and right earbud gestures."))
            controls_sensitive = connected and not busy and gestures_supported
            for (side, gesture_type), row in self._gesture_rows.items():
                actions = _gesture_actions_for(gesture_type)
                values = [value for _label, value in actions]
                current = None
                if parsed is not None and gesture_type in parsed:
                    current = parsed[gesture_type][0 if side == "left" else 1]
                if current in values:
                    row.set_selected(values.index(current))
                    row.set_subtitle("")
                else:
                    row.set_selected(Gtk.INVALID_LIST_POSITION)
                    if not connected:
                        row.set_subtitle("")
                    elif not gestures_supported:
                        row.set_subtitle(t("Not supported by this device"))
                    elif current is not None:
                        row.set_subtitle(
                            t("Current action is not supported; choose a new action to overwrite it.")
                        )
                    else:
                        row.set_subtitle("")
                row.set_sensitive(controls_sensitive)
            noise_sensitive = connected and not busy and gestures_supported and noise_supported
            for (side, bit), check in self._noise_cycle_checks.items():
                mask = noise_masks[0 if side == "left" else 1] if noise_masks is not None else 0
                check.set_active(bool(mask & (1 << bit)))
                check.set_sensitive(noise_sensitive)
        finally:
            self.syncing = was_syncing

    def _restore_gesture_dialog(self) -> None:
        if self.gesture_dialog is not None:
            self._update_gesture_dialog(self.last_state)

    def _write_gesture(self, side: str, gesture_type: int, action: int) -> dict[str, object]:
        assert self.client is not None
        self.client.set_gesture(gesture_type, side, action)
        time.sleep(0.4)
        config_id = int(ConfigId.GESTURES)
        try:
            entry = self.client.read_config(config_id, timeout=2.5)
        except ProtocolError:
            assignments = dict(self._gesture_assignments)
            left, right = assignments.get(gesture_type, (8, 8))
            if side == "left":
                left = action
            else:
                right = action
            assignments[gesture_type] = (left, right)
            entry = {"reported_id": config_id, "value": _gesture_config_value(assignments).hex()}
        return self._merged_state(configs={f"0x{config_id:02X}": entry})

    def _on_gesture_changed(
        self, row: Adw.ComboRow, _param, side: str, gesture_type: int
    ) -> None:
        if self.syncing:
            return
        if self.busy or self.client is None or not self._gestures_supported:
            self._restore_gesture_dialog()
            return
        actions = _gesture_actions_for(gesture_type)
        index = row.get_selected()
        if not 0 <= index < len(actions):
            self._restore_gesture_dialog()
            return
        action = actions[index][1]
        self._run_worker(
            t("Updating {name}", name=t("Touch gestures")),
            lambda: self._write_gesture(side, gesture_type, action),
            self._apply_state,
            self._on_write_failed,
        )

    def _write_noise_cycle(self, side: str, mask: int) -> dict[str, object]:
        assert self.client is not None
        self.client.set_noise_cycle(side, mask)
        time.sleep(0.4)
        config_id = int(ConfigId.NOISE_CYCLE)
        try:
            entry = self.client.read_config(config_id, timeout=2.5)
        except ProtocolError:
            left, right = self._noise_cycle_masks if self._noise_cycle_masks is not None else (0b110, 0b110)
            if side == "left":
                left = mask
            else:
                right = mask
            entry = {"reported_id": config_id, "value": bytes((left, right)).hex()}
        return self._merged_state(configs={f"0x{config_id:02X}": entry})

    def _on_noise_cycle_toggled(
        self, _check: Gtk.CheckButton, side: str, bit: int
    ) -> None:
        if self.syncing:
            return
        if self.busy or self.client is None or not self._gestures_supported:
            self._restore_gesture_dialog()
            return
        mask = 0
        for (check_side, check_bit), check in self._noise_cycle_checks.items():
            if check_side == side and check.get_active():
                mask |= 1 << check_bit
        if mask.bit_count() < 2:
            self._restore_gesture_dialog()
            return
        self._run_worker(
            t("Updating {name}", name=t("Long-press noise cycle")),
            lambda: self._write_noise_cycle(side, mask),
            self._apply_state,
            self._on_write_failed,
        )

    def _open_spatial_dialog(self, _row=None) -> None:
        if self.spatial_dialog is None:
            self._build_spatial_dialog()
        assert self.spatial_dialog is not None
        self._update_spatial_dialog(self.last_state)
        self.spatial_dialog.present(self)

    def _build_spatial_dialog(self) -> None:
        dialog = Adw.Dialog()
        dialog.set_title(t("Spatial audio"))
        dialog.set_content_width(420)
        dialog.set_content_height(560)
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title=t("Spatial audio")))
        toolbar.add_top_bar(header)
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title=t("Spatial audio"),
            description=t("Configure immersive audio, head tracking and scene rendering."),
        )
        self.spatial_switch = Adw.SwitchRow(
            title=t("Immersive sound"),
            subtitle=t("Adds immersion and a sense of space when listening."),
        )
        self.spatial_switch.connect("notify::active", self._on_spatial_switch_changed)
        group.add(self.spatial_switch)

        self.spatial_audio_mode_row = Adw.ComboRow(title=t("Audio mode"))
        self.spatial_audio_mode_row.set_model(Gtk.StringList.new([t(label) for label, _value in SPATIAL_AUDIO_MODES]))
        self.spatial_audio_mode_row.connect("notify::selected", self._on_spatial_audio_mode_changed)
        group.add(self.spatial_audio_mode_row)

        self.spatial_head_row = Adw.SwitchRow(
            title=t("Head tracking"),
            subtitle=t("Keeps sound anchored in space and stable in direction when you turn your head."),
        )
        self.spatial_head_row.connect("notify::active", self._on_spatial_head_changed)
        group.add(self.spatial_head_row)

        self.spatial_surround_row = Adw.SwitchRow(
            title=t("Virtual surround"),
            subtitle=t("Adds a virtual surround sound effect."),
        )
        self.spatial_surround_row.connect("notify::active", self._on_spatial_surround_changed)
        group.add(self.spatial_surround_row)

        self.spatial_scene_row = Adw.ComboRow(title=t("Scene rendering"))
        self.spatial_scene_row.set_model(Gtk.StringList.new([t(label) for label, _value in SPATIAL_SCENES]))
        self.spatial_scene_row.connect("notify::selected", self._on_spatial_scene_changed)
        group.add(self.spatial_scene_row)

        page.add(group)
        toolbar.set_content(page)
        dialog.set_child(toolbar)
        self.spatial_dialog = dialog

    @staticmethod
    def _spatial_raw(configs: object) -> int | None:
        return _first_hex_byte(_config_hex(configs, "0x1E"))

    def _update_spatial_dialog(self, state: dict[str, object]) -> None:
        was_syncing = self.syncing
        self.syncing = True
        try:
            configs = state.get("configs", {}) if isinstance(state, dict) else {}
            raw = self._spatial_raw(configs)
            connected = self.client is not None
            busy = self.busy
            self._spatial_supported = raw is not None
            enabled = bool(raw & 0x01) if raw is not None else False
            head = bool(raw & 0x08) if raw is not None else False
            surround = bool(raw & 0x10) if raw is not None else False
            mode_value = _first_hex_byte(_config_hex(configs, "0x68"))
            mode_supported = mode_value in (0, 1)
            mode_index = 1 if mode_value == 1 else 0
            scene_hex = _config_hex(configs, "0x36")
            scene_data = b""
            if scene_hex:
                try:
                    scene_data = bytes.fromhex(scene_hex)
                except ValueError:
                    scene_data = b""
            scene_supported = bool(scene_data)
            scene_enabled = bool(scene_data) and scene_data[0] == 1
            scene_index = 0
            if scene_enabled and len(scene_data) > 1 and 1 <= scene_data[1] <= 5:
                scene_index = scene_data[1]
            self._spatial_state = enabled
            self._spatial_mode_supported = mode_supported
            self._spatial_scene_supported = scene_supported
            self._spatial_audio_mode = mode_index

            if self.spatial_row is not None:
                self.spatial_row.set_sensitive(connected and not busy and raw is not None)
                if not connected:
                    self.spatial_row.set_subtitle(t("Enable spatial audio rendering."))
                elif raw is None:
                    self.spatial_row.set_subtitle(t("Not supported by this device"))
                else:
                    self.spatial_row.set_subtitle(t("Spatial audio on") if enabled else t("Spatial audio off"))

            if self.spatial_switch is not None:
                self.spatial_switch.set_sensitive(connected and not busy and raw is not None)
                self.spatial_switch.set_subtitle(
                    t("Adds immersion and a sense of space when listening.")
                    if raw is not None
                    else (t("Not supported by this device") if connected else t("Adds immersion and a sense of space when listening."))
                )
                self.spatial_switch.set_active(enabled)
            if self.spatial_audio_mode_row is not None:
                self.spatial_audio_mode_row.set_sensitive(
                    connected and not busy and raw is not None and enabled and mode_supported
                )
                self.spatial_audio_mode_row.set_subtitle(
                    t("Select the spatial audio engine.")
                    if mode_supported
                    else (t("Not supported by this device") if connected else "")
                )
                self.spatial_audio_mode_row.set_selected(mode_index if mode_supported else 0)
            if self.spatial_head_row is not None:
                self.spatial_head_row.set_sensitive(connected and not busy and raw is not None and enabled)
                self.spatial_head_row.set_subtitle(t("Keeps sound anchored in space and stable in direction when you turn your head."))
                self.spatial_head_row.set_active(head)
            if self.spatial_surround_row is not None:
                self.spatial_surround_row.set_sensitive(connected and not busy and raw is not None and enabled)
                self.spatial_surround_row.set_subtitle(t("Adds a virtual surround sound effect."))
                self.spatial_surround_row.set_active(surround)
            if self.spatial_scene_row is not None:
                scene_allowed = raw is not None and enabled and (not mode_supported or mode_index == 0)
                self.spatial_scene_row.set_sensitive(connected and not busy and scene_supported and scene_allowed)
                if not scene_supported:
                    self.spatial_scene_row.set_subtitle(
                        t("Not supported by this device") if connected else ""
                    )
                elif not mode_supported or mode_index == 0:
                    self.spatial_scene_row.set_subtitle(
                        t("Adjusts the earbuds' sound balance for different content.")
                    )
                else:
                    self.spatial_scene_row.set_subtitle(t("Available with Xiaomi spatial audio."))
                self.spatial_scene_row.set_selected(scene_index)
        finally:
            self.syncing = was_syncing

    def _restore_spatial_dialog(self) -> None:
        if self.spatial_dialog is not None:
            self._update_spatial_dialog(self.last_state)

    def _write_spatial_bitmap(
        self,
        enabled: bool | None = None,
        head: bool | None = None,
        surround: bool | None = None,
    ) -> dict[str, object]:
        assert self.client is not None
        configs = self.last_state.get("configs", {}) if isinstance(self.last_state, dict) else {}
        raw = self._spatial_raw(configs)
        current_enabled = bool(raw & 0x01) if raw is not None else False
        current_head = bool(raw & 0x08) if raw is not None else False
        current_surround = bool(raw & 0x10) if raw is not None else False
        preference = ((raw >> 1) & 0x03) if raw is not None else 1
        target_enabled = current_enabled if enabled is None else enabled
        if not target_enabled:
            value = 0x00
        else:
            if raw in (None, 0):
                preference = 1
            target_head = current_head if head is None else head
            target_surround = current_surround if surround is None else surround
            value = (
                0x01
                | ((preference & 0x03) << 1)
                | (0x08 if target_head else 0x00)
                | (0x10 if target_surround else 0x00)
            )
        self.client.set_config(int(ConfigId.SPATIAL_AUDIO_SWITCH), bytes((value,)))
        time.sleep(0.4)
        # The UI derives spatial state from the bitmap config (0x1E), which
        # mirrors the switch value; read back just that one config.
        bitmap_id = int(ConfigId.SPATIAL_AUDIO_BITMAP)
        try:
            entry = self.client.read_config(bitmap_id, timeout=2.5)
        except ProtocolError:
            entry = {"reported_id": bitmap_id, "value": bytes((value,)).hex()}
        return self._merged_state(configs={f"0x{bitmap_id:02X}": entry})

    def _on_spatial_switch_changed(self, row: Adw.SwitchRow, _param) -> None:
        if self.syncing or self.busy or self.client is None:
            if self.client is None or self.busy:
                self._restore_spatial_dialog()
            return
        enabled = row.get_active()
        self._run_worker(
            t("Updating {name}", name=t("Spatial audio")),
            lambda: self._write_spatial_bitmap(enabled=enabled),
            self._apply_state,
            self._on_write_failed,
        )

    def _on_spatial_head_changed(self, row: Adw.SwitchRow, _param) -> None:
        if self.syncing or self.busy or self.client is None:
            if self.client is None or self.busy:
                self._restore_spatial_dialog()
            return
        head = row.get_active()
        self._run_worker(
            t("Updating {name}", name=t("Head tracking")),
            lambda: self._write_spatial_bitmap(head=head),
            self._apply_state,
            self._on_write_failed,
        )

    def _on_spatial_surround_changed(self, row: Adw.SwitchRow, _param) -> None:
        if self.syncing or self.busy or self.client is None:
            if self.client is None or self.busy:
                self._restore_spatial_dialog()
            return
        surround = row.get_active()
        self._run_worker(
            t("Updating {name}", name=t("Virtual surround")),
            lambda: self._write_spatial_bitmap(surround=surround),
            self._apply_state,
            self._on_write_failed,
        )

    def _on_spatial_audio_mode_changed(self, row: Adw.ComboRow, _param) -> None:
        if self.syncing or self.busy or self.client is None:
            if self.client is None or self.busy:
                self._restore_spatial_dialog()
            return
        index = row.get_selected()
        if not 0 <= index < len(SPATIAL_AUDIO_MODES):
            return
        mode = SPATIAL_AUDIO_MODES[index][1]
        self._run_worker(
            t("Updating {name}", name=t("Audio mode")),
            lambda: self._write_config(int(ConfigId.DOLBY_AUDIO_SPATIAL_MODE), bytes((mode,)), 0.4),
            self._apply_state,
            self._on_write_failed,
        )

    def _on_spatial_scene_changed(self, row: Adw.ComboRow, _param) -> None:
        if self.syncing or self.busy or self.client is None:
            if self.client is None or self.busy:
                self._restore_spatial_dialog()
            return
        index = row.get_selected()
        if not 0 <= index < len(SPATIAL_SCENES):
            return
        scene = SPATIAL_SCENES[index][1]
        payload = bytes((0,)) if scene is None else bytes((1, int(scene)))
        self._run_worker(
            t("Updating {name}", name=t("Scene rendering")),
            lambda: self._write_config(int(ConfigId.SCENE_RENDERING), payload, 0.4),
            self._apply_state,
            self._on_write_failed,
        )

    @staticmethod
    def _config_subtitle(key: str) -> str:
        for entry_key, _title_key, subtitle_key, _config_id in CONFIG_CONTROLS:
            if entry_key == key:
                return t(subtitle_key)
        return ""

    @staticmethod
    def _merge_partial_state(
        previous: dict[str, object], state: dict[str, object]
    ) -> dict[str, object]:
        """Keep last known readings when a refresh only returns part of the
        state (timed-out requests are omitted by read_state), instead of
        blanking battery levels and marking configs unsupported."""
        merged = copy.deepcopy(previous)
        for key, value in state.items():
            if key == "configs" and isinstance(value, dict):
                configs = dict(merged.get("configs", {})) if isinstance(merged.get("configs"), dict) else {}
                configs.update(value)
                merged["configs"] = configs
            elif key == "device_info" and isinstance(value, dict):
                info = dict(merged.get("device_info", {})) if isinstance(merged.get("device_info"), dict) else {}
                batteries = dict(info.get("battery", {})) if isinstance(info.get("battery"), dict) else {}
                new_batteries = value.get("battery")
                if isinstance(new_batteries, dict):
                    for slot, reading in new_batteries.items():
                        if reading is not None:
                            batteries[slot] = reading
                info.update({k: v for k, v in value.items() if k != "battery" and v})
                if batteries:
                    info["battery"] = batteries
                merged["device_info"] = info
            elif value:
                merged[key] = value
        return merged

    def _update_anc_level_control(self, state: dict[str, object]) -> None:
        if self.anc_level_row is None or self.anc_level_scale is None:
            return
        was_syncing = self.syncing
        self.syncing = True
        try:
            info = state.get("device_info", {}) if isinstance(state, dict) else {}
            vid = str(info.get("vid", "")).strip().casefold() if isinstance(info, dict) else ""
            pid = str(info.get("pid", "")).strip().casefold() if isinstance(info, dict) else ""
            level_count = ANC_LEVEL_MODELS.get((vid, pid))
            configs = state.get("configs", {}) if isinstance(state, dict) else {}
            parsed = None
            raw_hex = _config_hex(configs, "0x0B")
            if raw_hex:
                try:
                    parsed = parse_anc_level(bytes.fromhex(raw_hex))
                except ValueError:
                    parsed = None
            supported = level_count is not None and parsed is not None
            self._anc_level_supported = supported
            run_info = state.get("run_info", {}) if isinstance(state, dict) else {}
            mode = run_info.get("anc_mode") if isinstance(run_info, dict) else None
            adaptive = _first_hex_byte(_config_hex(configs, "0x25")) not in (None, 0)
            connected = self.client is not None
            if parsed is not None and mode == int(RcspAncModes.NOISE_CANCELLING):
                self._anc_level_remembered = parsed[1]
            if mode == int(RcspAncModes.NOISE_CANCELLING) and parsed is not None:
                self.anc_level_scale.set_value(parsed[1] + 1)
            else:
                self.anc_level_scale.set_value(self._anc_level_remembered + 1)
            if not connected:
                subtitle = t("Light to deep")
                sensitive = False
            elif not supported:
                subtitle = t("Not supported by this device")
                sensitive = False
            elif mode != int(RcspAncModes.NOISE_CANCELLING):
                subtitle = t("Available in Noise cancelling mode")
                sensitive = False
            elif adaptive:
                subtitle = t("Turn off Adaptive ANC to adjust the level manually")
                sensitive = False
            else:
                subtitle = t("Light to deep")
                sensitive = not self.busy
            self.anc_level_row.set_subtitle(subtitle)
            self.anc_level_scale.set_sensitive(sensitive)
        finally:
            self.syncing = was_syncing

    def _apply_state(self, state: dict[str, object]) -> None:
        if state and self.last_state and state is not self.last_state:
            state = self._merge_partial_state(self.last_state, state)
        self.last_state = state
        self.syncing = True
        battery_summary: dict[str, tuple[int, bool] | None] = {}
        anc: int | None = None
        try:
            info = state.get("device_info", {})
            if isinstance(info, dict):
                batteries = info.get("battery", {})
                if isinstance(batteries, dict):
                    for key, (level_label, state_label, bar) in self.battery_widgets.items():
                        reading = batteries.get(key)
                        if isinstance(reading, (list, tuple)) and reading:
                            level = int(reading[0])
                            charging = bool(reading[1]) if len(reading) > 1 else False
                            level_label.set_label(f"{level}%")
                            state_label.set_label(t("Charging") if charging else t("Not charging"))
                            bar.set_value(level)
                            self.mini_battery_labels[key].set_label(f"{level}%")
                            battery_summary[key] = (level, charging)
                        else:
                            level_label.set_label("--")
                            state_label.set_label(t("No reading"))
                            bar.set_value(0)
                            self.mini_battery_labels[key].set_label("--")
                            battery_summary[key] = None
                firmware = info.get("firmware_1")
                self.firmware_row.set_subtitle(str(firmware or "--"))
                vid = info.get("vid")
                pid = info.get("pid")
                self.vidpid_row.set_subtitle(f"{vid or '--'} / {pid or '--'}")
            run_info = state.get("run_info", {})
            mode = run_info.get("anc_mode") if isinstance(run_info, dict) else None
            if mode in self.anc_buttons:
                self.anc_buttons[int(mode)].set_active(True)
                self.mini_anc_buttons[int(mode)].set_active(True)
                anc = int(mode)
                self.noise_summary.set_subtitle({
                    RcspAncModes.OFF: t("Ambient sound off"),
                    RcspAncModes.NOISE_CANCELLING: t("Noise cancelling on"),
                    RcspAncModes.TRANSPARENCY: t("Transparency on"),
                }[RcspAncModes(mode)])
            configs = state.get("configs", {})
            low_latency = None
            connected_now = self.client is not None
            if isinstance(configs, dict):
                entry = configs.get("0x2F")
                if isinstance(entry, dict):
                    value = str(entry.get("value", ""))
                    if value:
                        low_latency = int(value[:2], 16) != 0
                for key, (row, _config_id) in self.config_switches.items():
                    entry = configs.get(key)
                    value = str(entry.get("value", "")) if isinstance(entry, dict) else ""
                    supported = bool(value)
                    self._config_supported[key] = supported
                    row.set_sensitive(supported and connected_now and not self.busy)
                    if supported:
                        row.set_subtitle(self._config_subtitle(key))
                        row.set_active(int(value[:2], 16) != 0)
                    else:
                        row.set_subtitle(t("Not supported by this device") if connected_now else self._config_subtitle(key))
                        row.set_active(False)
            else:
                for key, (row, _config_id) in self.config_switches.items():
                    self._config_supported[key] = False
                    row.set_sensitive(False)
                    row.set_subtitle(t("Not supported by this device") if connected_now else self._config_subtitle(key))
                    row.set_active(False)
            if low_latency is not None:
                self.low_latency = low_latency
                self.low_latency_row.set_active(low_latency)
            self._update_anc_level_control(state)
            self._update_spatial_dialog(state)
            self._update_gesture_dialog(state)
            self.channel_row.set_subtitle(str(self.channel or "--"))
            if self.tray is not None:
                self.tray.update_details(battery_summary, anc, low_latency)
            self._check_low_battery(battery_summary)
        finally:
            self.syncing = False

    def _check_low_battery(self, battery_summary: dict[str, tuple[int, bool] | None]) -> None:
        if not self.settings.low_battery_notify:
            self._low_notified.clear()
            return
        threshold = self.settings.low_battery_threshold
        application = self.get_application()
        for key in ("left", "right", "case"):
            reading = battery_summary.get(key)
            if reading is None:
                self._low_notified.discard(key)
                continue
            level, charging = reading
            if charging or level > threshold:
                self._low_notified.discard(key)
                continue
            if key in self._low_notified:
                continue
            self._low_notified.add(key)
            if application is None:
                continue
            notification = Gio.Notification.new(t("Low battery"))
            notification.set_body(
                t("{name} battery is at {level}%.", name=t(BATTERY_NAMES[key]), level=int(level))
            )
            notification.set_icon(Gio.ThemedIcon.new("battery-caution-symbolic"))
            application.send_notification(f"mibuds-low-battery-{key}", notification)

    def _restore_anc_button(self) -> None:
        run_info = self.last_state.get("run_info", {}) if isinstance(self.last_state, dict) else {}
        mode = run_info.get("anc_mode", 0) if isinstance(run_info, dict) else 0
        self.syncing = True
        try:
            self.anc_buttons[int(mode)].set_active(True)
            self.mini_anc_buttons[int(mode)].set_active(True)
        finally:
            self.syncing = False

    def _set_connected(self, connected: bool) -> None:
        control_sensitive = connected and not self.busy
        self.header_status.set_label(t("Connected") if connected else t("Disconnected"))
        self.header_status.remove_css_class("status-connected")
        self.header_status.remove_css_class("status-disconnected")
        self.header_status.add_css_class("status-connected" if connected else "status-disconnected")
        self.connection_status_row.set_subtitle(t("RCSP session connected") if connected else t("Select an earbud and connect."))
        if self.retry_pending and not connected:
            self.connect_button.set_label(t("Stop retry"))
        else:
            self.connect_button.set_label(t("Disconnect") if connected else t("Connect"))
        for button in self.anc_buttons.values():
            button.set_sensitive(control_sensitive)
        for button in self.mini_anc_buttons.values():
            button.set_sensitive(control_sensitive)
        self.low_latency_row.set_sensitive(control_sensitive)
        for key, (row, _config_id) in self.config_switches.items():
            row.set_sensitive(control_sensitive and self._config_supported.get(key, False))
        if self.spatial_row is not None:
            self.spatial_row.set_sensitive(control_sensitive and self._spatial_supported)
        self.mini_disconnect.set_sensitive(connected and not self.busy)
        self.mini_title.set_label(self.device.name if self.device and connected else t("Xiaomi earbuds"))
        self.mini_status.set_label(t("Connected") if connected else (t("Waiting for reconnect") if self.retry_pending else t("Disconnected")))
        if self.tray is not None:
            title = self.device.name if self.device and connected else t("MiBuds Controller")
            text = t("RCSP connected") if connected else (t("Waiting for reconnect") if self.retry_pending else t("Disconnected"))
            self.tray.update(title, text, connected)
        self._update_anc_level_control(self.last_state)
        self._update_find_controls()
        self._update_gesture_dialog(self.last_state)

    def _schedule_polling(self) -> None:
        if self._poll_timer_id:
            GLib.source_remove(self._poll_timer_id)
            self._poll_timer_id = 0
        interval = int(self.settings.data.get("refresh_interval", 0))
        if interval > 0:
            self._poll_timer_id = GLib.timeout_add_seconds(interval, self._poll_tick)

    def _start_bluez_watchdog(self) -> None:
        if self._bluez_watchdog_timer_id:
            return
        self._bluez_watchdog_timer_id = GLib.timeout_add_seconds(
            BLUEZ_WATCHDOG_INTERVAL_SECONDS, self._bluez_watchdog_tick
        )

    def _bluez_watchdog_tick(self) -> bool:
        if self.closing:
            self._bluez_watchdog_timer_id = 0
            return False
        if (
            self.demo
            or self.client is None
            or self.device is None
            or self._bluez_watchdog_checking
        ):
            return True
        client = self.client
        address = self.device.address
        self._bluez_watchdog_checking = True

        def target() -> None:
            connected: bool | None
            try:
                connected = self._bluez_watchdog_query(address)
            except BaseException as exc:
                self._log_from_worker(f"BLUEZ watchdog: query failed: {exc}")
                connected = None
            GLib.idle_add(self._bluez_watchdog_done, client, connected)

        threading.Thread(target=target, name="mibuds-bluez-watchdog", daemon=True).start()
        return True

    @staticmethod
    def _bluez_watchdog_query(address: str) -> bool:
        return BlueZ().is_connected(address)

    def _bluez_watchdog_done(self, client: object, connected: bool | None) -> bool:
        self._bluez_watchdog_checking = False
        if self.closing or self.client is not client:
            return False
        if connected is None:
            self._append_log("BLUEZ watchdog: query failed; keeping current state")
            return False
        if connected:
            if self._bluez_disconnect_count:
                self._append_log(
                    f"BLUEZ watchdog: connected again; clearing count (was {self._bluez_disconnect_count}/2)"
                )
                self._bluez_disconnect_count = 0
            return False
        self._bluez_disconnect_count += 1
        self._append_log(
            f"BLUEZ watchdog: disconnected ({self._bluez_disconnect_count}/2)"
        )
        if self._bluez_disconnect_count >= BLUEZ_WATCHDOG_FAILURE_THRESHOLD:
            self._bluez_disconnect_count = 0
            self._on_session_disconnected(t("Bluetooth disconnected"))
        return False

    def _poll_tick(self) -> bool:
        if self.closing:
            self._poll_timer_id = 0
            return False
        self._start_state_poll(timeout=POLL_TIMEOUT_SECONDS)
        return True

    def _start_state_poll(self, timeout: float | None = None) -> bool:
        if self.busy or self._polling or self.client is None or self.closing:
            return False
        client = self.client
        self._polling = True

        def target() -> None:
            state: dict[str, object] | None = None
            try:
                with self._io_lock:
                    state = client.read_state(timeout=timeout)
            except BaseException:
                state = None
            GLib.idle_add(self._poll_done, client, state)

        threading.Thread(target=target, name="mibuds-poll", daemon=True).start()
        return True

    def _poll_done(self, client: object, state: dict[str, object] | None) -> bool:
        self._polling = False
        if state is None or self.closing or self.client is not client:
            return False
        answered = (
            "device_info" in state
            or "run_info" in state
            or bool(state.get("configs"))
        )
        if answered:
            self._empty_poll_count = 0
            if not self.busy:
                self._apply_state(state)
            return False
        # Nothing at all answered this poll. That alone is not proof of a
        # dead session: the earbuds can skip a round while busy (ANC
        # switch, playback) even though system Bluetooth and audio are
        # fine. Keep the last known readings and only go offline after
        # consecutive fully unanswered polls; the BlueZ watchdog and the
        # reader thread report a real transport loss separately.
        self._empty_poll_count += 1
        self._append_log(
            f"POLL no response ({self._empty_poll_count}/2); keeping last known state"
        )
        if self._empty_poll_count >= 2:
            self._empty_poll_count = 0
            self._on_session_disconnected(t("Earbuds stopped responding"))
        return False

    # ControlProvider interface (used by the local HTTP API)
    def status(self) -> dict[str, object]:
        state = self.last_state if isinstance(self.last_state, dict) else {}
        info = state.get("device_info") if isinstance(state.get("device_info"), dict) else {}
        batteries = info.get("battery") if isinstance(info, dict) else {}
        battery: dict[str, list[object] | None] = {"left": None, "right": None, "case": None}
        if isinstance(batteries, dict):
            for key in battery:
                reading = batteries.get(key)
                if isinstance(reading, (list, tuple)) and reading:
                    battery[key] = [int(reading[0]), bool(reading[1]) if len(reading) > 1 else False]
        run_info = state.get("run_info") if isinstance(state.get("run_info"), dict) else {}
        anc = run_info.get("anc_mode") if isinstance(run_info, dict) else None
        configs: dict[str, str] = {}
        raw_configs = state.get("configs")
        if isinstance(raw_configs, dict):
            for key, entry in raw_configs.items():
                if isinstance(entry, dict):
                    configs[str(key)] = str(entry.get("value", ""))
        device: dict[str, str] = {}
        if self.device is not None:
            device = {"name": self.device.name, "address": self.device.address}
        errors = state.get("errors") if isinstance(state.get("errors"), list) else []
        return {
            "connected": self.client is not None,
            "busy": self.busy,
            "retrying": self.retry_pending,
            "device": device,
            "battery": battery,
            "anc_mode": int(anc) if isinstance(anc, int) else None,
            "low_latency": self.low_latency if self.client is not None else None,
            "configs": configs,
            "errors": list(errors),
        }

    def dispatch(self, action: str, params: dict[str, object]) -> tuple[bool, str | None]:
        if self.closing:
            return False, "Application is closing"
        if action in ("show", "mini"):
            GLib.idle_add(self._apply_external_action, action, params)
            return True, None
        if action == "reconnect":
            if self.demo:
                return False, "Demo mode is active"
            GLib.idle_add(self._apply_external_action, action, params)
            return True, None
        if self.client is None:
            return False, "Not connected"
        if self.busy:
            return False, "Busy"
        if action in ("disconnect", "refresh"):
            GLib.idle_add(self._apply_external_action, action, params)
            return True, None
        if action == "anc":
            mode = params.get("mode")
            if not isinstance(mode, int) or mode not in (0, 1, 2):
                return False, "Invalid ANC mode"
            GLib.idle_add(self._apply_external_action, action, params)
            return True, None
        if action == "noise_level":
            level = params.get("level")
            if isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= ANC_LEVEL_COUNT:
                return False, "Invalid ANC level"
            if not self._anc_level_supported:
                return False, "Not supported by this device"
            GLib.idle_add(self._apply_external_action, action, params)
            return True, None
        if action == "low_latency":
            if not isinstance(params.get("enabled"), bool):
                return False, "Invalid enabled flag"
            GLib.idle_add(self._apply_external_action, action, params)
            return True, None
        if action == "config":
            if not isinstance(params.get("id"), int) or not isinstance(params.get("value"), str):
                return False, "Invalid config request"
            GLib.idle_add(self._apply_external_action, action, params)
            return True, None
        return False, "Unknown action"

    def _apply_external_action(self, action: str, params: dict[str, object]) -> bool:
        if self.closing:
            return False
        if action == "show":
            self.show_main()
        elif action == "mini":
            self.toggle_mini()
        elif action == "reconnect":
            self.reconnect()
        elif action == "disconnect":
            if self.client is not None and not self.busy:
                self._on_connect_clicked(None)
        elif action == "refresh":
            self._start_state_poll()
        elif action == "anc":
            mode = int(params.get("mode", 0))
            if self.client is not None and not self.busy:
                self._on_anc_clicked(mode)
        elif action == "noise_level":
            level = params.get("level")
            if (
                isinstance(level, int)
                and not isinstance(level, bool)
                and 1 <= level <= ANC_LEVEL_COUNT
                and self.client is not None
                and not self.busy
                and self._anc_level_supported
            ):
                self._run_worker(
                    t("Setting noise cancelling level"),
                    lambda: self._write_anc_level(level - 1),
                    self._apply_state,
                    self._on_write_failed,
                )
        elif action == "low_latency":
            desired = bool(params.get("enabled"))
            if self.client is not None and not self.busy:
                if self.low_latency_row.get_active() == desired:
                    self._on_low_latency_changed(self.low_latency_row, None)
                else:
                    self.low_latency_row.set_active(desired)
        elif action == "config":
            config_id = int(params.get("id", 0))
            value_hex = str(params.get("value", ""))
            if self.client is None or self.busy:
                return False
            key = f"0x{config_id:02X}"
            if key == "0x1D" and value_hex in ("00", "01") and self._spatial_supported:
                enabled = value_hex == "01"
                self._run_worker(
                    t("Updating {name}", name=t("Spatial audio")),
                    lambda: self._write_spatial_bitmap(enabled=enabled),
                    self._apply_state,
                    self._on_write_failed,
                )
            elif key == "0x2F" and value_hex in ("00", "01"):
                desired = value_hex == "01"
                if self.low_latency_row.get_active() == desired:
                    self._on_low_latency_changed(self.low_latency_row, None)
                else:
                    self.low_latency_row.set_active(desired)
            elif key in self.config_switches and value_hex in ("00", "01"):
                row, _config_id = self.config_switches[key]
                desired = value_hex == "01"
                if row.get_active() == desired:
                    self._on_config_switch_changed(row, None, key, config_id)
                else:
                    row.set_active(desired)
            else:
                self._run_worker(
                    t("Updating {name}", name=key),
                    lambda: self._write_config_value(config_id, value_hex),
                    self._apply_state,
                    self._on_write_failed,
                )
        return False

    def _write_config_value(self, config_id: int, value_hex: str) -> dict[str, object]:
        return self._write_config(config_id, bytes.fromhex(value_hex))

    def _restore_control_sensitivity(self) -> None:
        """Re-derive every control's sensitivity from the live state.

        Called whenever a worker finishes, succeeds or fails, so a
        failed background task can never leave earbud controls greyed
        out while the session is actually healthy.
        """
        if self.busy:
            return
        self.refresh_button.set_sensitive(not self.demo)
        self.connect_button.set_sensitive(not self.demo)
        self.device_dropdown.set_sensitive(not self.demo and self.client is None)
        self._set_connected(self.client is not None)
        if self.client is not None and self.last_state:
            # _apply_state also re-derives config/spatial sensitivity,
            # which _set_connected alone does not fully cover.
            self._apply_state(self.last_state)

    def _run_worker(
        self,
        description: str,
        work: Callable[[], object],
        on_success: Callable[[object], None],
        on_failure: Callable[[BaseException], None] | None = None,
        lock_controls: bool = True,
    ) -> None:
        if lock_controls:
            if self.busy:
                return
            self.busy = True
            self.refresh_button.set_sensitive(False)
            self.connect_button.set_sensitive(False)
            self.device_dropdown.set_sensitive(False)
            self._set_connected(self.client is not None)
        self._append_log(description)

        def target() -> None:
            result = None
            error: BaseException | None = None
            try:
                if lock_controls:
                    with self._io_lock:
                        result = work()
                else:
                    result = work()
            except BaseException as exc:
                error = exc
            GLib.idle_add(
                self._worker_done, description, result, error,
                on_success, on_failure, lock_controls,
            )

        threading.Thread(target=target, name="mibuds-gui-worker", daemon=True).start()

    def _worker_done(
        self,
        description: str,
        result: object,
        error: BaseException | None,
        on_success: Callable[[object], None],
        on_failure: Callable[[BaseException], None] | None,
        lock_controls: bool = True,
    ) -> bool:
        if lock_controls:
            self.busy = False
            self._restore_control_sensitivity()
        try:
            if self._session_lost and self.client is None:
                # The session died while this worker was running; its
                # result is stale. _schedule_reconnect() was skipped
                # earlier because the worker was busy, so start it now
                # that busy is released.
                self._session_lost = False
                if error is None and isinstance(result, tuple) and len(result) == 4:
                    # A discarded connect result still owns a live
                    # RFCOMM session; close it or the earbuds keep
                    # refusing the next connect with EBUSY.
                    stale_client = result[2]
                    close = getattr(stale_client, "close", None)
                    if callable(close):
                        close()
                if error is not None:
                    self._append_log(f"ERROR {description}: {error}")
                self._schedule_reconnect(t("Earbuds stopped responding"))
                return False
            self._session_lost = False
            if error is not None:
                message = str(error) or error.__class__.__name__
                self._show_banner(t("{description} failed: {message}", description=description, message=message))
                self._append_log(f"ERROR {description}: {message}")
                if on_failure is not None:
                    on_failure(error)
            else:
                try:
                    on_success(result)
                except Exception as exc:
                    self._show_banner(t("Failed to update the interface: {exc}", exc=exc))
            return False
        finally:
            # Whatever the callbacks did (including raising, or
            # applying a partial state), sensitivity must end up
            # matching the live connection state -- unless a callback
            # already started the next locking worker.
            if lock_controls:
                self._restore_control_sensitivity()

    def _show_banner(self, message: str) -> None:
        self.banner.set_title(message)
        self.banner.set_revealed(bool(message))

    def _log_from_worker(self, message: str) -> None:
        GLib.idle_add(self._append_log, message)

    def _append_log(self, message: str) -> bool:
        end = self.log_buffer.get_end_iter()
        self.log_buffer.insert(end, message + "\n")
        self._log_lines += 1
        if self._log_lines > 2000:
            start = self.log_buffer.get_start_iter()
            remove_end = self.log_buffer.get_iter_at_line_offset(self._log_lines - 2000, 0)
            self.log_buffer.delete(start, remove_end)
            self._log_lines = 2000
        return False

    def _clear_log(self) -> None:
        self.log_buffer.set_text("")
        self._log_lines = 0

    def shutdown_session(self) -> None:
        self.closing = True
        self._cancel_retry()
        self._cancel_anc_level_timer()
        self._reset_find_state()
        if self._poll_timer_id:
            GLib.source_remove(self._poll_timer_id)
            self._poll_timer_id = 0
        if self._bluez_watchdog_timer_id:
            GLib.source_remove(self._bluez_watchdog_timer_id)
            self._bluez_watchdog_timer_id = 0
        self._stop_http_server()
        if self.client is not None:
            self.client.close()
            self.client = None
        if self.tray is not None:
            self.tray.close()
            self.tray = None


class MiBudsApplication(Adw.Application):
    def __init__(self, demo: bool = False, start_minimized: bool = False) -> None:
        super().__init__(application_id="org.mibudsprobe.Controller")
        self.demo = demo
        self.start_minimized = start_minimized

    def do_activate(self) -> None:
        window = self.get_active_window()
        if window is None:
            window = ControllerWindow(demo=self.demo, start_minimized=self.start_minimized)
            window.set_application(self)
            window.connect("close-request", self._on_close)
        if not self.start_minimized or window.tray is None:
            window.present()

    def _on_close(self, window: ControllerWindow) -> bool:
        if window.minimize_on_close():
            return True
        window.shutdown_session()
        return False


def run_gui(demo: bool = False, start_minimized: bool = False) -> int:
    app = MiBudsApplication(demo=demo, start_minimized=start_minimized)
    return app.run([])

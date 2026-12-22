from __future__ import annotations

import importlib.util
import os
import tempfile
import time
import unittest
from unittest.mock import patch


@unittest.skipUnless(
    os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"),
    "GTK tests require a graphical display",
)
@unittest.skipUnless(importlib.util.find_spec("gi") is not None, "PyGObject is required")
class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, GLib
        cls.Adw = Adw
        cls.GLib = GLib
        Adw.init()

    def setUp(self) -> None:
        from mibuds_probe.gui import ControllerWindow
        from mibuds_probe.settings import Settings
        self.temporary = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_CONFIG_HOME": self.temporary.name})
        self.environment.start()
        self.window = ControllerWindow(demo=True, settings_store=Settings())

    def tearDown(self) -> None:
        from mibuds_probe.i18n import set_language
        set_language("en")
        self.window.shutdown_session()
        self.window.destroy()
        self.environment.stop()
        self.temporary.cleanup()

    def _wait_idle(self) -> None:
        deadline = time.monotonic() + 3
        context = self.GLib.MainContext.default()
        while self.window.busy and time.monotonic() < deadline:
            while context.pending():
                context.iteration(False)
            time.sleep(0.01)
        self.assertFalse(self.window.busy)

    def _wait_for(self, predicate, timeout: float = 3.0) -> None:
        deadline = time.monotonic() + timeout
        context = self.GLib.MainContext.default()
        while time.monotonic() < deadline and not predicate():
            while context.pending():
                context.iteration(False)
            time.sleep(0.01)
        self.assertTrue(predicate())

    def test_demo_state_populates_widgets(self) -> None:
        self.assertEqual(self.window.header_status.get_label(), "Connected")
        self.assertEqual(self.window.battery_widgets["left"][0].get_label(), "86%")
        self.assertFalse(self.window.low_latency_row.get_active())

    def test_anc_control_updates_demo_and_ui(self) -> None:
        from mibuds_probe.protocol import RcspAncModes
        self.window._on_anc_clicked(int(RcspAncModes.NOISE_CANCELLING))
        self._wait_idle()
        self.assertEqual(self.window.last_state["run_info"]["anc_mode"], 1)
        self.assertTrue(self.window.anc_buttons[1].get_active())
        self.assertTrue(self.window.mini_anc_buttons[1].get_active())
        self.assertEqual(self.window.mini_battery_labels["left"].get_label(), "86%")
        # Targeted read-back must not drop previously known configs, and
        # every control must be clickable again once the worker finishes.
        self.assertEqual(self.window.last_state["configs"]["0x25"]["value"], "00")
        for button in self.window.anc_buttons.values():
            self.assertTrue(button.get_sensitive())
        self.assertTrue(self.window.low_latency_row.get_sensitive())
        self.assertTrue(self.window.config_switches["0x25"][0].get_sensitive())
        self.assertTrue(self.window.spatial_row.get_sensitive())

    def test_partial_state_keeps_battery_and_configs(self) -> None:
        # A refresh where some requests timed out must not blank battery
        # readings or mark previously supported configs unsupported.
        self.window._apply_state({
            "errors": ["GET_CONFIG 0x25: timed out"],
            "device_info": {"battery": {"left": None, "right": None, "case": None}},
            "run_info": {"anc_mode": 1},
            "configs": {},
        })
        self.assertEqual(self.window.battery_widgets["left"][0].get_label(), "86%")
        self.assertEqual(self.window.last_state["configs"]["0x25"]["value"], "00")
        self.assertTrue(self.window.config_switches["0x25"][0].get_sensitive())

    def test_single_empty_poll_keeps_session_and_battery(self) -> None:
        # One fully unanswered poll must not declare the session dead:
        # the earbuds can skip a round while busy even though system
        # Bluetooth and audio are fine.
        self.window._poll_done(self.window.client, {"errors": ["GET_DEVICE_INFO: timed out"], "configs": {}})
        self.assertIsNotNone(self.window.client)
        self.assertEqual(self.window.battery_widgets["left"][0].get_label(), "86%")
        for button in self.window.anc_buttons.values():
            self.assertTrue(button.get_sensitive())

    def test_poll_with_configs_answered_keeps_session(self) -> None:
        # device_info/run_info missing but configs answered is not a dead
        # session, and it resets the empty-poll counter.
        self.window._empty_poll_count = 2
        self.window._poll_done(self.window.client, {
            "errors": ["GET_DEVICE_INFO: timed out", "GET_RUN_INFO: timed out"],
            "configs": {"0x25": {"reported_id": 0x25, "value": "01"}},
        })
        self.assertIsNotNone(self.window.client)
        self.assertEqual(self.window._empty_poll_count, 0)
        self.assertEqual(self.window.battery_widgets["left"][0].get_label(), "86%")

    def test_three_empty_polls_go_offline(self) -> None:
        for _ in range(3):
            self.window._poll_done(self.window.client, {"errors": ["GET_DEVICE_INFO: timed out"], "configs": {}})
        self.assertIsNone(self.window.client)
        self.assertEqual(self.window.battery_widgets["left"][0].get_label(), "--")
        for button in self.window.anc_buttons.values():
            self.assertFalse(button.get_sensitive())

    def test_write_readback_failure_keeps_session(self) -> None:
        # A timed-out ANC read-back reflects the requested mode and keeps
        # the session (and battery readings) instead of going offline.
        from mibuds_probe.client import ProtocolTimeout

        def fail(timeout=None):
            raise ProtocolTimeout("timed out")

        self.window.client.read_run_info = fail
        state = self.window._write_anc(1)
        self.assertEqual(state["run_info"]["anc_mode"], 1)
        self.assertIsNotNone(self.window.client)
        self.window._on_write_failed(ProtocolTimeout("timed out"))
        self.assertIsNotNone(self.window.client)
        self.assertEqual(self.window.battery_widgets["left"][0].get_label(), "86%")

    def test_low_latency_round_trip(self) -> None:
        self.window.low_latency_row.set_active(True)
        self._wait_idle()
        self.assertTrue(self.window.low_latency)
        self.assertEqual(self.window.last_state["configs"]["0x2F"]["value"], "01")
        self.window.low_latency_row.set_active(False)
        self._wait_idle()
        self.assertFalse(self.window.low_latency)
        self.assertEqual(self.window.last_state["configs"]["0x2F"]["value"], "00")

    def test_audio_page_shows_demo_codec(self) -> None:
        self.assertEqual(self.window.codec_row.get_subtitle(), "AAC")
        self.assertEqual(self.window.profile_row.get_subtitle(), "a2dp-sink")
        self.assertIn("48.0 kHz", self.window.sample_rate_row.get_subtitle())
        self.assertFalse(self.window.audio_diag_row.get_visible())

    def test_audio_diagnostics_visible_on_probe_failure(self) -> None:
        from mibuds_probe.audio import AudioProbe
        self.window._apply_audio_info((
            AudioProbe(None, "pw-dump is not installed; pactl is not installed"),
            False,
        ))
        self.assertEqual(self.window.codec_row.get_subtitle(), "No Bluetooth audio output detected")
        self.assertTrue(self.window.audio_diag_row.get_visible())
        self.assertIn("pw-dump is not installed", self.window.audio_diag_row.get_subtitle())

    def test_worker_failure_restores_control_sensitivity(self) -> None:
        # A failed background task (e.g. the old in-process Flatpak
        # install timing out) must not leave earbud controls greyed
        # out while the session is healthy.
        def fail() -> None:
            raise RuntimeError("network unreachable")

        self.window._run_worker("Background task", fail, lambda _result: None)
        self._wait_idle()
        self.assertFalse(self.window.busy)
        for button in self.window.anc_buttons.values():
            self.assertTrue(button.get_sensitive())
        self.assertTrue(self.window.low_latency_row.get_sensitive())
        self.assertTrue(self.window.config_switches["0x25"][0].get_sensitive())
        self.assertTrue(self.window.spatial_row.get_sensitive())
        self.assertIsNotNone(self.window.client)

    def test_easyeffects_button_opens_flathub_when_not_installed(self) -> None:
        from mibuds_probe.audio import AudioProbe
        self.window._apply_audio_info((AudioProbe(None), False))
        self.assertEqual(self.window.easy_button.get_label(), "Get EasyEffects on Flathub")
        with (
            patch("mibuds_probe.gui.easyeffects_installed", return_value=False),
            patch("mibuds_probe.gui.open_easyeffects_flathub_page", return_value=True) as open_page,
            patch("mibuds_probe.gui.launch_easyeffects") as launch,
        ):
            self.window._on_easyeffects_clicked(None)
        open_page.assert_called_once_with()
        launch.assert_not_called()
        # Opening the browser must not lock the earbud controls.
        self.assertFalse(self.window.busy)
        for button in self.window.anc_buttons.values():
            self.assertTrue(button.get_sensitive())

    def test_easyeffects_button_launches_when_installed(self) -> None:
        from mibuds_probe.audio import AudioProbe
        self.window._apply_audio_info((AudioProbe(None), True))
        self.assertEqual(self.window.easy_button.get_label(), "Launch EasyEffects")
        with (
            patch("mibuds_probe.gui.easyeffects_installed", return_value=True),
            patch("mibuds_probe.gui.launch_easyeffects", return_value=True) as launch,
            patch("mibuds_probe.gui.open_easyeffects_flathub_page") as open_page,
        ):
            self.window._on_easyeffects_clicked(None)
        launch.assert_called_once_with()
        open_page.assert_not_called()

    def test_retry_state_can_be_cancelled(self) -> None:
        from mibuds_probe.bluez import Device
        self.window.demo = False
        self.window.device = Device("/demo", "24:B2:31:96:68:50", "REDMI Buds 8 Pro", False, True, True, ())
        self.window.settings.data["auto_reconnect"] = True
        self.window._schedule_reconnect("test disconnect")
        self.assertTrue(self.window.retry_pending)
        self.assertEqual(self.window.connect_button.get_label(), "Stop retry")
        self.window._cancel_retry()
        self.assertFalse(self.window.retry_pending)

    def test_minimize_to_tray(self) -> None:
        if self.window.tray is None:
            self.skipTest("System tray unavailable")
        self.window.settings.data["minimize_to_tray"] = True
        self.window.present()
        self.assertTrue(self.window.get_visible())
        self.assertTrue(self.window.minimize_on_close())
        self.assertFalse(self.window.get_visible())
        self.window.show_main()
        self.assertTrue(self.window.get_visible())

    def test_minimize_button_ignores_setting(self) -> None:
        if self.window.tray is None:
            self.skipTest("System tray unavailable")
        self.window.settings.data["minimize_to_tray"] = False
        self.window.present()
        self.window._on_minimize_clicked(None)
        self.assertFalse(self.window.get_visible())
        self.assertFalse(self.window.minimize_on_close())
        self.window.show_main()
        self.assertTrue(self.window.get_visible())

    def test_mini_panel_close_button(self) -> None:
        self.window.toggle_mini()
        self.assertTrue(self.window.mini_window.get_visible())
        self.window.mini_close.emit("clicked")
        self.assertFalse(self.window.mini_window.get_visible())

    def test_mini_panel_main_button_closes_panel(self) -> None:
        self.window.toggle_mini()
        self.assertTrue(self.window.mini_window.get_visible())
        self.window.mini_main.emit("clicked")
        self.assertFalse(self.window.mini_window.get_visible())
        self.assertTrue(self.window.get_visible())

    def test_page_navigation(self) -> None:
        self.window.stack.set_visible_child_name("sound")
        self.assertEqual(self.window.stack.get_visible_child_name(), "sound")
        self.window.stack.set_visible_child_name("log")
        self.assertEqual(self.window.stack.get_visible_child_name(), "log")

    def test_device_controls_round_trip(self) -> None:
        self.assertNotIn("0x66", self.window.config_switches)
        row = self.window.config_switches["0x25"][0]
        self.assertTrue(row.get_sensitive())
        row.set_active(True)
        self._wait_idle()
        self.assertEqual(self.window.last_state["configs"]["0x25"]["value"], "01")
        self.assertTrue(row.get_active())
        row.set_active(False)
        self._wait_idle()
        self.assertEqual(self.window.last_state["configs"]["0x25"]["value"], "00")

    def test_anc_level_slider_tracks_mode_and_adaptive(self) -> None:
        from mibuds_probe.protocol import RcspAncModes
        scale = self.window.anc_level_scale
        self.assertIsNotNone(scale)
        self.assertFalse(scale.get_sensitive())
        self.assertEqual(self.window.anc_level_row.get_subtitle(), "Available in Noise cancelling mode")

        self.window._on_anc_clicked(int(RcspAncModes.NOISE_CANCELLING))
        self._wait_idle()
        self.assertTrue(scale.get_sensitive())
        self.assertEqual(scale.get_value(), 1.0)

        scale.set_value(10)
        self._wait_for(lambda: (
            not self.window.busy
            and self.window.last_state.get("configs", {}).get("0x0B", {}).get("value") == "0109"
        ))
        self.assertEqual(self.window.last_state["configs"]["0x0B"]["value"], "0109")
        self.assertEqual(scale.get_value(), 10.0)

        adaptive_row = self.window.config_switches["0x25"][0]
        adaptive_row.set_active(True)
        self._wait_idle()
        self.assertFalse(scale.get_sensitive())
        self.assertEqual(
            self.window.anc_level_row.get_subtitle(),
            "Turn off Adaptive ANC to adjust the level manually",
        )
        self.assertEqual(self.window.last_state["configs"]["0x0B"]["value"], "0109")

        adaptive_row.set_active(False)
        self._wait_idle()
        self.assertTrue(scale.get_sensitive())

    def test_anc_level_write_disables_adaptive(self) -> None:
        adaptive_row = self.window.config_switches["0x25"][0]
        adaptive_row.set_active(True)
        self._wait_idle()
        self.assertEqual(self.window.last_state["configs"]["0x25"]["value"], "01")
        self.assertFalse(self.window.anc_level_scale.get_sensitive())
        self.window._apply_external_action("noise_level", {"level": 7})
        self._wait_idle()
        self.assertEqual(self.window.last_state["configs"]["0x25"]["value"], "00")
        self.assertEqual(self.window.last_state["configs"]["0x0B"]["value"], "0106")
        self.assertEqual(self.window.last_state["run_info"]["anc_mode"], 1)
        self.assertTrue(self.window.anc_level_scale.get_sensitive())

    def test_anc_level_slider_unsupported_model(self) -> None:
        self.window._apply_state({
            "device_info": {"vid": "0x1234", "pid": "0x5678"},
        })
        self.assertFalse(self.window.anc_level_scale.get_sensitive())
        self.assertEqual(self.window.anc_level_row.get_subtitle(), "Not supported by this device")

    def test_spatial_audio_dialog_controls(self) -> None:
        self.window._open_spatial_dialog()
        self.assertIsNotNone(self.window.spatial_dialog)
        self.assertTrue(self.window.spatial_row.get_sensitive())
        self.window.spatial_switch.set_active(True)
        self._wait_idle()
        self.assertEqual(self.window.last_state["configs"]["0x1E"]["value"], "03")
        self.assertTrue(self.window.spatial_switch.get_active())
        self.assertTrue(self.window.spatial_head_row.get_sensitive())
        self.assertTrue(self.window.spatial_surround_row.get_sensitive())

        self.window.spatial_head_row.set_active(True)
        self._wait_idle()
        self.assertEqual(self.window.last_state["configs"]["0x1E"]["value"], "0b")
        self.assertTrue(self.window.spatial_head_row.get_active())
        self.window.spatial_surround_row.set_active(True)
        self._wait_idle()
        self.assertEqual(self.window.last_state["configs"]["0x1E"]["value"], "1b")
        self.assertTrue(self.window.spatial_surround_row.get_active())

        self.window.spatial_scene_row.set_selected(2)
        self._wait_idle()
        self.assertEqual(self.window.last_state["configs"]["0x36"]["value"], "0102")
        self.window.spatial_audio_mode_row.set_selected(1)
        self._wait_idle()
        self.assertEqual(self.window.last_state["configs"]["0x68"]["value"], "01")
        self.assertFalse(self.window.spatial_scene_row.get_sensitive())

        self.window.spatial_switch.set_active(False)
        self._wait_idle()
        self.assertEqual(self.window.last_state["configs"]["0x1E"]["value"], "00")
        self.assertFalse(self.window.spatial_switch.get_active())
        self.assertFalse(self.window.spatial_head_row.get_sensitive())
        self.assertFalse(self.window.spatial_surround_row.get_sensitive())

    def test_anc_updates_tray_icon(self) -> None:
        if self.window.tray is None:
            self.skipTest("System tray unavailable")
        from mibuds_probe.protocol import RcspAncModes
        # Dynamic battery icon is active by default: IconName is cleared so
        # hosts render IconPixmap instead of the static themed icon.
        self.assertEqual(self.window.tray._properties["IconName"].unpack(), "")
        self.assertTrue(self.window.tray._properties["IconPixmap"].unpack())
        self.assertEqual(self.window.tray._properties["XAyatanaLabel"].unpack(), "86/84/65")
        self.window.tray.set_show_battery(False)
        self.assertEqual(self.window.tray._properties["IconName"].unpack(), "mibuds-off-symbolic")
        self.assertEqual(self.window.tray._properties["IconPixmap"].unpack(), [])
        self.window._on_anc_clicked(int(RcspAncModes.NOISE_CANCELLING))
        self._wait_idle()
        self.assertEqual(self.window.tray._properties["IconName"].unpack(), "mibuds-anc-symbolic")

    def test_language_setting_persisted(self) -> None:
        from mibuds_probe.settings import Settings
        self.window.language_row.set_selected(1)
        self.assertEqual(self.window.settings.data["language"], "zh_CN")
        self.assertEqual(Settings().language, "zh_CN")

    def test_state_poll_refreshes_state(self) -> None:
        self.window.client.set_anc_mode(2)
        self.assertTrue(self.window._start_state_poll())
        deadline = time.monotonic() + 3
        context = self.GLib.MainContext.default()
        while time.monotonic() < deadline and self.window.last_state.get("run_info", {}).get("anc_mode") != 2:
            while context.pending():
                context.iteration(False)
            time.sleep(0.01)
        self.assertEqual(self.window.last_state["run_info"]["anc_mode"], 2)
        self.assertTrue(self.window.anc_buttons[2].get_active())

    def test_low_battery_notification_sent_once(self) -> None:
        class FakeApplication:
            def __init__(self) -> None:
                self.sent: list[tuple[str, object]] = []

            def send_notification(self, ident: str, notification: object) -> None:
                self.sent.append((ident, notification))

        created: list[object] = []

        class FakeNotification:
            def __init__(self, title: str) -> None:
                self.title = title
                self.body = ""
                self.icon = None

            def set_body(self, body: str) -> None:
                self.body = body

            def set_icon(self, icon: object) -> None:
                self.icon = icon

        def fake_new(title: str) -> FakeNotification:
            notification = FakeNotification(title)
            created.append(notification)
            return notification

        application = FakeApplication()
        with patch.object(self.window, "get_application", return_value=application), patch(
            "mibuds_probe.gui.Gio.Notification.new", side_effect=fake_new
        ):
            self.window.settings.data["low_battery_notify"] = True
            self.window.settings.data["low_battery_threshold"] = 20
            self.window._low_notified.clear()
            battery = {"left": (15, False), "right": None, "case": (65, False)}
            self.window._check_low_battery(battery)
            self.window._check_low_battery(battery)
        self.assertEqual(len(application.sent), 1)
        self.assertEqual(application.sent[0][0], "mibuds-low-battery-left")
        self.assertEqual(created[0].title, "Low battery")
        self.assertIn("Left earbud", created[0].body)
        self.assertIn("15%", created[0].body)

    def test_http_api_end_to_end(self) -> None:
        import json
        import socket
        from urllib.request import Request, urlopen
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.window.http_port_spin.set_value(port)
        self.window.http_row.set_active(True)
        self.assertIsNotNone(self.window.http_server)
        try:
            with urlopen(f"http://127.0.0.1:{port}/status", timeout=3) as response:
                status = json.loads(response.read().decode())
            self.assertTrue(status["connected"])
            self.assertEqual(status["battery"]["left"], [86, True])
            self.assertEqual(status["anc_mode"], 0)
            request = Request(
                f"http://127.0.0.1:{port}/anc",
                data=json.dumps({"mode": 1}).encode(),
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with urlopen(request, timeout=3) as response:
                self.assertEqual(response.status, 202)
            deadline = time.monotonic() + 3
            context = self.GLib.MainContext.default()
            while time.monotonic() < deadline and (
                self.window.busy
                or self.window.last_state.get("run_info", {}).get("anc_mode") != 1
            ):
                while context.pending():
                    context.iteration(False)
                time.sleep(0.01)
            self.assertEqual(self.window.last_state["run_info"]["anc_mode"], 1)

            request = Request(
                f"http://127.0.0.1:{port}/noise_level",
                data=json.dumps({"level": 10}).encode(),
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with urlopen(request, timeout=3) as response:
                self.assertEqual(response.status, 202)
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and (
                self.window.busy
                or self.window.last_state.get("configs", {}).get("0x0B", {}).get("value") != "0109"
            ):
                while context.pending():
                    context.iteration(False)
                time.sleep(0.01)
            self.assertEqual(self.window.last_state["configs"]["0x0B"]["value"], "0109")
            self.assertEqual(self.window.last_state["run_info"]["anc_mode"], 1)
        finally:
            self.window.http_row.set_active(False)
        self.assertIsNone(self.window.http_server)


if __name__ == "__main__":
    unittest.main()

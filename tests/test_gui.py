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

    def test_two_empty_polls_go_offline(self) -> None:
        for _ in range(2):
            self.window._poll_done(self.window.client, {"errors": ["GET_DEVICE_INFO: timed out"], "configs": {}})
        self.assertIsNone(self.window.client)
        self.assertEqual(self.window.battery_widgets["left"][0].get_label(), "--")
        for button in self.window.anc_buttons.values():
            self.assertFalse(button.get_sensitive())

    def test_busy_empty_poll_still_counts(self) -> None:
        client = self.window.client
        self.window.busy = True
        self.window._poll_done(client, {"errors": ["GET_DEVICE_INFO: timed out"], "configs": {}})
        self.assertIs(self.window.client, client)
        self.assertEqual(self.window._empty_poll_count, 1)
        self.window._poll_done(client, {"errors": ["GET_DEVICE_INFO: timed out"], "configs": {}})
        self.assertIsNone(self.window.client)
        self.assertEqual(self.window._empty_poll_count, 0)

    def test_busy_answered_poll_clears_count_without_applying(self) -> None:
        client = self.window.client
        self.window._empty_poll_count = 1
        self.window.busy = True
        self.window._poll_done(client, {"run_info": {"anc_mode": 2}})
        self.assertIs(self.window.client, client)
        self.assertEqual(self.window._empty_poll_count, 0)
        self.assertEqual(self.window.last_state["run_info"]["anc_mode"], 0)

    def test_bluez_watchdog_two_disconnects_go_offline(self) -> None:
        client = self.window.client
        self.window._bluez_watchdog_done(client, False)
        self.assertIs(self.window.client, client)
        self.assertEqual(self.window._bluez_disconnect_count, 1)
        self.assertEqual(self.window.battery_widgets["left"][0].get_label(), "86%")
        self.window._bluez_watchdog_done(client, False)
        self.assertIsNone(self.window.client)
        self.assertEqual(self.window._bluez_disconnect_count, 0)
        self.assertEqual(self.window.battery_widgets["left"][0].get_label(), "--")
        for button in self.window.anc_buttons.values():
            self.assertFalse(button.get_sensitive())

    def test_bluez_watchdog_true_after_false_keeps_session(self) -> None:
        client = self.window.client
        self.window._bluez_watchdog_done(client, False)
        self.assertEqual(self.window._bluez_disconnect_count, 1)
        self.window._bluez_watchdog_done(client, True)
        self.assertIs(self.window.client, client)
        self.assertEqual(self.window._bluez_disconnect_count, 0)
        self.assertEqual(self.window.battery_widgets["left"][0].get_label(), "86%")

    def test_bluez_watchdog_query_error_does_not_go_offline(self) -> None:
        client = self.window.client
        self.window._bluez_disconnect_count = 1
        self.window._bluez_watchdog_done(client, None)
        self.assertIs(self.window.client, client)
        self.assertEqual(self.window._bluez_disconnect_count, 1)
        self.window._bluez_watchdog_done(client, None)
        self.assertIs(self.window.client, client)
        self.assertEqual(self.window._bluez_disconnect_count, 1)
        self.assertEqual(self.window.battery_widgets["left"][0].get_label(), "86%")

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

    def test_idle_disconnect_retry_success_is_not_discarded(self) -> None:
        # Regression: a disconnect noticed while idle (BlueZ watchdog)
        # left _session_lost set, so the auto-retry worker's successful
        # reconnect was discarded as stale and its client leaked, holding
        # the earbuds' single RCSP channel. Every later connect then
        # failed with Errno 16 (EBUSY) and all controls stayed grey.
        from mibuds_probe.gui import DemoSession

        self.window.demo = False
        self.window._on_session_disconnected("Bluetooth disconnected")
        self.assertIsNone(self.window.client)
        self.assertTrue(self.window.retry_pending)
        self.assertFalse(self.window._session_lost)
        self.window._cancel_retry()

        new_client = DemoSession()
        result = (self.window.device, 28, new_client, new_client.read_state())
        self.window.busy = True
        self.window._worker_done(
            "Retrying", result, None, self.window._after_connect, lambda _e: None
        )
        self.assertIs(self.window.client, new_client)
        self.assertEqual(self.window.header_status.get_label(), "Connected")
        for button in self.window.anc_buttons.values():
            self.assertTrue(button.get_sensitive())

    def test_busy_disconnect_schedules_retry_after_worker(self) -> None:
        # The other half of the same flag: when the session dies while a
        # worker is in flight, recovery must start when that worker ends.
        self.window.demo = False
        self.window.busy = True
        self.window._on_session_disconnected("Bluetooth connection lost")
        self.assertTrue(self.window._session_lost)
        self.assertFalse(self.window.retry_pending)
        self.window._worker_done(
            "Background task", None, RuntimeError("boom"),
            lambda _result: None, lambda _e: None,
        )
        self.assertFalse(self.window._session_lost)
        self.assertTrue(self.window.retry_pending)
        self.window._cancel_retry()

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

    def _walk_widgets(self, widget):
        yield widget
        child = widget.get_first_child()
        while child is not None:
            yield from self._walk_widgets(child)
            child = child.get_next_sibling()

    def _device_order_index(self, page, target) -> int:
        for index, widget in enumerate(self._walk_widgets(page)):
            if widget is target:
                return index
        return -1

    def test_gesture_entry_between_noise_and_find(self) -> None:
        self.assertIsNotNone(self.window.gesture_row)
        self.assertTrue(self.window.gesture_row.get_activatable())
        self.assertTrue(self.window.gesture_row.get_sensitive())
        page = None
        for name in ("device",):
            page = self.window.stack.get_child_by_name(name)
        self.assertIsNotNone(page)
        widgets = list(self._walk_widgets(page))
        gesture_index = next(i for i, w in enumerate(widgets) if w is self.window.gesture_row)
        noise_index = next(
            i for i, w in enumerate(widgets)
            if isinstance(w, self.Adw.ActionRow) and w.get_title() == "Noise cancelling level"
        )
        find_index = next(
            i for i, w in enumerate(widgets)
            if isinstance(w, self.Adw.ActionRow) and w.get_title() == "Ring earbuds"
        )
        self.assertLess(noise_index, gesture_index)
        self.assertLess(gesture_index, find_index)

    def test_gesture_dialog_options_match_demo_defaults(self) -> None:
        self.window._open_gesture_dialog()
        self.assertIsNotNone(self.window.gesture_dialog)
        self.assertTrue(self.window._gestures_supported)
        defaults = {
            (4, "left"): 8, (4, "right"): 8,
            (1, "left"): 1, (1, "right"): 1,
            (2, "left"): 3, (2, "right"): 3,
            (3, "left"): 6, (3, "right"): 6,
            (5, "left"): 11, (5, "right"): 11,
        }
        actions = {
            4: [8, 1, 2, 3, 4, 5, 6],
            1: [8, 1, 2, 3, 4, 5, 6],
            2: [8, 1, 2, 3, 4, 5, 6],
            3: [8, 1, 2, 3, 4, 5, 6],
            5: [11, 8],
        }
        for (gesture_type, side), expected_action in defaults.items():
            row = self.window._gesture_rows[(side, gesture_type)]
            self.assertTrue(row.get_sensitive())
            self.assertEqual(row.get_model().get_n_items(), len(actions[gesture_type]))
            self.assertEqual(row.get_selected(), actions[gesture_type].index(expected_action))

    def test_gesture_change_updates_demo_state(self) -> None:
        from mibuds_probe.protocol import parse_gesture_assignments
        self.window._open_gesture_dialog()
        row = self.window._gesture_rows[("left", 1)]
        row.set_selected(3)
        self._wait_idle()
        demo = self.window.client
        parsed = parse_gesture_assignments(
            bytes.fromhex(demo.state["configs"]["0x02"]["value"])
        )
        self.assertEqual(parsed[1], (3, 1))
        self.assertEqual(
            self.window.last_state["configs"]["0x02"]["value"],
            demo.state["configs"]["0x02"]["value"],
        )

    def test_noise_cycle_rejects_fewer_than_two_modes(self) -> None:
        from mibuds_probe.protocol import parse_noise_cycle
        self.window._open_gesture_dialog()
        demo = self.window.client
        off = self.window._noise_cycle_checks[("left", 0)]
        anc = self.window._noise_cycle_checks[("left", 1)]
        transparency = self.window._noise_cycle_checks[("left", 2)]
        self.assertFalse(off.get_active())
        self.assertTrue(anc.get_active())
        self.assertTrue(transparency.get_active())
        anc.set_active(False)
        self._wait_idle()
        self.assertTrue(anc.get_active())
        self.assertEqual(demo.state["configs"]["0x0A"]["value"], "0606")
        self.assertEqual(parse_noise_cycle(bytes.fromhex(demo.state["configs"]["0x0A"]["value"])), (6, 6))
        off.set_active(True)
        self._wait_idle()
        self.assertTrue(off.get_active())
        self.assertEqual(demo.state["configs"]["0x0A"]["value"], "0706")

    def test_gesture_entry_disabled_when_disconnected_or_unsupported(self) -> None:
        self.window._after_disconnect()
        self.assertFalse(self.window.gesture_row.get_sensitive())
        self.window._open_gesture_dialog()
        for row in self.window._gesture_rows.values():
            self.assertFalse(row.get_sensitive())
        for check in self.window._noise_cycle_checks.values():
            self.assertFalse(check.get_sensitive())

    def test_gesture_entry_unsupported_subtitle(self) -> None:
        self.window._apply_state({
            "configs": {"0x02": {"reported_id": 0x02, "value": "aa"}},
        })
        self.assertFalse(self.window.gesture_row.get_sensitive())
        self.assertEqual(self.window.gesture_row.get_subtitle(), "Not supported by this device")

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

    def test_find_controls_sensitivity_follows_connection_and_busy(self) -> None:
        self.assertEqual(set(self.window.find_buttons), {1, 2, 3})
        for button in self.window.find_buttons.values():
            self.assertTrue(button.get_sensitive())
        self.assertFalse(self.window.find_stop_button.get_sensitive())
        self.window.busy = True
        self.window._update_find_controls()
        for button in self.window.find_buttons.values():
            self.assertFalse(button.get_sensitive())
        self.assertFalse(self.window.find_stop_button.get_sensitive())
        self.window.busy = False
        self.window._after_disconnect()
        for button in self.window.find_buttons.values():
            self.assertFalse(button.get_sensitive())
        self.assertFalse(self.window.find_stop_button.get_sensitive())

    def test_demo_session_find_device(self) -> None:
        from mibuds_probe.gui import DemoSession
        demo = DemoSession()
        self.assertIsNone(demo.find_ringing_side)
        demo.set_find_device(True, 3)
        self.assertEqual(demo.find_ringing_side, 3)
        self.assertEqual(demo.state["configs"]["0x09"]["value"], "0103")
        demo.set_find_device(False, 3)
        self.assertIsNone(demo.find_ringing_side)
        self.assertEqual(demo.state["configs"]["0x09"]["value"], "0003")

    def test_find_confirmation_cancel_and_confirm(self) -> None:
        demo = self.window.client
        with patch.object(self.window, "_show_find_confirm") as confirm:
            self.window._on_find_clicked(1)
        confirm.assert_called_once_with(1)
        self.assertIsNone(demo.find_ringing_side)
        self.assertNotIn("0x09", demo.state["configs"])
        self.window._on_find_dialog_response(None, "cancel", 1)
        self.assertIsNone(demo.find_ringing_side)
        self.assertNotIn("0x09", demo.state["configs"])
        self.window._on_find_dialog_response(None, "ring", 1)
        self._wait_for(lambda: not self.window.busy and self.window._find_ringing_side == 1)
        self.assertEqual(demo.find_ringing_side, 1)
        self.assertEqual(demo.state["configs"]["0x09"]["value"], "0101")
        for button in self.window.find_buttons.values():
            self.assertFalse(button.get_sensitive())
        self.assertTrue(self.window.find_stop_button.get_sensitive())
        with patch.object(self.window, "_show_find_confirm") as confirm:
            self.window._on_find_clicked(2)
        confirm.assert_not_called()

    def test_find_auto_stop_and_manual_stop(self) -> None:
        demo = self.window.client
        self.window._on_find_dialog_response(None, "ring", 2)
        self._wait_for(lambda: not self.window.busy and self.window._find_ringing_side == 2)
        self.assertNotEqual(self.window._find_timer_id, 0)
        self.window._cancel_find_timer()
        self.window._on_find_timeout()
        self._wait_for(lambda: not self.window.busy and self.window._find_ringing_side is None)
        self.assertEqual(demo.state["configs"]["0x09"]["value"], "0002")
        self.assertIsNone(demo.find_ringing_side)
        self.assertFalse(self.window.find_stop_button.get_sensitive())
        for button in self.window.find_buttons.values():
            self.assertTrue(button.get_sensitive())

        self.window._on_find_dialog_response(None, "ring", 3)
        self._wait_for(lambda: not self.window.busy and self.window._find_ringing_side == 3)
        self.window._on_find_stop_clicked(None)
        self._wait_for(lambda: not self.window.busy and self.window._find_ringing_side is None)
        self.assertEqual(demo.state["configs"]["0x09"]["value"], "0003")
        self.assertIsNone(demo.find_ringing_side)
        self.assertFalse(self.window.find_stop_button.get_sensitive())

    def test_find_disconnect_cancels_timer_without_stop(self) -> None:
        demo = self.window.client
        self.window._on_find_dialog_response(None, "ring", 1)
        self._wait_for(lambda: not self.window.busy and self.window._find_ringing_side == 1)
        self.assertNotEqual(self.window._find_timer_id, 0)
        self.window._after_disconnect()
        self.assertEqual(self.window._find_timer_id, 0)
        # No stop command is sent on disconnect, so both the window and
        # the (simulated) earbuds still consider the tone ringing; after
        # reconnecting, Stop must be available again.
        self.assertEqual(self.window._find_ringing_side, 1)
        self.assertEqual(demo.state["configs"]["0x09"]["value"], "0101")
        self.assertEqual(demo.find_ringing_side, 1)
        for button in self.window.find_buttons.values():
            self.assertFalse(button.get_sensitive())
        self.assertFalse(self.window.find_stop_button.get_sensitive())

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

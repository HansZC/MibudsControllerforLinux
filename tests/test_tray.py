from __future__ import annotations

import os
import threading
import time
import unittest

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib


@unittest.skipUnless(os.environ.get("DBUS_SESSION_BUS_ADDRESS"), "Session D-Bus is required")
class TrayTests(unittest.TestCase):
    def setUp(self) -> None:
        from mibuds_probe.tray import TrayService
        self.actions: list[str] = []
        self.tray = TrayService(self.actions.append)
        self.loop = GLib.MainLoop()

    def tearDown(self) -> None:
        self.tray.close()

    def _call(self, method: str, parameters: GLib.Variant):
        outcome = []

        def invoke() -> None:
            try:
                outcome.append(self.tray._connection.call_sync(
                    self.tray._name,
                    "/MenuBar" if method in ("GetLayout", "GetGroupProperties", "Event") else "/StatusNotifierItem",
                    "com.canonical.dbusmenu" if method in ("GetLayout", "GetGroupProperties", "Event") else "org.freedesktop.DBus.Properties",
                    method,
                    parameters,
                    None,
                    Gio.DBusCallFlags.NONE,
                    3000,
                    None,
                ).unpack())
            except Exception as exc:
                outcome.append(exc)
            finally:
                self.loop.quit()

        threading.Thread(target=invoke, daemon=True).start()
        GLib.timeout_add(5000, self.loop.quit)
        self.loop.run()
        self.assertEqual(len(outcome), 1)
        if isinstance(outcome[0], Exception):
            raise outcome[0]
        return outcome[0]

    def test_properties_round_trip(self) -> None:
        result = self._call("GetAll", GLib.Variant("(s)", ("org.kde.StatusNotifierItem",)))
        properties = result[0]
        self.assertEqual(properties["Id"], "mibuds-controller")
        self.assertEqual(properties["Status"], "Active")
        self.assertEqual(properties["Menu"], "/MenuBar")

    def test_status_stays_active_after_update(self) -> None:
        self.tray.update("小米耳机控制器", "未连接", False)
        result = self._call("GetAll", GLib.Variant("(s)", ("org.kde.StatusNotifierItem",)))
        self.assertEqual(result[0]["Status"], "Active")
        self.assertEqual(result[0]["IconName"], "network-offline-symbolic")

    def test_update_emits_standard_properties_changed(self) -> None:
        monitor = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        received: list[dict[str, object]] = []

        def on_signal(_connection, _sender, path, interface, signal, parameters) -> None:
            if path == "/StatusNotifierItem" and signal == "PropertiesChanged":
                received.append(parameters.unpack()[1])

        subscription = monitor.signal_subscribe(
            None,
            "org.freedesktop.DBus.Properties",
            "PropertiesChanged",
            "/StatusNotifierItem",
            None,
            Gio.DBusSignalFlags.NONE,
            on_signal,
        )
        try:
            self.tray.update("REDMI Buds 8 Pro", "RCSP 已连接", True)
            context = GLib.MainContext.default()
            deadline = time.monotonic() + 3
            while not received and time.monotonic() < deadline:
                while context.pending():
                    context.iteration(False)
                time.sleep(0.01)
        finally:
            monitor.signal_unsubscribe(subscription)
        self.assertTrue(received)
        self.assertEqual(received[0]["IconName"], "audio-headphones-symbolic")

    def test_registers_with_status_notifier_watcher(self) -> None:
        context = GLib.MainContext.default()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            while context.pending():
                context.iteration(False)
            time.sleep(0.01)
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        try:
            result = bus.call_sync(
                "org.kde.StatusNotifierWatcher",
                "/StatusNotifierWatcher",
                "org.freedesktop.DBus.Properties",
                "Get",
                GLib.Variant("(ss)", ("org.kde.StatusNotifierWatcher", "RegisteredStatusNotifierItems")),
                GLib.VariantType.new("(v)"),
                Gio.DBusCallFlags.NONE,
                3000,
                None,
            )
        except GLib.Error:
            self.skipTest("StatusNotifierWatcher unavailable")
        self.assertIn(self.tray._name, result.unpack()[0])

    def test_menu_layout_round_trip(self) -> None:
        result = self._call("GetLayout", GLib.Variant("(iias)", (0, 2, [])))
        labels = [item[1].get("label") for item in result[1][2]]
        self.assertIn("打开主界面", labels)
        self.assertIn("迷你面板", labels)
        self.assertIn("退出", labels)

    def test_menu_shows_battery_and_anc_state(self) -> None:
        self.tray.update("REDMI Buds 8 Pro", "RCSP 已连接", True)
        self.tray.update_details({"left": (86, False), "right": (84, True), "case": None}, 1)
        result = self._call("GetLayout", GLib.Variant("(iias)", (0, 2, [])))
        items = {item[0]: item[1] for item in result[1][2]}
        self.assertEqual(items[10]["label"], "左耳 86%")
        self.assertEqual(items[11]["label"], "右耳 84%（充电中）")
        self.assertEqual(items[12]["label"], "充电盒 --")
        self.assertFalse(items[10]["enabled"])
        self.assertEqual(items[21]["toggle-type"], "radio")
        self.assertEqual(items[21]["toggle-state"], 1)
        self.assertEqual(items[20]["toggle-state"], 0)
        self.assertTrue(items[21]["enabled"])
        self.assertFalse(items[5]["enabled"] is False)

    def test_anc_menu_event_dispatches_action(self) -> None:
        self.tray.update("REDMI Buds 8 Pro", "RCSP 已连接", True)
        self._call("Event", GLib.Variant("(isvu)", (22, "clicked", GLib.Variant.new_int32(0), 0)))
        self.assertEqual(self.actions, ["anc:2"])

    def test_disconnect_disabled_when_not_connected(self) -> None:
        result = self._call("GetLayout", GLib.Variant("(iias)", (0, 2, [])))
        items = {item[0]: item[1] for item in result[1][2]}
        self.assertFalse(items[5]["enabled"])
        self.assertTrue(items[4]["enabled"])
        self.assertFalse(items[20]["enabled"])


if __name__ == "__main__":
    unittest.main()

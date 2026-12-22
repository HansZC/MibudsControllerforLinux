from __future__ import annotations

from pathlib import Path
import os
import time
from typing import Callable

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

from .i18n import t
from .tray_icon import battery_icon_pixmaps


SNI_XML = """
<node>
  <interface name=\"org.kde.StatusNotifierItem\">
    <method name=\"Activate\"/>
    <method name=\"SecondaryActivate\"/>
    <method name=\"Scroll\"><arg type=\"i\" direction=\"in\"/><arg type=\"s\" direction=\"in\"/></method>
    <method name=\"ProvideMenu\"><arg type=\"o\" direction=\"out\"/><arg type=\"a{sv}\" direction=\"out\"/></method>
    <property name=\"Category\" type=\"s\" access=\"read\"/>
    <property name=\"Id\" type=\"s\" access=\"read\"/>
    <property name=\"Title\" type=\"s\" access=\"read\"/>
    <property name=\"Status\" type=\"s\" access=\"read\"/>
    <property name=\"Menu\" type=\"o\" access=\"read\"/>
    <property name=\"IconName\" type=\"s\" access=\"read\"/>
    <property name=\"IconPixmap\" type=\"a(iiay)\" access=\"read\"/>
    <property name=\"IconThemePath\" type=\"s\" access=\"read\"/>
    <property name=\"AttentionIconName\" type=\"s\" access=\"read\"/>
    <property name=\"OverlayIconName\" type=\"s\" access=\"read\"/>
    <property name=\"XAyatanaLabel\" type=\"s\" access=\"read\"/>
    <property name=\"ToolTip\" type=\"(sa(iiay)ss)\" access=\"read\"/>
    <property name=\"ItemIsMenu\" type=\"b\" access=\"read\"/>
    <signal name=\"NewTitle\"/>
    <signal name=\"NewIcon\"/>
    <signal name=\"NewToolTip\"/>
    <signal name=\"NewStatus\"><arg type=\"s\"/></signal>
  </interface>
</node>
"""

MENU_XML = """
<node>
  <interface name=\"com.canonical.dbusmenu\">
    <method name=\"GetVersion\"><arg type=\"u\" direction=\"out\"/></method>
    <method name=\"GetTextDirection\"><arg type=\"s\" direction=\"out\"/></method>
    <method name=\"GetStatus\"><arg type=\"s\" direction=\"out\"/></method>
    <method name=\"GetLayout\">
      <arg type=\"i\" direction=\"in\"/><arg type=\"i\" direction=\"in\"/><arg type=\"as\" direction=\"in\"/>
      <arg type=\"u\" direction=\"out\"/><arg type=\"(ia{sv}av)\" direction=\"out\"/>
    </method>
    <method name=\"Event\">
      <arg type=\"i\" direction=\"in\"/><arg type=\"s\" direction=\"in\"/><arg type=\"v\" direction=\"in\"/><arg type=\"u\" direction=\"in\"/>
    </method>
    <method name=\"AboutToShow\"><arg type=\"i\" direction=\"in\"/><arg type=\"b\" direction=\"out\"/></method>
    <method name=\"GetGroupProperties\"><arg type=\"ai\" direction=\"in\"/><arg type=\"as\" direction=\"in\"/><arg type=\"a(ia{sv})\" direction=\"out\"/></method>
    <signal name=\"ItemActivated\"><arg type=\"i\"/></signal>
    <signal name=\"LayoutUpdated\"><arg type=\"u\"/><arg type=\"i\"/></signal>
  </interface>
</node>
"""

BATTERY_SLOTS = (
    ("left", "Left earbud", "Left"),
    ("right", "Right earbud", "Right"),
    ("case", "Charging case", "Case"),
)
ANC_ITEMS = ((20, 0, "Noise cancelling off"), (21, 1, "Noise cancelling on (menu)"), (22, 2, "Transparency (menu)"))
ICON_THEME_DIR = Path(__file__).resolve().parent / "assets" / "tray-icons"
ICON_OFFLINE = "mibuds-offline-symbolic"
ICON_BY_ANC = {0: "mibuds-off-symbolic", 1: "mibuds-anc-symbolic", 2: "mibuds-transparency-symbolic"}


class TrayService:
    ACTIONS = {1: "show", 2: "mini", 4: "reconnect", 5: "disconnect", 7: "quit", 30: "low_latency:toggle"}
    ANC_ACTIONS = {item_id: f"anc:{mode}" for item_id, mode, _label in ANC_ITEMS}

    def __init__(self, callback: Callable[[str], None], show_battery: bool = True) -> None:
        self._callback = callback
        self._show_battery = show_battery
        self._connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self._name = f"org.kde.StatusNotifierItem-{os.getpid()}-{int(time.time())}"
        self._sni = Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0]
        self._menu_info = Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
        self._title = t("MiBuds Controller")
        self._status_text = t("Disconnected")
        self._connected = False
        self._battery: dict[str, tuple[int, bool] | None] = {"left": None, "right": None, "case": None}
        self._anc: int | None = None
        self._low_latency: bool | None = None
        self._revision = 1
        self._icon_pixmap_cache: dict[int, list[tuple[int, int, bytes]]] = {}
        icon = self._icon_name()
        self._properties: dict[str, GLib.Variant] = {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", "mibuds-controller"),
            "Title": GLib.Variant("s", self._title),
            "Status": GLib.Variant("s", "Active"),
            "Menu": GLib.Variant("o", "/MenuBar"),
            "IconName": GLib.Variant("s", icon),
            "IconPixmap": GLib.Variant("a(iiay)", []),
            "IconThemePath": GLib.Variant("s", str(ICON_THEME_DIR)),
            "AttentionIconName": GLib.Variant("s", "dialog-warning-symbolic"),
            "OverlayIconName": GLib.Variant("s", ""),
            "XAyatanaLabel": GLib.Variant("s", ""),
            "ToolTip": GLib.Variant("(sa(iiay)ss)", (icon, [], self._title, self._status_text)),
            "ItemIsMenu": GLib.Variant("b", False),
        }
        self._sni_registration = self._connection.register_object("/StatusNotifierItem", self._sni, self._sni_method, self._sni_property, None)
        self._menu_registration = self._connection.register_object("/MenuBar", self._menu_info, self._menu_method, None, None)
        self._name_id = Gio.bus_own_name_on_connection(
            self._connection,
            self._name,
            Gio.BusNameOwnerFlags.NONE,
            self._on_name_acquired,
            None,
        )

    def _on_name_acquired(self, _connection, _name) -> None:
        try:
            self._connection.call_sync(
                "org.kde.StatusNotifierWatcher",
                "/StatusNotifierWatcher",
                "org.kde.StatusNotifierWatcher",
                "RegisterStatusNotifierItem",
                GLib.Variant("(s)", (self._name,)),
                None,
                Gio.DBusCallFlags.NONE,
                3000,
                None,
            )
        except GLib.Error:
            pass

    def _icon_name(self) -> str:
        if not self._connected:
            return ICON_OFFLINE
        return ICON_BY_ANC.get(self._anc, "mibuds-off-symbolic")

    def _battery_label(self) -> str:
        if not self._connected or not self._show_battery:
            return ""
        levels = []
        for key, _name, _short in BATTERY_SLOTS:
            reading = self._battery.get(key)
            if reading is not None:
                levels.append(str(int(reading[0])))
        return "/".join(levels)

    def _tooltip_text(self) -> str:
        text = self._status_text
        if not self._connected:
            return text
        parts = []
        for key, name, _short in BATTERY_SLOTS:
            reading = self._battery.get(key)
            if reading is not None:
                label = t("{name} {level}%", name=t(name), level=int(reading[0]))
                if len(reading) > 1 and reading[1]:
                    label = t("{name} {level}% (charging)", name=t(name), level=int(reading[0]))
                parts.append(label)
        if parts:
            text = f"{text} · {' / '.join(parts)}"
        return text

    def _battery_icon_level(self) -> int | None:
        """Level drawn into the tray icon, or None to use the static icon.

        The lower earbud is the limiting factor while listening, so it is
        the number worth glancing at; the case level only stands in when no
        earbud has reported (e.g. both buds are in the case).  The full
        left/right/case breakdown stays in the label, tooltip, and menu.
        """
        if not self._connected or not self._show_battery:
            return None
        earbuds = [
            int(self._battery[key][0])
            for key in ("left", "right")
            if self._battery.get(key) is not None
        ]
        if earbuds:
            return max(0, min(100, min(earbuds)))
        case = self._battery.get("case")
        if case is not None:
            return max(0, min(100, int(case[0])))
        return None

    def _icon_pixmaps(self) -> list[tuple[int, int, bytes]]:
        level = self._battery_icon_level()
        if level is None:
            return []
        pixmaps = self._icon_pixmap_cache.get(level)
        if pixmaps is None:
            pixmaps = battery_icon_pixmaps(level)
            self._icon_pixmap_cache[level] = pixmaps
        return pixmaps

    def _refresh_properties(self) -> None:
        icon = self._icon_name()
        pixmaps = self._icon_pixmaps()
        # Hosts prefer IconName over IconPixmap when both are set, so the
        # name must be empty while the dynamic battery icon is active;
        # it comes back as the fallback when there is nothing to draw.
        self._properties["IconName"] = GLib.Variant("s", "" if pixmaps else icon)
        self._properties["IconPixmap"] = GLib.Variant("a(iiay)", pixmaps)
        self._properties["XAyatanaLabel"] = GLib.Variant("s", self._battery_label())
        self._properties["ToolTip"] = GLib.Variant(
            "(sa(iiay)ss)",
            (icon, [], self._title, self._tooltip_text()),
        )
        self._emit_properties_changed(("Title", "IconName", "IconPixmap", "XAyatanaLabel", "ToolTip"))
        self._emit_sni_signal("NewTitle")
        self._emit_sni_signal("NewIcon")
        self._emit_sni_signal("NewToolTip")

    def _emit_properties_changed(self, names: tuple[str, ...]) -> None:
        changed = {name: self._properties[name] for name in names}
        self._connection.emit_signal(
            None,
            "/StatusNotifierItem",
            "org.freedesktop.DBus.Properties",
            "PropertiesChanged",
            GLib.Variant("(sa{sv}as)", ("org.kde.StatusNotifierItem", changed, [])),
        )

    def _emit_sni_signal(self, name: str, parameters: GLib.Variant | None = None) -> None:
        self._connection.emit_signal(
            None,
            "/StatusNotifierItem",
            "org.kde.StatusNotifierItem",
            name,
            parameters,
        )

    def _emit_menu_changed(self) -> None:
        self._revision += 1
        self._connection.emit_signal(
            None,
            "/MenuBar",
            "com.canonical.dbusmenu",
            "LayoutUpdated",
            GLib.Variant("(ui)", (self._revision, 0)),
        )

    def update(self, title: str, text: str, connected: bool) -> None:
        self._title = title
        self._status_text = text
        self._connected = connected
        self._properties["Title"] = GLib.Variant("s", title)
        self._refresh_properties()
        self._emit_menu_changed()

    def update_details(self, battery: dict[str, tuple[int, bool] | None] | None, anc: int | None, low_latency: bool | None = None) -> None:
        for key, _name, _short in BATTERY_SLOTS:
            reading = battery.get(key) if battery else None
            self._battery[key] = reading
        self._anc = anc
        self._low_latency = low_latency
        self._refresh_properties()
        self._emit_menu_changed()

    def set_show_battery(self, enabled: bool) -> None:
        if self._show_battery == enabled:
            return
        self._show_battery = enabled
        self._refresh_properties()

    def _item(self, label: str, enabled: bool = True) -> dict[str, GLib.Variant]:
        return {
            "label": GLib.Variant("s", label),
            "visible": GLib.Variant("b", True),
            "enabled": GLib.Variant("b", enabled),
        }

    def _separator(self) -> dict[str, GLib.Variant]:
        return {"type": GLib.Variant("s", "separator"), "visible": GLib.Variant("b", True)}

    def _menu_entries(self) -> list[tuple[int, dict[str, GLib.Variant]]]:
        entries: list[tuple[int, dict[str, GLib.Variant]]] = [
            (1, self._item(t("Open main window"))),
            (2, self._item(t("Mini panel"))),
            (3, self._separator()),
        ]
        for offset, (key, name, short) in enumerate(BATTERY_SLOTS):
            reading = self._battery.get(key)
            if reading is not None:
                if len(reading) > 1 and reading[1]:
                    label = t(f"{short} {{level}}% (charging)", level=int(reading[0]))
                else:
                    label = t(f"{short} {{level}}%", level=int(reading[0]))
            else:
                label = t(f"{short} --")
            entries.append((10 + offset, self._item(label, enabled=False)))
        entries.append((13, self._separator()))
        for item_id, mode, label_key in ANC_ITEMS:
            properties = self._item(t(label_key), enabled=self._connected)
            properties["toggle-type"] = GLib.Variant("s", "radio")
            properties["toggle-state"] = GLib.Variant("i", 1 if self._anc == mode else 0)
            entries.append((item_id, properties))
        properties = self._item(t("Low latency"), enabled=self._connected)
        properties["toggle-type"] = GLib.Variant("s", "checkmark")
        properties["toggle-state"] = GLib.Variant("i", 1 if self._low_latency else 0)
        entries.append((30, properties))
        entries.append((23, self._separator()))
        entries.append((4, self._item(t("Reconnect"), enabled=not self._connected)))
        entries.append((5, self._item(t("Disconnect"), enabled=self._connected)))
        entries.append((6, self._separator()))
        entries.append((7, self._item(t("Quit"))))
        return entries

    def _invoke(self, action: str) -> None:
        self._callback(action)

    @staticmethod
    def _layout_item(item_id: int, properties: dict[str, GLib.Variant], children: list[GLib.Variant]) -> GLib.Variant:
        return GLib.Variant.new_tuple(
            GLib.Variant("i", item_id),
            GLib.Variant("a{sv}", properties),
            GLib.Variant("av", children),
        )

    def _sni_method(self, connection, sender, path, interface, method, parameters, invocation) -> None:
        if method == "Activate":
            self._invoke("show")
            invocation.return_value(None)
        elif method == "SecondaryActivate":
            self._invoke("mini")
            invocation.return_value(None)
        elif method == "Scroll":
            invocation.return_value(None)
        elif method == "ProvideMenu":
            invocation.return_value(GLib.Variant("(oa{sv})", ("/MenuBar", {})))

    def _sni_property(self, connection, sender, path, interface, property_name):
        return self._properties.get(property_name, GLib.Variant("s", ""))

    def _menu_method(self, connection, sender, path, interface, method, parameters, invocation) -> None:
        if method == "GetVersion":
            invocation.return_value(GLib.Variant("(u)", (1,)))
        elif method == "GetTextDirection":
            invocation.return_value(GLib.Variant("(s)", ("ltr",)))
        elif method == "GetStatus":
            invocation.return_value(GLib.Variant("(s)", ("normal",)))
        elif method == "GetLayout":
            children = [
                self._layout_item(item_id, properties, [])
                for item_id, properties in self._menu_entries()
            ]
            layout = self._layout_item(0, {"children-display": GLib.Variant("s", "submenu")}, children)
            invocation.return_value(GLib.Variant.new_tuple(
                GLib.Variant("u", self._revision),
                layout,
            ))
        elif method == "Event":
            item_id, event_id, _data, _timestamp = parameters.unpack()
            if event_id == "clicked":
                if item_id in self.ACTIONS:
                    connection.emit_signal(None, "/MenuBar", "com.canonical.dbusmenu", "ItemActivated", GLib.Variant("(i)", (item_id,)))
                    self._invoke(self.ACTIONS[item_id])
                elif item_id in self.ANC_ACTIONS:
                    connection.emit_signal(None, "/MenuBar", "com.canonical.dbusmenu", "ItemActivated", GLib.Variant("(i)", (item_id,)))
                    self._invoke(self.ANC_ACTIONS[item_id])
            invocation.return_value(None)
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "GetGroupProperties":
            ids = parameters.unpack()[0]
            entries = dict(self._menu_entries())
            entries[0] = {"children-display": GLib.Variant("s", "submenu")}
            result = [(item_id, entries[item_id]) for item_id in ids if item_id in entries]
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (result,)))

    def close(self) -> None:
        Gio.bus_unown_name(self._name_id)
        self._connection.unregister_object(self._sni_registration)
        self._connection.unregister_object(self._menu_registration)
from __future__ import annotations

import unittest

from mibuds_probe.bluez import BlueZ, Device


def _device(address: str, connected: bool) -> Device:
    return Device(
        path=f"/org/bluez/hci0/dev_{address.replace(':', '_')}",
        address=address,
        name="REDMI Buds 8 Pro",
        connected=connected,
        paired=True,
        trusted=True,
        service_uuids=(),
    )


class BluezTests(unittest.TestCase):
    def _bluez(self, devices: list[Device]) -> BlueZ:
        bluez = object.__new__(BlueZ)
        bluez.list_devices = lambda: devices
        return bluez

    def test_is_connected_matches_address_case_insensitively(self) -> None:
        bluez = self._bluez([_device("24:B2:31:96:68:50", True)])
        self.assertTrue(bluez.is_connected("24:b2:31:96:68:50"))

    def test_is_connected_false_when_device_disconnected_or_missing(self) -> None:
        bluez = self._bluez([_device("24:B2:31:96:68:50", False)])
        self.assertFalse(bluez.is_connected("24:B2:31:96:68:50"))
        self.assertFalse(bluez.is_connected("AA:BB:CC:DD:EE:FF"))

    def test_is_connected_propagates_dbus_errors(self) -> None:
        bluez = object.__new__(BlueZ)

        def fail() -> list[Device]:
            raise RuntimeError("D-Bus unavailable")

        bluez.list_devices = fail
        with self.assertRaises(RuntimeError):
            bluez.is_connected("24:B2:31:96:68:50")


if __name__ == "__main__":
    unittest.main()
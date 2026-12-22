from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from mibuds_probe.audio import (
    EASYEFFECTS_FLATHUB_URL,
    easyeffects_installed,
    get_audio_info,
    open_easyeffects_flathub_page,
)


class AudioTests(unittest.TestCase):
    def test_bluetooth_sink_codec_and_format(self) -> None:
        payload = json.dumps([
            {
                "id": 112,
                "type": "PipeWire:Interface:Node",
                "info": {
                    "props": {
                        "media.class": "Audio/Sink",
                        "api.bluez5.address": "24:B2:31:96:68:50",
                        "api.bluez5.codec": "aac",
                        "api.bluez5.profile": "a2dp-sink",
                        "node.name": "bluez_output.test",
                        "node.description": "REDMI Buds 8 Pro",
                    },
                    "params": {
                        "EnumFormat": [{"format": "S16LE", "rate": 48000, "channels": 2}],
                    },
                },
            }
        ])
        with patch("mibuds_probe.audio.subprocess.check_output", return_value=payload):
            info = get_audio_info("24:B2:31:96:68:50")
        self.assertIsNotNone(info)
        self.assertEqual(info.codec, "AAC")
        self.assertEqual(info.profile, "a2dp-sink")
        self.assertEqual(info.sample_rate, 48000)
        self.assertEqual(info.channels, 2)
        self.assertEqual(info.format, "S16LE")

    def test_missing_sink_returns_none(self) -> None:
        with patch("mibuds_probe.audio.subprocess.check_output", return_value="[]"):
            self.assertIsNone(get_audio_info("00:00:00:00:00:00"))


def _which_flatpak_only(name: str) -> str | None:
    return "/usr/bin/flatpak" if name == "flatpak" else None



class EasyEffectsTests(unittest.TestCase):
    def test_installed_per_user(self) -> None:
        with (
            patch("mibuds_probe.audio.shutil.which", side_effect=_which_flatpak_only),
            patch(
                "mibuds_probe.audio.subprocess.check_output",
                return_value="com.github.wwmm.easyeffects\n",
            ) as check_output,
        ):
            self.assertTrue(easyeffects_installed())
        check_output.assert_called_once_with(
            ["flatpak", "list", "--user", "--app", "--columns=application"],
            text=True,
            timeout=5,
        )

    def test_installed_system_wide(self) -> None:
        with (
            patch("mibuds_probe.audio.shutil.which", side_effect=_which_flatpak_only),
            patch(
                "mibuds_probe.audio.subprocess.check_output",
                side_effect=["", "org.example.Other\ncom.github.wwmm.easyeffects\n"],
            ),
        ):
            self.assertTrue(easyeffects_installed())

    def test_not_installed(self) -> None:
        with (
            patch("mibuds_probe.audio.shutil.which", side_effect=_which_flatpak_only),
            patch("mibuds_probe.audio.subprocess.check_output", return_value=""),
        ):
            self.assertFalse(easyeffects_installed())

    def test_open_flathub_page_uses_xdg_open(self) -> None:
        with (
            patch("mibuds_probe.audio.shutil.which", return_value="/usr/bin/xdg-open"),
            patch("mibuds_probe.audio.subprocess.Popen") as popen,
        ):
            self.assertTrue(open_easyeffects_flathub_page())
        popen.assert_called_once()
        self.assertEqual(popen.call_args.args[0], ["xdg-open", EASYEFFECTS_FLATHUB_URL])

    def test_open_flathub_page_falls_back_to_gio(self) -> None:
        def which(name: str) -> str | None:
            return "/usr/bin/gio" if name == "gio" else None

        with (
            patch("mibuds_probe.audio.shutil.which", side_effect=which),
            patch("mibuds_probe.audio.subprocess.Popen") as popen,
        ):
            self.assertTrue(open_easyeffects_flathub_page())
        self.assertEqual(popen.call_args.args[0], ["gio", "open", EASYEFFECTS_FLATHUB_URL])

    def test_open_flathub_page_without_opener(self) -> None:
        with patch("mibuds_probe.audio.shutil.which", return_value=None):
            self.assertFalse(open_easyeffects_flathub_page())


if __name__ == "__main__":
    unittest.main()

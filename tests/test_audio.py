from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from mibuds_probe.audio import (
    EASYEFFECTS_FLATHUB_URL,
    easyeffects_installed,
    get_audio_info,
    open_easyeffects_flathub_page,
    probe_audio_info,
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



class AudioProbeFallbackTests(unittest.TestCase):
    @staticmethod
    def _which_pactl(name: str) -> str | None:
        return "/usr/bin/pactl" if name == "pactl" else None

    @staticmethod
    def _which_none(_name: str) -> None:
        return None

    @staticmethod
    def _fake_check_output(pw_payload: str | None, pactl_output: str = ""):
        def fake(command, **_kwargs):
            if command[0] == "pw-dump":
                if pw_payload is None:
                    raise FileNotFoundError("pw-dump")
                return pw_payload
            if command[0] == "pactl":
                return pactl_output
            raise AssertionError(f"unexpected command {command}")
        return fake

    @staticmethod
    def _pw_node(
        address: str = "24:B2:31:96:68:50",
        media_class: str | None = "Audio/Sink",
        node_name: str = "bluez_output.24_B2_31_96_68_50.1",
        enum_formats: list[dict] | None = None,
    ) -> str:
        props = {
            "api.bluez5.address": address,
            "api.bluez5.codec": "aac",
            "api.bluez5.profile": "a2dp-sink",
            "node.name": node_name,
            "node.description": "REDMI Buds 8 Pro",
        }
        if media_class is not None:
            props["media.class"] = media_class
        return json.dumps([{
            "id": 112,
            "type": "PipeWire:Interface:Node",
            "info": {
                "props": props,
                "params": {
                    "EnumFormat": enum_formats or [
                        {"format": "S16LE", "rate": 48000, "channels": 2},
                    ],
                },
            },
        }])

    def test_address_match_is_case_insensitive_and_class_relaxed(self) -> None:
        payload = self._pw_node(
            address="24:b2:31:96:68:50",
            media_class=None,
            node_name="bluez_output.24_b2_31_96_68_50.1",
        )
        with (
            patch("mibuds_probe.audio.shutil.which", side_effect=self._which_pactl),
            patch(
                "mibuds_probe.audio.subprocess.check_output",
                side_effect=self._fake_check_output(payload),
            ),
        ):
            probe = probe_audio_info("24:B2:31:96:68:50")
        self.assertIsNotNone(probe.info)
        self.assertEqual(probe.info.codec, "AAC")
        self.assertEqual(probe.diagnostic, "")

    def test_pactl_sample_spec_overrides_enum_format(self) -> None:
        payload = self._pw_node(enum_formats=[
            {"format": "S16LE", "rate": 44100, "channels": 1},
            {"format": "S24LE", "rate": 96000, "channels": 2},
        ])
        pactl_output = """Sink #1019
	State: SUSPENDED
	Name: bluez_output.24_B2_31_96_68_50.1
	Description: REDMI Buds 8 Pro
	Sample Specification: s16le 2ch 48000Hz
	Properties:
		api.bluez5.address = "24:B2:31:96:68:50"
		api.bluez5.codec = "aac"
		api.bluez5.profile = "a2dp-sink"
		media.class = "Audio/Sink"
		node.name = "bluez_output.24_B2_31_96_68_50.1"
	Ports:
"""
        with (
            patch("mibuds_probe.audio.shutil.which", side_effect=self._which_pactl),
            patch(
                "mibuds_probe.audio.subprocess.check_output",
                side_effect=self._fake_check_output(payload, pactl_output),
            ),
        ):
            probe = probe_audio_info("24:B2:31:96:68:50")
        self.assertIsNotNone(probe.info)
        self.assertEqual(probe.info.sample_rate, 48000)
        self.assertEqual(probe.info.channels, 2)
        self.assertEqual(probe.info.format, "S16LE")

    def test_falls_back_to_pactl_when_pw_dump_unavailable(self) -> None:
        pactl_output = """Sink #1607
	State: SUSPENDED
	Name: bluez_output.24_B2_31_96_68_50.1
	Description: REDMI Buds 8 Pro
	Sample Specification: s16le 1ch 16000Hz
	Properties:
		api.bluez5.address = "24:B2:31:96:68:50"
		api.bluez5.codec = "msbc"
		api.bluez5.profile = "headset-head-unit"
		media.class = "Audio/Sink"
		node.name = "bluez_output.24_B2_31_96_68_50.1"
	Ports:
"""
        with (
            patch("mibuds_probe.audio.shutil.which", side_effect=self._which_pactl),
            patch(
                "mibuds_probe.audio.subprocess.check_output",
                side_effect=self._fake_check_output(None, pactl_output),
            ),
        ):
            probe = probe_audio_info("24:b2:31:96:68:50")
        self.assertIsNotNone(probe.info)
        self.assertEqual(probe.info.codec, "MSBC")
        self.assertEqual(probe.info.profile, "headset-head-unit")
        self.assertEqual(probe.info.sample_rate, 16000)
        self.assertEqual(probe.info.channels, 1)
        self.assertEqual(probe.info.format, "S16LE")
        self.assertEqual(probe.diagnostic, "")

    def test_diagnostic_reports_both_backends_when_nothing_matches(self) -> None:
        with (
            patch("mibuds_probe.audio.shutil.which", side_effect=self._which_none),
            patch(
                "mibuds_probe.audio.subprocess.check_output",
                side_effect=self._fake_check_output(None),
            ),
        ):
            probe = probe_audio_info("24:B2:31:96:68:50")
        self.assertIsNone(probe.info)
        self.assertIn("pw-dump is not installed", probe.diagnostic)
        self.assertIn("pactl is not installed", probe.diagnostic)

    def test_diagnostic_reports_no_matching_sink(self) -> None:
        with (
            patch("mibuds_probe.audio.shutil.which", side_effect=self._which_pactl),
            patch(
                "mibuds_probe.audio.subprocess.check_output",
                side_effect=self._fake_check_output("[]"),
            ),
        ):
            probe = probe_audio_info("24:B2:31:96:68:50")
        self.assertIsNone(probe.info)
        self.assertIn("no matching Bluetooth audio sink", probe.diagnostic)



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

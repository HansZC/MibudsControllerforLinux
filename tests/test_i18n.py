from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from mibuds_probe.i18n import ZH_CN, get_language, resolve_language, set_language, t


class I18nTests(unittest.TestCase):
    def tearDown(self) -> None:
        set_language("en")

    def test_english_is_default(self) -> None:
        set_language("en")
        self.assertEqual(get_language(), "en")
        self.assertEqual(t("Connected"), "Connected")
        self.assertEqual(t("{name} {level}%", name="Left", level=50), "Left 50%")

    def test_chinese_catalog(self) -> None:
        set_language("zh_CN")
        self.assertEqual(get_language(), "zh_CN")
        self.assertEqual(t("Connected"), "已连接")
        self.assertEqual(t("Noise cancelling"), "降噪")
        self.assertEqual(t("{name} {level}%", name=t("Left earbud"), level=86), "左耳机 86%")
        self.assertTrue(all(value for value in ZH_CN.values()))

    def test_unknown_language_falls_back_to_english(self) -> None:
        self.assertEqual(resolve_language("fr_FR"), "en")
        self.assertEqual(resolve_language("en"), "en")
        self.assertEqual(resolve_language("zh_CN"), "zh_CN")

    def test_system_language_detection(self) -> None:
        with patch.dict(os.environ, {"LANG": "zh_CN.UTF-8", "LC_ALL": "", "LC_MESSAGES": ""}):
            self.assertEqual(resolve_language("system"), "zh_CN")
        with patch.dict(os.environ, {"LANG": "en_US.UTF-8", "LC_ALL": "", "LC_MESSAGES": ""}):
            self.assertEqual(resolve_language("system"), "en")
        with patch.dict(os.environ, {"LANG": "", "LC_ALL": "zh_TW.UTF-8"}):
            self.assertEqual(resolve_language("system"), "zh_CN")


if __name__ == "__main__":
    unittest.main()

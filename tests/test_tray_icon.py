from __future__ import annotations

import unittest

from mibuds_probe.tray_icon import ICON_PIXMAP_SIZES, battery_icon_pixmaps, render_battery_icon


class TrayIconRenderTests(unittest.TestCase):
    def test_pixmaps_cover_supported_sizes(self) -> None:
        pixmaps = battery_icon_pixmaps(86)
        self.assertEqual([size for size, _height, _data in pixmaps], list(ICON_PIXMAP_SIZES))
        for width, height, data in pixmaps:
            self.assertEqual(width, height)
            self.assertEqual(len(data), width * height * 4)

    def test_corners_transparent_and_badge_opaque(self) -> None:
        size = 32
        data = render_battery_icon(86, size)
        self.assertEqual(data[0], 0)  # top-left corner alpha
        center = ((size // 2) * size + size // 2) * 4
        self.assertEqual(data[center], 255)

    def test_level_changes_pixels(self) -> None:
        self.assertNotEqual(render_battery_icon(86, 32), render_battery_icon(84, 32))
        self.assertNotEqual(render_battery_icon(9, 32), render_battery_icon(100, 32))

    def test_level_is_clamped(self) -> None:
        self.assertEqual(render_battery_icon(150, 32), render_battery_icon(100, 32))
        self.assertEqual(render_battery_icon(-5, 32), render_battery_icon(0, 32))

    def test_low_battery_uses_warning_background(self) -> None:
        # A background pixel away from the digits and the rim: near the top
        # edge, horizontally centered.
        size = 48
        offset = (3 * size + size // 2) * 4
        normal = render_battery_icon(86, size)[offset:offset + 4]
        low = render_battery_icon(15, size)[offset:offset + 4]
        self.assertNotEqual(normal, low)
        self.assertGreater(low[1], low[3])  # red channel dominates when low


if __name__ == "__main__":
    unittest.main()

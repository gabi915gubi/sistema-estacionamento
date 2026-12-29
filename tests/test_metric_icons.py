import unittest
from pathlib import Path
from PIL import Image

BASE_DIR = Path(__file__).resolve().parents[1]
ICON_NAMES = ("car-side", "right-to-bracket", "right-from-bracket", "coins")


class MetricIconAssetTests(unittest.TestCase):
    def test_metric_icons_are_high_resolution_rgba_assets(self):
        for name in ICON_NAMES:
            path = BASE_DIR / "assets" / "icons" / "png" / f"{name}.png"
            self.assertTrue(path.is_file(), f"Ícone ausente: {path}")
            with Image.open(path) as image:
                self.assertEqual(image.mode, "RGBA")
                self.assertGreaterEqual(image.width, 900)
                self.assertGreaterEqual(image.height, 900)
                self.assertEqual(image.getpixel((0, 0))[3], 0)


if __name__ == "__main__":
    unittest.main()

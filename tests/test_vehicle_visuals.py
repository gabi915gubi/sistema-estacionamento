import unittest
from pathlib import Path

from PIL import Image

from estacionamento import ParkingApp, render_vehicle_art

BASE_DIR = Path(__file__).resolve().parents[1]
CAR_ART = BASE_DIR / "assets" / "icons" / "png" / "car-top-view.png"


def _image_pixels(image):
    """Compatível com Pillow antigo e evita getdata() depreciado no Pillow atual."""
    get_flattened_data = getattr(image, "get_flattened_data", None)
    if get_flattened_data is not None:
        return list(get_flattened_data())
    return list(image.getdata())


class VehicleVisualTests(unittest.TestCase):
    def test_color_is_stable_for_normalized_plate(self):
        self.assertEqual(
            ParkingApp._vehicle_color_for("abc-1234"),
            ParkingApp._vehicle_color_for("ABC1234"),
        )

    def test_color_is_a_valid_hex_color(self):
        color = ParkingApp._vehicle_color_for("QWE4351")
        self.assertRegex(color, r"^#[0-9A-F]{6}$")

    def test_different_plates_produce_visual_variety(self):
        plates = ["ABC1D23", "QWE4351", "ABC1234", "DEF5678", "GHI9012"]
        colors = {ParkingApp._vehicle_color_for(plate) for plate in plates}
        self.assertGreaterEqual(len(colors), 4)

    def test_car_art_is_high_resolution_transparent_asset(self):
        self.assertTrue(CAR_ART.is_file())
        with Image.open(CAR_ART) as image:
            self.assertEqual(image.mode, "RGBA")
            self.assertGreaterEqual(image.width, 650)
            self.assertGreaterEqual(image.height, 1400)
            self.assertEqual(image.getpixel((0, 0))[3], 0)

    def test_body_is_tinted_without_flattening_whole_car(self):
        with Image.open(CAR_ART) as opened:
            source = opened.convert("RGBA")
        rendered = render_vehicle_art(source, "#397FC2", (34, 68))
        self.assertEqual(rendered.size, (34, 68))
        pixels = _image_pixels(rendered)
        opaque = [pixel for pixel in pixels if pixel[3] > 180]
        self.assertTrue(opaque)
        # Colorized body pixels must contain the target hue; the result cannot
        # collapse into the previous solid-black silhouette.
        blue_dominant = sum(1 for r, g, b, a in opaque if b > r * 1.18 and b > g * 1.02)
        self.assertGreater(blue_dominant, 60)
        unique_rgb = len({(r, g, b) for r, g, b, a in opaque})
        self.assertGreater(unique_rgb, 30)

    def test_dark_glass_and_tire_regions_remain_dark(self):
        with Image.open(CAR_ART) as opened:
            source = opened.convert("RGBA")
        rendered = render_vehicle_art(source, "#397FC2", (68, 136))
        dark_pixels = [
            (r, g, b) for r, g, b, a in _image_pixels(rendered)
            if a > 220 and max(r, g, b) < 90
        ]
        self.assertGreater(len(dark_pixels), 100)


if __name__ == "__main__":
    unittest.main()

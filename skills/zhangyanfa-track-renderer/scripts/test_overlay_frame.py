import unittest
from PIL import Image, ImageDraw
from audit_overlay_frame import audit


class OverlayFrameTest(unittest.TestCase):
    def setUp(self):
        self.layer = Image.new("RGBA", (40, 24))
        self.mask = Image.new("L", self.layer.size)
        for x, color in [(4, "white"), (22, "red")]:
            ImageDraw.Draw(self.layer).rectangle((x-2, 4, x+10, 19), "black")
            ImageDraw.Draw(self.layer).rectangle((x, 6, x+8, 17), color)
            ImageDraw.Draw(self.mask).rectangle((x, 6, x+8, 17), 255)

    def test_colors_and_gap(self):
        self.assertEqual(audit(self.layer, "active", self.mask, 2)["status"], "pass")
        for pixel in [(0, 0, 0, 0), (240, 240, 240, 255)]:
            self.layer.putpixel((21, 8), pixel)
            self.assertEqual(audit(self.layer, "active", self.mask)["missing_outline_pixels"], 1)

    def test_mask_is_independent(self):
        self.layer.putpixel((22, 8), (0, 0, 0, 0))
        self.assertIn("missing_text_alpha", audit(self.layer, "active", self.mask)["errors"])
        with self.assertRaises(ValueError):
            audit(self.layer, "active", Image.new("L", self.layer.size))

    def test_visible_and_hidden(self):
        self.assertEqual(audit(self.layer, "hidden")["status"], "fail")
        empty = Image.new("RGBA", (10, 10))
        self.assertEqual(audit(empty, "hidden")["status"], "pass")
        self.assertEqual(audit(empty, "active")["status"], "fail")
        self.assertEqual(audit(Image.new("RGBA", (10, 10), "black"), "active")["status"], "fail")
        with self.assertRaises(ValueError):
            audit(empty.convert("RGB"), "hidden")

    def test_clip(self):
        region = (4, 0, 40, 24)
        result = audit(self.layer.crop(region), "active", self.mask.crop(region))
        self.assertIn("clipped_outline", result["errors"])

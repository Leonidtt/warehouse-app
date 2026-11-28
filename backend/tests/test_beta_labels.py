import re
import unittest

from PIL import ImageOps

from beta_labels import label_image, labels_pdf_bytes


class BetaLabelTests(unittest.TestCase):
    def test_equipment_prints_only_code_and_qr(self):
        with label_image("CAM-1", "Первое название", "equipment") as first:
            self.assertEqual(first.size, (400, 240))
            with label_image("CAM-1", "Второе название", "equipment") as second:
                self.assertEqual(first.tobytes(), second.tobytes())

    def test_consumable_prints_name_and_accepts_long_codes(self):
        code = "А" * 60 + "-001"
        with label_image(code, "Фотобумага", "consumable", 300) as first:
            self.assertEqual(first.size, (944, 590))
            with label_image(code, "Ножницы", "consumable", 300) as second:
                self.assertNotEqual(first.tobytes(), second.tobytes())

    def test_both_formats_use_the_larger_qr_area(self):
        for code, name, kind, region, side in (
            ("CAM-1", "Камера", "equipment", (0, 0, 232, 240), 168),
            ("NOZ-1", "Ножницы", "consumable", (0, 108, 290, 400), 210),
        ):
            with label_image(code, name, kind) as image:
                x0, y0, x1, y1 = ImageOps.invert(image.crop(region).convert("L")).getbbox()
                self.assertEqual((x1 - x0, y1 - y0), (side, side))

    def test_equipment_code_runs_vertically_beside_qr(self):
        with label_image("CAM-1", "Камера", "equipment") as image:
            code = image.crop((232, 0, 400, 240))
            x0, y0, x1, y1 = ImageOps.invert(code.convert("L")).getbbox()
            self.assertGreater(y1 - y0, 2 * (x1 - x0))

    def test_mixed_pdf_has_exact_landscape_size_per_page(self):
        rows = [
            {"code": "CAM-1", "name": "Камера", "kind": "equipment"},
            {"code": "NOZ-1", "name": "Ножницы", "kind": "consumable"},
        ]
        for dpi in (203, 300):
            pdf = labels_pdf_bytes(rows, dpi, copies=2).getvalue()
            pages = re.findall(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", pdf)
            self.assertEqual(len(pages), 4)
            for page, size in zip(pages, [(50, 30)] * 2 + [(80, 50)] * 2):
                for points, mm in zip(page, size):
                    self.assertAlmostEqual(float(points) * 25.4 / 72, mm, places=4)

"""Material rendering invariants: one neutral surface that cannot reveal text."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QSize, Qt
from PySide6.QtGui import QColor, QImage, QRegion
from PySide6.QtWidgets import QApplication, QWidget

from appearance import GlassSurface


class ReadingSurfaceTests(unittest.TestCase):
    WIDTH = 280
    HEIGHT = 180
    APPROVED_TONE = (211, 211, 211, 255)

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.surface = GlassSurface()
        self.surface.setAttribute(Qt.WA_TranslucentBackground)
        self.surface.resize(self.WIDTH, self.HEIGHT)
        self.surface.ensurePolished()

    def tearDown(self):
        self.surface.close()
        self.surface.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def reading_points(self):
        # Include the full reading region and straight-edge pixels. Native
        # rounded-corner cutouts are outside the usable content rectangle.
        points = {(x, y)
                  for x in range(16, self.WIDTH - 16, 19)
                  for y in range(16, self.HEIGHT - 16, 19)}
        for x in range(16, self.WIDTH - 16, 23):
            points.update(((x, 1), (x, self.HEIGHT - 2)))
        for y in range(16, self.HEIGHT - 16, 23):
            points.update(((1, y), (self.WIDTH - 2, y)))
        return sorted(points)

    def render(self, active, backing, ratio=1):
        self.surface.set_glass_active(active)
        image = QImage(QSize(self.WIDTH * ratio, self.HEIGHT * ratio),
                       QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(ratio)
        image.fill(backing)
        # Suppress Qt's default window fill so only the real material painter
        # can cover the backing. A translucent material must fail these checks.
        self.surface.render(image, QPoint(), QRegion(), QWidget.DrawChildren)
        return image

    def test_material_covers_reading_pixels_opaquely_with_or_without_dwm(self):
        for active in (False, True):
            for ratio in (1, 2):
                with self.subTest(native_material=active, pixel_ratio=ratio):
                    image = self.render(active, Qt.transparent, ratio)
                    for x, y in self.reading_points():
                        self.assertEqual(image.pixelColor(x * ratio, y * ratio).alpha(),
                                         255, f"Reading pixel {(x, y)} is translucent")

    def test_center_and_edges_use_one_matching_neutral_tone(self):
        for active in (False, True):
            with self.subTest(native_material=active):
                image = self.render(active, Qt.transparent)
                for x, y in self.reading_points():
                    self.assertEqual(image.pixelColor(x, y).getRgb(),
                                     self.APPROVED_TONE,
                                     f"Material tone changes at {(x, y)}")

    def test_black_and_white_backing_cannot_change_reading_pixels(self):
        for active in (False, True):
            for ratio in (1, 2):
                with self.subTest(native_material=active, pixel_ratio=ratio):
                    dark = self.render(active, QColor("black"), ratio)
                    light = self.render(active, QColor("white"), ratio)
                    for x, y in self.reading_points():
                        pixel = (x * ratio, y * ratio)
                        self.assertEqual(dark.pixelColor(*pixel), light.pixelColor(*pixel),
                                         f"Backdrop leaks into reading pixel {(x, y)}")


if __name__ == "__main__":
    unittest.main()

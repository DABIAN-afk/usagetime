import os
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from generate_icon import ICON_PATH, generate_icon


class AppArtworkTests(unittest.TestCase):
    def test_ico_contains_all_required_sizes_with_transparent_circular_crop(self):
        previous = os.getcwd()
        source_before = Path(ICON_PATH).read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            try:
                os.chdir(directory)
                generate_icon()
                with Image.open("app.ico") as icon:
                    self.assertEqual(
                        icon.ico.sizes(),
                        {(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)},
                    )
                    for size in (16, 32, 48, 64, 128, 256):
                        image = icon.ico.getimage((size, size)).convert("RGBA")
                        for corner in ((0, 0), (size - 1, 0),
                                       (0, size - 1), (size - 1, size - 1)):
                            self.assertEqual(image.getpixel(corner)[3], 0)
                        self.assertGreater(image.getpixel((size // 2, 0))[3], 200)
                        self.assertGreater(image.getpixel((size // 2, size // 2))[3], 200)
                    # Circular edges are antialiased rather than a jagged mask.
                    self.assertTrue(any(image.getchannel("A").histogram()[1:255]))
                    self.assertEqual(Path(ICON_PATH).read_bytes(), source_before)
            finally:
                os.chdir(previous)

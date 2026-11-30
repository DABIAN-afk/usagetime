"""Synthetic wallpaper projections only: no GUI, desktop capture, or real registry read."""

from contextlib import AbstractContextManager
from dataclasses import replace
import os
from pathlib import Path
import tempfile
import sys
import types
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageFilter
from PySide6.QtCore import QRect

from widget_wallpaper import (
    WallpaperCache, WallpaperMonitor, WallpaperState, read_wallpaper_state,
)


class Screen:
    def __init__(self, name="main", rectangle=(0, 0, 16, 12), dpr=1):
        self._name, self._rectangle, self._dpr = name, rectangle, dpr

    def name(self):
        return self._name

    def geometry(self):
        return QRect(*self._rectangle)

    def devicePixelRatio(self):
        return self._dpr


class WallpaperProjectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="synthetic-wallpaper-")
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.screen = Screen()

    def source(self, name, image):
        filename = self.folder / f"{name}.png"
        image.save(filename)
        return str(filename)

    def cache(self, image, mode="stretch", screen=None, background=(0, 0, 255),
              blur_radius=0, max_dimension=2048):
        target = screen or self.screen
        filename = self.source(mode, image)
        geometry = target.geometry()
        ratio = target.devicePixelRatio()
        monitor = WallpaperMonitor(target.name(),
                                   (round(geometry.x() * ratio), round(geometry.y() * ratio),
                                    round(geometry.width() * ratio), round(geometry.height() * ratio)),
                                   filename)
        state = WallpaperState(filename, mode, (monitor,), background, "synthetic")
        reader = Mock(return_value=state)
        cache = WallpaperCache(blur_radius, max_dimension, state_reader=reader,
                               screens_provider=lambda: [target])
        self.assertTrue(cache.refresh())
        return cache, reader

    @staticmethod
    def rgb(image, x, y):
        return image.pixelColor(x, y).getRgb()[:3]

    def test_synthetic_avif_wallpaper_is_decoded_and_sampled(self):
        color = (90, 145, 205)
        filename = self.folder / "synthetic-wallpaper.avif"
        Image.new("RGB", (32, 24), color).save(filename, format="AVIF", quality=100)
        with Image.open(filename) as encoded:
            self.assertEqual(encoded.format, "AVIF")
        monitor = WallpaperMonitor(self.screen.name(), (0, 0, 16, 12), str(filename))
        state = WallpaperState(str(filename), "stretch", (monitor,), backend="synthetic")
        cache = WallpaperCache(0, state_reader=lambda: state,
                               screens_provider=lambda: [self.screen])
        self.assertTrue(cache.refresh())
        self.assertTrue(cache.available)
        image = cache.image_for(QRect(4, 3, 8, 6), self.screen)
        self.assertIsNotNone(image)
        self.assertEqual((image.width(), image.height()), (8, 6))
        for actual, expected in zip(self.rgb(image, 4, 3), color):
            self.assertAlmostEqual(actual, expected, delta=4)
    def test_stretch_fills_every_pixel_without_letterboxing(self):
        cache, _ = self.cache(Image.new("RGB", (2, 7), "red"))
        image = cache.image_for(self.screen.geometry(), self.screen)
        self.assertEqual((image.width(), image.height()), (16, 12))
        self.assertEqual(self.rgb(image, 0, 0), (255, 0, 0))
        self.assertEqual(self.rgb(image, 15, 11), (255, 0, 0))

    def test_fit_preserves_aspect_ratio_and_background_bars(self):
        screen = Screen(rectangle=(0, 0, 12, 12))
        cache, _ = self.cache(Image.new("RGB", (12, 6), "red"), "fit", screen)
        image = cache.image_for(screen.geometry(), screen)
        self.assertEqual(self.rgb(image, 6, 1), (0, 0, 255))
        self.assertEqual(self.rgb(image, 6, 6), (255, 0, 0))
        self.assertEqual(self.rgb(image, 6, 11), (0, 0, 255))

    def test_fill_crops_center_without_stretching_side_stripes(self):
        source = Image.new("RGB", (12, 6), "red")
        source.paste("green", (0, 0, 3, 6))
        source.paste("blue", (9, 0, 12, 6))
        screen = Screen(rectangle=(0, 0, 6, 6))
        cache, _ = self.cache(source, "fill", screen)
        image = cache.image_for(screen.geometry(), screen)
        self.assertEqual(self.rgb(image, 0, 3), (255, 0, 0))
        self.assertEqual(self.rgb(image, 5, 3), (255, 0, 0))

    def test_center_uses_original_pixel_size_and_centers_image(self):
        cache, _ = self.cache(Image.new("RGB", (8, 4), "red"), "center")
        image = cache.image_for(self.screen.geometry(), self.screen)
        self.assertEqual(self.rgb(image, 1, 1), (0, 0, 255))
        self.assertEqual(self.rgb(image, 8, 6), (255, 0, 0))
        self.assertEqual(self.rgb(image, 14, 10), (0, 0, 255))

    def test_tile_repeats_source_pixels_and_aligns_card_to_global_position(self):
        source = Image.new("RGB", (2, 2), "red")
        source.putpixel((1, 0), (0, 0, 255))
        source.putpixel((0, 1), (0, 255, 0))
        cache, _ = self.cache(source, "tile")
        image = cache.image_for(QRect(1, 0, 5, 4), self.screen)
        self.assertEqual(self.rgb(image, 0, 0), (0, 0, 255))
        self.assertEqual(self.rgb(image, 1, 0), (255, 0, 0))
        self.assertEqual(self.rgb(image, 2, 0), (0, 0, 255))
        self.assertEqual(self.rgb(image, 1, 1), (0, 255, 0))

    def test_card_sampling_follows_wallpaper_not_card_local_origin(self):
        source = Image.new("RGB", (16, 12), "red")
        source.paste("blue", (8, 0, 16, 12))
        cache, _ = self.cache(source)
        left = cache.image_for(QRect(0, 0, 4, 4), self.screen)
        right = cache.image_for(QRect(12, 0, 4, 4), self.screen)
        self.assertEqual(self.rgb(left, 1, 1), (255, 0, 0))
        self.assertEqual(self.rgb(right, 1, 1), (0, 0, 255))

    def test_span_uses_one_physical_virtual_canvas_across_monitors(self):
        source = Image.new("RGB", (20, 10), "red")
        source.paste("blue", (10, 0, 20, 10))
        filename = self.source("span", source)
        left, right = Screen("left", (-10, 0, 10, 10)), Screen("right", (0, 0, 10, 10))
        monitors = (WallpaperMonitor("left", (-10, 0, 10, 10), filename),
                    WallpaperMonitor("right", (0, 0, 10, 10), filename))
        state = WallpaperState(filename, "span", monitors, backend="synthetic")
        cache = WallpaperCache(0, state_reader=lambda: state,
                               screens_provider=lambda: [left, right])
        cache.refresh()
        image = cache.image_for(QRect(-10, 0, 20, 10), right)
        self.assertEqual(self.rgb(image, 2, 4), (255, 0, 0))
        self.assertEqual(self.rgb(image, 17, 4), (0, 0, 255))
        self.assertEqual(len(cache._projections), 1)

    def test_mixed_dpi_negative_origin_and_per_monitor_images(self):
        red = self.source("red", Image.new("RGB", (8, 8), "red"))
        blue = self.source("blue", Image.new("RGB", (8, 8), "blue"))
        left, right = Screen("left", (-100, 0, 100, 100)), Screen("right", (0, 0, 100, 100), 2)
        monitors = (WallpaperMonitor("left", (-100, 0, 100, 100), red),
                    WallpaperMonitor("right", (0, 0, 200, 200), blue))
        state = WallpaperState(red, "stretch", monitors, backend="synthetic")
        cache = WallpaperCache(0, state_reader=lambda: state,
                               screens_provider=lambda: [left, right])
        cache.refresh()
        image = cache.image_for(QRect(-10, 20, 20, 10), right)
        self.assertEqual((image.width(), image.height(), image.devicePixelRatio()), (40, 20, 2))
        self.assertEqual(self.rgb(image, 5, 10), (255, 0, 0))
        self.assertEqual(self.rgb(image, 35, 10), (0, 0, 255))

    def test_unchanged_refresh_reuses_decode_and_blur_and_has_no_implicit_poll(self):
        cache, reader = self.cache(Image.new("RGB", (16, 12), "red"), blur_radius=4)
        with patch("widget_wallpaper.Image.open", wraps=Image.open) as opened, \
                patch("widget_wallpaper.ImageFilter.GaussianBlur", wraps=ImageFilter.GaussianBlur) as blur:
            self.assertFalse(cache.refresh())
            cache.image_for(QRect(0, 0, 4, 4), self.screen)
            cache.image_for(QRect(5, 5, 4, 4), self.screen)
        opened.assert_not_called()
        self.assertEqual(blur.call_count, 1)
        self.assertEqual(reader.call_count, 2)

    def test_blur_reduces_sharp_wallpaper_edges(self):
        source = Image.new("RGB", (16, 12), "black")
        source.paste("white", (8, 0, 16, 12))
        cache, _ = self.cache(source, blur_radius=3)
        image = cache.image_for(self.screen.geometry(), self.screen)
        self.assertGreater(image.pixelColor(7, 6).red(), 10)
        self.assertLess(image.pixelColor(8, 6).red(), 245)

    def test_projection_is_bounded_while_card_output_keeps_requested_dpi(self):
        screen = Screen(rectangle=(0, 0, 8000, 4000), dpr=2)
        cache, _ = self.cache(Image.new("RGB", (64, 32), "red"), screen=screen,
                              max_dimension=64)
        image = cache.image_for(QRect(100, 100, 80, 40), screen)
        self.assertEqual((image.width(), image.height()), (160, 80))
        self.assertLessEqual(max(next(iter(cache._projections.values())).size), 64)

    def test_metadata_or_file_change_invalidates_cached_projection(self):
        cache, reader = self.cache(Image.new("RGB", (16, 12), "red"))
        cache.image_for(QRect(0, 0, 4, 4), self.screen)
        state = reader.return_value
        reader.return_value = replace(state, mode="center")
        self.assertTrue(cache.refresh())
        self.assertEqual(len(cache._projections), 0)
        before = os.stat(state.path)
        os.utime(state.path, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
        self.assertTrue(cache.refresh())

    def test_missing_or_unreadable_wallpaper_returns_none_without_private_path_error(self):
        private = str(self.folder / "private-wallpaper-that-does-not-exist.jpg")
        state = WallpaperState(private, backend="synthetic")
        cache = WallpaperCache(state_reader=lambda: state)
        cache.refresh()
        self.assertFalse(cache.available)
        self.assertIsNone(cache.image_for(QRect(0, 0, 4, 4), self.screen))
        self.assertNotIn(private, cache.last_error)

    def test_provider_failure_resolves_to_fallback(self):
        cache = WallpaperCache(state_reader=Mock(side_effect=OSError("unavailable")))
        self.assertFalse(cache.refresh())
        self.assertFalse(cache.available)
        self.assertEqual(cache.backend, "unavailable")
        self.assertIsNone(cache.image_for(QRect(0, 0, 4, 4), self.screen))

    def test_runtime_sampler_does_not_write_or_export_images(self):
        cache, _ = self.cache(Image.new("RGB", (8, 8), "red"))
        before = sorted(path.name for path in self.folder.iterdir())
        with patch.object(Image.Image, "save", side_effect=AssertionError("runtime export forbidden")):
            cache.image_for(QRect(1, 1, 4, 4), self.screen)
            cache.refresh()
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), before)

    def test_transparent_wallpaper_pixels_use_desktop_background_color(self):
        source = Image.new("RGBA", (8, 8), (255, 0, 0, 0))
        source.paste((255, 0, 0, 255), (2, 2, 6, 6))
        cache, _ = self.cache(source, background=(0, 255, 0))
        image = cache.image_for(self.screen.geometry(), self.screen)
        self.assertEqual(self.rgb(image, 0, 0), (0, 255, 0))
        self.assertGreater(image.pixelColor(8, 6).red(), 220)
        self.assertLess(image.pixelColor(8, 6).green(), 35)

    def test_tile_phase_remains_continuous_across_negative_monitor_origin(self):
        source = Image.new("RGB", (3, 1), "red")
        source.putpixel((1, 0), (0, 255, 0))
        source.putpixel((2, 0), (0, 0, 255))
        filename = self.source("tile-phase", source)
        left, right = Screen("left", (-5, 0, 5, 4)), Screen("right", (0, 0, 5, 4))
        monitors = (WallpaperMonitor("left", (-5, 0, 5, 4), filename),
                    WallpaperMonitor("right", (0, 0, 5, 4), filename))
        state = WallpaperState(filename, "tile", monitors, backend="synthetic")
        cache = WallpaperCache(0, state_reader=lambda: state,
                               screens_provider=lambda: [left, right])
        cache.refresh()
        image = cache.image_for(QRect(-1, 1, 2, 2), right)
        self.assertEqual(self.rgb(image, 0, 0), (0, 255, 0))
        self.assertEqual(self.rgb(image, 1, 0), (0, 0, 255))

    def test_corrupt_wallpaper_file_gracefully_uses_no_image(self):
        filename = self.folder / "broken.png"
        filename.write_bytes(b"not an image")
        state = WallpaperState(str(filename), backend="synthetic")
        cache = WallpaperCache(state_reader=lambda: state)
        cache.refresh()
        self.assertFalse(cache.available)
        self.assertIsNone(cache.image_for(QRect(0, 0, 4, 4), self.screen))
    def test_invalid_dpr_or_empty_request_returns_none(self):
        cache, _ = self.cache(Image.new("RGB", (8, 8), "red"))
        self.assertIsNone(cache.image_for(QRect(), self.screen))
        self.assertIsNone(cache.image_for(QRect(0, 0, 4, 4), self.screen, dpr=0))
        self.assertIsNone(cache.image_for(QRect(0, 0, 4, 4), self.screen, dpr=float("nan")))


class NativeMetadataTests(unittest.TestCase):
    def test_non_windows_skips_every_windows_api(self):
        with patch("widget_wallpaper.sys.platform", "linux"), \
                patch("widget_wallpaper._read_windows_spi") as spi, \
                patch("widget_wallpaper._read_windows_com") as com:
            state = read_wallpaper_state()
        self.assertEqual(state.backend, "unavailable")
        spi.assert_not_called()
        com.assert_not_called()

    def test_com_is_preferred_but_spi_path_is_retained_when_global_com_path_empty(self):
        spi = WallpaperState("synthetic-spi.png", "center", backend="spi")
        monitor = WallpaperMonitor("main", (0, 0, 100, 100), "synthetic-monitor.png")
        com = WallpaperState("", "fill", (monitor,), backend="idesktopwallpaper")
        with patch("widget_wallpaper.sys.platform", "win32"), \
                patch("widget_wallpaper._read_windows_spi", return_value=spi), \
                patch("widget_wallpaper._read_windows_com", return_value=com):
            state = read_wallpaper_state()
        self.assertEqual(state.path, spi.path)
        self.assertEqual(state.monitors, (monitor,))
        self.assertEqual(state.mode, "fill")
        self.assertEqual(state.backend, "idesktopwallpaper")

    def test_com_failure_uses_spi_without_changing_system_settings(self):
        spi = WallpaperState("synthetic.png", "fit", backend="spi")
        with patch("widget_wallpaper.sys.platform", "win32"), \
                patch("widget_wallpaper._read_windows_spi", return_value=spi), \
                patch("widget_wallpaper._read_windows_com", side_effect=OSError("COM unavailable")):
            self.assertEqual(read_wallpaper_state(), spi)

    def test_spi_reads_registry_with_key_read_and_never_calls_a_setter(self):
        import widget_wallpaper

        class Key(AbstractContextManager):
            def __exit__(self, *_args):
                return False

        opened = Mock(return_value=Key())
        registry = types.SimpleNamespace(HKEY_CURRENT_USER=object(), KEY_READ=0x20019,
                                         OpenKey=opened,
                                         QueryValueEx=Mock(side_effect=lambda _key, name:
                                                          ({"WallpaperStyle": "22", "TileWallpaper": "0",
                                                            "WallPaper": "registry.png"}[name], 1)))
        user = Mock()
        user.SystemParametersInfoW.side_effect = lambda action, size, buffer, flags: (
            setattr(buffer, "value", "synthetic-spi.png") or True)
        user.GetSysColor.return_value = 0
        with patch.dict(sys.modules, {"winreg": registry}), \
                patch("widget_wallpaper.ctypes.WinDLL", return_value=user, create=True), \
                patch("widget_wallpaper._native_monitors", return_value=()):
            state = widget_wallpaper._read_windows_spi()
        self.assertEqual(state.mode, "span")
        self.assertEqual(state.path, "synthetic-spi.png")
        self.assertEqual(opened.call_args.args[-1], registry.KEY_READ)
        self.assertEqual(user.SystemParametersInfoW.call_args.args[0], 0x0073)
        self.assertEqual(user.SystemParametersInfoW.call_args.args[-1], 0)


if __name__ == "__main__":
    unittest.main()

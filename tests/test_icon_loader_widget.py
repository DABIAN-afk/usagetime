import unittest
from concurrent.futures import Future
from unittest.mock import Mock, patch

from PIL import Image
from icon_loader import IconLoader


class WidgetIconRequestTests(unittest.TestCase):
    def setUp(self):
        self.pool_patch = patch('icon_loader.ThreadPoolExecutor')
        self.pool = self.pool_patch.start().return_value
        self.addCleanup(self.pool_patch.stop)
        self.futures = []
        def submit(*args):
            future = Future()
            self.futures.append(future)
            return future
        self.pool.submit.side_effect = submit
        self.loader = IconLoader()
        self.addCleanup(self.loader.shutdown)

    def test_default_24px_preserves_original_key_and_worker_call(self):
        key = self.loader.request('editor.exe', 'Editor', 'C:/Example/editor.exe')
        self.assertEqual(key, 'editor.exe|C:/Example/editor.exe')
        self.pool.submit.assert_called_once_with(self.loader._load, 'editor.exe', 'Editor', 'C:/Example/editor.exe')
        self.assertEqual(self.loader.request('editor.exe', 'Editor', 'C:/Example/editor.exe', size=24), key)
        self.assertEqual(self.pool.submit.call_count, 1)

    def test_default_and_large_or_dpr_requests_do_not_conflict(self):
        keys = [self.loader.request('editor.exe', 'Editor', 'C:/Example/editor.exe', size=size)
                for size in (24, 64, 128)]
        self.assertEqual(len(set(keys)), 3)
        self.assertEqual(keys[1], 'editor.exe|C:/Example/editor.exe|size=64')
        self.assertEqual(keys[2], 'editor.exe|C:/Example/editor.exe|size=128')
        self.pool.submit.assert_any_call(self.loader._load, 'editor.exe', 'Editor', 'C:/Example/editor.exe', 64)
        self.pool.submit.assert_any_call(self.loader._load, 'editor.exe', 'Editor', 'C:/Example/editor.exe', 128)
        self.assertEqual(self.loader.request('editor.exe', 'Editor', 'C:/Example/editor.exe', 64), keys[1])
        self.assertEqual(self.pool.submit.call_count, 3)

    def test_completed_signal_still_contains_key_and_original_pil_image(self):
        received = []
        self.loader.loaded.connect(lambda key, image: received.append((key, image)))
        key = self.loader.request('editor.exe', 'Editor', '', size=64)
        image = Image.new('RGBA', (64, 64), '#3677D7')
        self.futures[0].set_result(image)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0][0], key)
        self.assertIs(received[0][1], image)
        self.assertIn(key, self.loader._pending)
        self.loader.acknowledge(key)
        self.assertNotIn(key, self.loader._pending)
        self.loader.request('editor.exe', 'Editor', '', size=64)
        self.assertEqual(self.pool.submit.call_count, 2)

    def test_cancellation_does_not_emit_or_log_an_error(self):
        received, failed = [], []
        self.loader.failed.connect(failed.append)
        self.loader.loaded.connect(lambda *args: received.append(args))
        self.loader.request('editor.exe', 'Editor', '', size=64)
        with patch('icon_loader.logging.getLogger') as logger:
            self.futures[0].cancel()
        self.assertEqual(received, [])
        self.assertEqual(failed, [])
        self.assertEqual(self.loader._pending, set())
        logger.assert_not_called()

    def test_exception_releases_key_and_same_key_can_retry_then_succeed(self):
        failed, loaded = [], []
        self.loader.failed.connect(failed.append)
        self.loader.loaded.connect(lambda key, image: loaded.append((key, image)))
        key = self.loader.request('editor.exe', 'Editor', '', size=64)
        with patch('icon_loader.logging.getLogger') as logger:
            self.futures[0].set_exception(OSError('temporary extraction failure'))
        logger.return_value.exception.assert_called_once()
        self.assertEqual(failed, [key])
        self.assertEqual(loaded, [])
        self.assertNotIn(key, self.loader._pending)
        retry_key = self.loader.request('editor.exe', 'Editor', '', size=64)
        self.assertEqual(retry_key, key)
        self.assertEqual(self.pool.submit.call_count, 2)
        image = Image.new('RGBA', (64, 64), '#3677D7')
        self.futures[1].set_result(image)
        self.assertEqual(loaded, [(key, image)])
        self.assertEqual(failed, [key])
        # Success retains the existing receiver-acknowledgement contract.
        self.assertIn(key, self.loader._pending)
        self.loader.acknowledge(key)
        self.assertNotIn(key, self.loader._pending)

    def test_none_result_releases_legacy_key_and_allows_default_retry(self):
        failed, loaded = [], []
        self.loader.failed.connect(failed.append)
        self.loader.loaded.connect(lambda key, image: loaded.append((key, image)))
        key = self.loader.request('editor.exe', 'Editor', 'C:/Example/editor.exe')
        with patch('icon_loader.logging.getLogger') as logger:
            self.futures[0].set_result(None)
        logger.return_value.warning.assert_called_once()
        logger.return_value.exception.assert_not_called()
        self.assertEqual(key, 'editor.exe|C:/Example/editor.exe')
        self.assertEqual(failed, [key])
        self.assertEqual(loaded, [])
        self.assertNotIn(key, self.loader._pending)
        self.assertEqual(self.loader.request('editor.exe', 'Editor', 'C:/Example/editor.exe', size=24), key)
        self.assertEqual(self.pool.submit.call_count, 2)
        self.pool.submit.assert_called_with(self.loader._load, 'editor.exe', 'Editor', 'C:/Example/editor.exe')
        image = Image.new('RGBA', (24, 24), 'blue')
        self.futures[1].set_result(image)
        self.assertEqual(loaded, [(key, image)])
        self.assertEqual(failed, [key])
    def test_invalid_sizes_do_not_submit_background_work(self):
        for size in (0, -1, True, 32.5, '64'):
            with self.subTest(size=size), self.assertRaises((ValueError, TypeError)):
                self.loader.request('editor.exe', 'Editor', '', size=size)
        self.pool.submit.assert_not_called()
        self.assertEqual(self.loader._pending, set())

    def test_shutdown_still_waits_and_cancels_pending_work(self):
        self.loader.shutdown()
        self.pool.shutdown.assert_called_with(wait=True, cancel_futures=True)


class WidgetIconWorkerTests(unittest.TestCase):
    def test_worker_resolves_requested_size_inside_com_lifetime(self):
        expected = Image.new('RGBA', (96, 96), 'blue')
        with (patch('pythoncom.CoInitialize') as initialize,
              patch('pythoncom.CoUninitialize') as uninitialize,
              patch('icons.get_icon', return_value=expected) as get_icon):
            actual = IconLoader._load('editor.exe', 'Editor', 'C:/Example/editor.exe', size=96)
        self.assertIs(actual, expected)
        initialize.assert_called_once_with()
        uninitialize.assert_called_once_with()
        get_icon.assert_called_once_with('editor.exe', 'Editor', size=96, exe_path='C:/Example/editor.exe')

    def test_legacy_worker_defaults_to_24px(self):
        with (patch('pythoncom.CoInitialize'), patch('pythoncom.CoUninitialize'),
              patch('icons.get_icon', return_value=object()) as get_icon):
            IconLoader._load('editor.exe', 'Editor', '')
        get_icon.assert_called_once_with('editor.exe', 'Editor', size=24, exe_path='')

    def test_com_is_uninitialized_when_extraction_fails(self):
        with (patch('pythoncom.CoInitialize'), patch('pythoncom.CoUninitialize') as uninitialize,
              patch('icons.get_icon', side_effect=OSError('extraction failed'))):
            with self.assertRaisesRegex(OSError, 'extraction failed'):
                IconLoader._load('editor.exe', 'Editor', '', size=64)
        uninitialize.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()

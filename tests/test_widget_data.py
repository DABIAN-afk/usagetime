import unittest
from dataclasses import FrozenInstanceError
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

from widget_data import WidgetSnapshotProvider


def app(name, seconds):
    return {'app_name': name + '.exe', 'display_name': name,
            'exe_path': 'C:/Example/' + name + '.exe', 'total_seconds': seconds}


class WidgetSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.clock = 100.0
        self.day = date(2026, 10, 26)
        self.monitor = SimpleNamespace(revision=1, is_paused=False, last_error=None,
                                       start=Mock(), checkpoint=Mock(), clear_data=Mock())
        self.reader = Mock(return_value=[app('Editor', 120), app('Browser', 60)])
        self.provider = WidgetSnapshotProvider(self.monitor, stats_reader=self.reader,
                                               today=lambda: self.day, monotonic=lambda: self.clock)

    def test_total_uses_all_rows_and_top_four_are_sorted(self):
        self.reader.return_value = [app('A', 10), app('B', 50), app('C', 20),
                                    app('D', 40), app('E', 60), app('F', 30)]
        snapshot = self.provider.get_snapshot()
        self.assertEqual(snapshot.total_seconds, 210)
        self.assertEqual([item.app_name for item in snapshot.apps], ['E.exe', 'B.exe', 'D.exe', 'F.exe'])
        self.assertEqual(snapshot.apps[0].display_name, 'E')
        self.assertEqual(snapshot.apps[0].exe_path, 'C:/Example/E.exe')
        self.reader.assert_called_once_with('2026-10-26')
        self.monitor.start.assert_not_called()
        self.monitor.checkpoint.assert_not_called()

    def test_cached_duration_does_not_grow_with_wall_clock(self):
        first = self.provider.get_snapshot()
        self.clock += 4.9
        self.assertIs(self.provider.get_snapshot(), first)
        self.assertEqual(first.total_seconds, 180)
        self.reader.assert_called_once()
        self.monitor.checkpoint.assert_not_called()

    def test_five_second_fallback_covers_rules_without_revision_changes(self):
        self.provider.get_snapshot()
        self.reader.return_value = [app('Merged', 180)]
        self.clock += 4.999
        self.assertEqual(len(self.provider.get_snapshot().apps), 2)
        self.clock += 0.001
        refreshed = self.provider.get_snapshot()
        self.assertEqual(len(refreshed.apps), 1)
        self.assertEqual(refreshed.apps[0].app_name, 'Merged.exe')
        self.assertEqual(refreshed.revision, 1)
        self.assertEqual(self.reader.call_count, 2)

    def test_midnight_refreshes_even_when_paused_and_revision_is_unchanged(self):
        self.monitor.is_paused = True
        yesterday = self.provider.get_snapshot()
        self.day = date(2026, 10, 27)
        self.reader.return_value = []
        today = self.provider.get_snapshot()
        self.assertEqual(today.day, '2026-10-27')
        self.assertEqual(today.total_seconds, 0)
        self.assertEqual(today.apps, ())
        self.assertTrue(today.paused)
        self.assertEqual(today.revision, yesterday.revision)
        self.assertEqual(self.reader.call_args.args, ('2026-10-27',))

    def test_pause_and_error_state_are_live_without_another_query(self):
        self.provider.get_snapshot()
        self.monitor.is_paused = True
        self.monitor.last_error = '记录暂未保存'
        snapshot = self.provider.get_snapshot()
        self.assertTrue(snapshot.paused)
        self.assertEqual(snapshot.last_error, '记录暂未保存')
        self.assertEqual(snapshot.error, snapshot.last_error)
        self.reader.assert_called_once()

    def test_clear_revision_publishes_empty_data_and_keeps_paused_state(self):
        self.monitor.is_paused = True
        self.provider.get_snapshot()
        self.monitor.revision += 1
        self.reader.return_value = []
        snapshot = self.provider.get_snapshot()
        self.assertEqual(snapshot.apps, ())
        self.assertEqual(snapshot.total_seconds, 0)
        self.assertTrue(snapshot.paused)
        self.monitor.clear_data.assert_not_called()

    def test_read_failure_preserves_complete_snapshot_and_does_not_consume_revision(self):
        previous = self.provider.get_snapshot()
        self.monitor.revision = 3
        self.monitor.is_paused = True
        self.monitor.last_error = '磁盘写入失败'
        self.reader.side_effect = OSError('database locked')
        failed = self.provider.get_snapshot()
        self.assertEqual((failed.day, failed.total_seconds, failed.apps, failed.revision),
                         (previous.day, previous.total_seconds, previous.apps, previous.revision))
        self.assertTrue(failed.paused)
        self.assertEqual(failed.last_error, '磁盘写入失败')
        self.assertIn('database locked', failed.read_error)
        self.reader.side_effect = None
        self.reader.return_value = [app('Recovered', 240)]
        recovered = self.provider.get_snapshot()
        self.assertEqual(recovered.revision, 3)
        self.assertEqual(recovered.total_seconds, 240)
        self.assertIsNone(recovered.read_error)
        self.assertEqual(self.reader.call_count, 3)

    def test_midnight_read_failure_keeps_old_day_and_retries_new_day(self):
        self.provider.get_snapshot()
        self.day = date(2026, 10, 27)
        self.reader.side_effect = OSError('locked')
        self.assertEqual(self.provider.get_snapshot().day, '2026-10-26')
        self.reader.side_effect = None
        self.reader.return_value = []
        self.assertEqual(self.provider.get_snapshot().day, '2026-10-27')
        self.assertEqual(self.reader.call_args.args, ('2026-10-27',))

    def test_initial_read_failure_is_retried_without_a_revision_change(self):
        self.reader.side_effect = OSError('locked')
        first = self.provider.get_snapshot()
        self.assertEqual(first.revision, -1)
        self.assertEqual(first.total_seconds, 0)
        self.reader.side_effect = None
        second = self.provider.get_snapshot()
        self.assertEqual(second.total_seconds, 180)
        self.assertEqual(second.revision, 1)
        self.assertIsNone(second.read_error)

    def test_failed_explicit_refresh_also_stays_invalidated(self):
        self.provider.get_snapshot()
        self.reader.side_effect = OSError('locked')
        self.provider.force_refresh()
        self.reader.side_effect = None
        self.reader.return_value = []
        self.assertEqual(self.provider.get_snapshot().apps, ())
        self.assertEqual(self.reader.call_count, 3)

    def test_revision_changed_during_query_is_not_swallowed(self):
        def commit_during_read(day):
            self.monitor.revision += 1
            return [app('Editor', 200)]
        self.reader.side_effect = commit_during_read
        first = self.provider.get_snapshot()
        self.assertEqual(first.revision, 1)
        self.assertEqual(self.monitor.revision, 2)
        self.reader.side_effect = None
        self.provider.get_snapshot()
        self.assertEqual(self.reader.call_count, 2)

    def test_invalidate_and_force_refresh_have_explicit_semantics(self):
        self.provider.get_snapshot()
        self.provider.invalidate()
        self.assertEqual(self.reader.call_count, 1)
        self.provider.get_snapshot()
        self.provider.force_refresh()
        self.provider.get_snapshot(force_refresh=True)
        self.assertEqual(self.reader.call_count, 4)

    def test_published_rows_are_copied_and_immutable(self):
        snapshot = self.provider.get_snapshot()
        self.reader.return_value[0]['total_seconds'] = 999
        self.assertEqual(snapshot.apps[0].total_seconds, 120)
        with self.assertRaises(FrozenInstanceError):
            snapshot.apps[0].total_seconds = 999
        with self.assertRaises(FrozenInstanceError):
            snapshot.total_seconds = 999

    def test_invalid_reader_data_is_failure_not_a_partial_publish(self):
        previous = self.provider.get_snapshot()
        self.reader.return_value = [app('Valid', 100), app('Invalid', float('nan'))]
        self.monitor.revision += 1
        snapshot = self.provider.get_snapshot()
        self.assertEqual(snapshot.total_seconds, previous.total_seconds)
        self.assertEqual(snapshot.apps, previous.apps)
        self.assertEqual(snapshot.revision, previous.revision)
        self.assertIsNotNone(snapshot.read_error)

    def test_fallback_cannot_be_disabled_or_exceed_five_seconds(self):
        for value in (0, -1, 5.01, float('nan'), float('inf')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                WidgetSnapshotProvider(self.monitor, stats_reader=self.reader, fallback_interval=value)


if __name__ == '__main__':
    unittest.main()

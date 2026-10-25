import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

import storage
from monitor import WindowMonitor

APP = (1, "example.exe", "", "C:/example.exe")
NONE = (None, None, None, None)


class MonitorReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.setting = patch("monitor.get_setting", return_value="300")
        self.setting.start()
        self.addCleanup(self.setting.stop)

    def test_excluded_foreground_closes_old_app(self):
        m = WindowMonitor()
        m._sample(100, 0, 0, APP)
        m._sample(101, 1, 0, NONE)
        m._sample(102, 2, 0, NONE)
        self.assertIsNone(m._last_app)
        self.assertEqual(sum(f["duration"] for f in m._buffer), 1)

    def test_short_visits_are_not_discarded(self):
        m = WindowMonitor()
        m._sample(100, 0, 0, APP)
        m._sample(100.2, .2, 0, NONE)
        self.assertAlmostEqual(m._buffer[0]["duration"], .2)

    def test_sleep_then_immediate_input_does_not_count_sleep(self):
        m = WindowMonitor()
        m._sample(100, 0, 0, APP)
        m._sample(101, 1, 0, APP)
        m._sample(3700, 3600, 0, APP)
        self.assertEqual(m._buffer[0]["duration"], 1)
        self.assertEqual(m._last_start, 3700)

    def test_wall_clock_jump_does_not_inflate_time(self):
        m = WindowMonitor()
        m._sample(100, 0, 0, APP)
        m._sample(101, 1, 0, APP)
        m._sample(3702, 2, 0, APP)
        self.assertEqual(m._buffer[0]["duration"], 1)
        self.assertEqual(m._last_start, 3702)

    def test_clock_rollback_never_creates_negative_fragment(self):
        m = WindowMonitor()
        m._sample(100, 0, 0, APP)
        m._sample(101, 1, 0, APP)
        m._sample(50, 2, 0, APP)
        m._sample(51, 3, 0, NONE)
        self.assertEqual([f["duration"] for f in m._buffer], [1, 1])

    def test_idle_threshold_cuts_active_interval(self):
        m = WindowMonitor()
        m._sample(100, 0, 298, APP)
        m._sample(101, 1, 299, APP)
        m._sample(102, 2, 300, APP)
        m._sample(103, 3, 301, APP)
        self.assertEqual(m._buffer[0]["duration"], 2)
        self.assertIsNone(m._last_app)

    @patch("monitor.record_fragments_batch")
    def test_failed_batch_is_retried_without_duplicate_consumption(self, write):
        m = WindowMonitor()
        m._sample(100, 0, 0, APP)
        m._flush_current(102)
        write.side_effect = OSError("disk full")
        self.assertFalse(m._flush_to_db())
        self.assertEqual(len(m._buffer), 1)
        self.assertIsNotNone(m.last_error)
        write.side_effect = None
        self.assertTrue(m._flush_to_db())
        self.assertEqual(m._buffer, [])
        self.assertIsNone(m.last_error)
        m._flush_current(103)
        self.assertEqual(m._buffer[0]["duration"], 1)

    @patch("monitor.record_fragments_batch")
    @patch("monitor._get_idle_seconds", return_value=0)
    def test_paused_stop_does_not_count_or_duplicate_paused_time(self, idle, write):
        m = WindowMonitor()
        m._sample(100, 10, 0, APP)
        m._sample(101, 11, 0, APP)
        with patch("monitor.time.time", return_value=102), patch(
            "monitor.time.monotonic", return_value=12
        ):
            m.pause()
        with patch("monitor.time.time", return_value=200):
            m.stop()
        self.assertEqual(write.call_count, 1)
        self.assertEqual(write.call_args.args[0][0]["duration"], 2)

    @patch("monitor.clear_all_data", side_effect=OSError("locked"))
    def test_failed_clear_keeps_pending_and_active_data(self, clear):
        m = WindowMonitor()
        m._sample(100, 0, 0, APP)
        m._flush_current(101)
        with self.assertRaises(OSError):
            m.clear_data()
        self.assertEqual(len(m._buffer), 1)
        self.assertEqual(m._last_app, "example.exe")


class StorageReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        old = storage.DB_PATH
        self.addCleanup(setattr, storage, "DB_PATH", old)
        storage.DB_PATH = os.path.join(self.temp.name, "usage.db")
        storage.init_db()

    def record(self, start, end, app="example.exe"):
        storage.record_fragment(
            app, "Example", "C:/" + app, start, end, 0
        )

    def test_clear_also_discards_monitor_pending_and_active_interval(self):
        m = WindowMonitor()
        m._sample(100, 0, 0, APP)
        m._flush_current(101)
        m.clear_data()
        self.assertEqual(m._buffer, [])
        self.assertIsNone(m._last_app)
        self.assertTrue(m._flush_to_db())
        self.assertEqual(storage.get_daily_total(), 0)

    def test_migration_rebuilds_day_total_and_preserves_backup(self):
        self.record("2026-10-18T10:00:00", "2026-10-18T10:01:00")
        with closing(sqlite3.connect(storage.DB_PATH)) as conn:
            conn.execute("DROP TABLE app_usage")
            conn.execute("CREATE TABLE app_usage(date TEXT,app_name TEXT,duration REAL)")
            conn.execute("INSERT INTO app_usage VALUES ('2026-10-18','example.exe',60)")
            conn.execute("PRAGMA user_version=0")
            conn.commit()
        storage.init_db()
        self.assertEqual(storage.get_daily_total("2026-10-18"), 60)
        self.assertEqual(sum(storage.get_hourly_stats("2026-10-18")), 60)
        self.assertTrue(os.path.exists(storage.DB_PATH + ".pre-v2.bak"))

    def test_summary_only_legacy_days_are_retained(self):
        with closing(sqlite3.connect(storage.DB_PATH)) as conn:
            conn.execute("DROP TABLE app_usage")
            conn.execute("CREATE TABLE app_usage(date TEXT,app_name TEXT,duration REAL)")
            conn.execute("INSERT INTO app_usage VALUES ('2026-10-18','example.exe',60)")
            conn.execute("PRAGMA user_version=0")
            conn.commit()
        storage.init_db()
        detail = storage.get_app_day_details("example.exe", "2026-10-18")
        self.assertEqual(detail["total_seconds"], 60)
        self.assertEqual(detail["missing_detail_seconds"], 60)
        self.assertEqual(detail["sessions"], [])

    def test_touching_chunks_merge_but_idle_gaps_remain_separate(self):
        for start, end in [
            ("10:00:00", "10:00:05"), ("10:00:05", "10:00:10"),
            ("11:00:00", "11:02:00"),
        ]:
            self.record("2026-10-18T" + start, "2026-10-18T" + end)
        details = storage.get_app_day_details("example.exe", "2026-10-18")
        self.assertEqual(details["total_seconds"], 130)
        self.assertEqual([s["duration_seconds"] for s in details["sessions"]], [10, 120])
        self.assertEqual(sum(details["hourly"]), 130)
        self.assertEqual(storage.get_stats("2026-10-18")[0]["session_count"], 2)

    def test_other_apps_split_visits(self):
        self.record("2026-10-18T10:00:00", "2026-10-18T10:00:05")
        self.record("2026-10-18T10:00:05", "2026-10-18T10:00:06", "other.exe")
        self.record("2026-10-18T10:00:06", "2026-10-18T10:00:10")
        details = storage.get_app_day_details("example.exe", "2026-10-18")
        self.assertEqual(len(details["sessions"]), 2)
        self.assertEqual(details["total_seconds"], 9)

    def test_app_day_details_split_at_midnight_and_hours(self):
        self.record("2026-10-17T23:59:50", "2026-10-18T00:00:10")
        self.assertEqual(storage.get_app_day_details(
            "example.exe", "2026-10-18"
        )["total_seconds"], 10)
        self.record("2026-10-18T10:59:50", "2026-10-18T11:00:10")
        detail = storage.get_app_day_details("example.exe", "2026-10-18")
        self.assertEqual(detail["hourly"][10:12], [10, 10])

    def test_merged_alias_days_are_union_not_maximum(self):
        self.record("2026-10-17T10:00:00", "2026-10-17T10:01:00", "hpeesofde.exe")
        self.record("2026-10-18T10:00:00", "2026-10-18T10:01:00", "hpeesofdds.exe")
        self.assertEqual(storage.get_week_app_stats("2026-10-18")[0]["days_used"], 2)
        self.assertEqual(storage.get_app_day_details(
            "hpeesofde.exe", "2026-10-18"
        )["total_seconds"], 60)

    def test_known_apps_include_old_and_ignored_apps_without_today_usage(self):
        self.record("2026-01-01T10:00:00", "2026-01-01T10:01:00")
        storage.add_ignored_app("hidden.exe")
        self.assertEqual(set(storage.get_known_apps()), {"example.exe", "hidden.exe"})

    def test_short_visits_and_totals_have_matching_precision(self):
        self.record("2026-10-18T10:00:00", "2026-10-18T10:00:00.123456")
        d = storage.get_app_day_details("example.exe", "2026-10-18")
        self.assertAlmostEqual(d["total_seconds"], .123456)
        self.assertAlmostEqual(d["total_seconds"], d["detail_seconds"])

    def test_settings_and_exclusion_caches_invalidate_after_change(self):
        self.assertEqual(storage.get_setting("idle_threshold"), "300")
        storage.set_setting("idle_threshold", "600")
        self.assertEqual(storage.get_setting("idle_threshold"), "600")
        self.assertNotIn("x.exe", storage.get_ignored_apps())
        storage.add_ignored_app("x.exe")
        self.assertIn("x.exe", storage.get_ignored_apps())
        storage.remove_ignored_app("x.exe")
        self.assertNotIn("x.exe", storage.get_ignored_apps())

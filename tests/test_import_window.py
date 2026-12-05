"""Tests for atomic, memory-bounded windowed imports."""

import json
import os
import sqlite3
import unittest
import weakref

from sqlitedict import ImportReport, SqliteDict, SqliteImportError
from accessories import norm_file


class Text(str):
    pass


def db_path(name):
    return norm_file(os.path.join("tests", "db", name))


def cleanup_file(path):
    for suffix in ("", "-wal", "-shm", "-journal"):
        try:
            os.remove(path + suffix)
        except OSError:
            pass


def refusing_encode(value):
    if value == "broken":
        raise ValueError("encode refused")
    return value


def tracked_encoder(state):
    alive = state["alive"]

    def encode(value):
        if value == "broken":
            raise ValueError("encode refused")
        text = Text(value)
        alive.append(weakref.ref(text))
        state["high"] = max(state["high"], sum(ref() is not None for ref in alive))
        return text

    return encode


class WindowedImportTest(unittest.TestCase):
    def test_streaming_update_is_committed_atomically_and_memory_bounded(self):
        state = {"alive": [], "high": 0}
        changes = [
            ("base", "new"),
            ("sample1", "ok"),
            ("sample2", "ok"),
            ("extra", "good"),
        ]
        path = db_path("test-import-window-success.sqlite")
        try:
            with SqliteDict(path, encode=tracked_encoder(state),
                            decode=lambda value: value,
                            autocommit=True) as writer:
                writer["base"] = "old"
                writer.commit()
                writer.update(iter(changes))

            with SqliteDict(path, decode=lambda value: value) as reader:
                self.assertEqual(reader["base"], "new")
                self.assertEqual(reader["extra"], "good")

            self.assertLessEqual(state["high"], 2)
        finally:
            cleanup_file(path)

    def test_failure_rolls_back_and_corrected_retry_delivers_everything(self):
        path = db_path("test-import-window-failure.sqlite")
        writer = neighbor = None
        try:
            writer = SqliteDict(path, encode=refusing_encode,
                                decode=lambda value: value, autocommit=True)
            writer["base"] = "old"
            writer.commit()

            neighbor = SqliteDict(path, tablename="neighbor",
                                  encode=json.dumps, decode=json.loads,
                                  autocommit=True)
            neighbor["config"] = {"keep": True}
            neighbor.commit()

            def failing_source():
                yield ("base", "new")
                yield ("sample1", "ok")
                yield ("sample2", "ok")
                yield ("extra", "broken")

            with self.assertRaises(SqliteImportError) as ctx:
                writer.import_items(failing_source(), window_size=2)
            failure = ctx.exception
            self.assertEqual(failure.position, 3)
            self.assertEqual(failure.window, 1)
            self.assertEqual(failure.key, "extra")
            self.assertIsInstance(failure.__cause__, ValueError)
            self.assertTrue(failure.round_id)

            with SqliteDict(path, decode=lambda value: value) as reader:
                self.assertEqual(reader["base"], "old")
                self.assertIsNone(reader.get("sample1"))
                self.assertIsNone(reader.get("extra"))

            raw = sqlite3.connect(path)
            try:
                rows = dict(raw.execute(
                    'SELECT key, value FROM "unnamed"').fetchall())
            finally:
                raw.close()
            self.assertEqual(rows, {"base": "old"})

            def corrected_source():
                yield ("base", "new")
                yield ("sample1", "ok")
                yield ("sample2", "ok")
                yield ("extra", "good")

            report = writer.import_items(
                corrected_source(), window_size=2, round_id="retry-round")
            self.assertIsInstance(report, ImportReport)
            self.assertTrue(report.ok)
            self.assertEqual(report.imported, 4)
            self.assertEqual(report.windows, 2)
            self.assertEqual(report.round_id, "retry-round")

            with SqliteDict(path, decode=lambda value: value) as reader:
                self.assertEqual(reader["base"], "new")
                self.assertEqual(reader["sample1"], "ok")
                self.assertEqual(reader["sample2"], "ok")
                self.assertEqual(reader["extra"], "good")

            with SqliteDict(path, tablename="neighbor",
                            decode=json.loads) as reader:
                self.assertEqual(reader["config"], {"keep": True})
        finally:
            if writer is not None:
                writer.close()
            if neighbor is not None:
                neighbor.close()
            cleanup_file(path)

    def test_report_mode_reports_failed_input_position(self):
        path = db_path("test-import-window-report.sqlite")
        try:
            with SqliteDict(path, encode=refusing_encode,
                            decode=lambda value: value,
                            autocommit=True) as writer:
                writer["base"] = "old"
                writer.commit()
                report = writer.import_items(
                    iter([("a", 1), ("b", "broken")]),
                    window_size=1, raise_on_error=False)
                self.assertFalse(report.committed)
                self.assertFalse(report.ok)
                self.assertEqual(report.failed_position, 1)
                self.assertEqual(report.failed_window, 1)
                self.assertIsInstance(report.error, SqliteImportError)
        finally:
            cleanup_file(path)

    def test_update_with_explicit_window_uses_atomic_path(self):
        path = db_path("test-import-window-update-list.sqlite")
        try:
            with SqliteDict(path, encode=refusing_encode,
                            decode=lambda value: value,
                            autocommit=True) as writer:
                writer["base"] = "old"
                writer.commit()
                with self.assertRaises(SqliteImportError) as ctx:
                    writer.update(
                        [("base", "new"), ("ok", "a"), ("bad", "broken")],
                        window_size=1)
                self.assertEqual(ctx.exception.position, 2)
                self.assertEqual(writer["base"], "old")
                self.assertIsNone(writer.get("ok"))
        finally:
            cleanup_file(path)

    def test_other_connection_sees_only_committed_snapshot_during_import(self):
        path = db_path("test-import-window-isolation.sqlite")
        observed = {}

        def encode(value):
            if value == "hook":
                observer = sqlite3.connect(path, timeout=5)
                try:
                    row = observer.execute(
                        'SELECT value FROM "unnamed" WHERE key = ?',
                        ("base",)).fetchone()
                    observed["base"] = row[0] if row is not None else None
                    observed["count"] = observer.execute(
                        'SELECT COUNT(*) FROM "unnamed"').fetchone()[0]
                finally:
                    observer.close()
            return value

        try:
            with SqliteDict(path, encode=encode, decode=lambda value: value,
                            autocommit=True) as writer:
                writer["base"] = "old"
                writer.commit()

                def source():
                    yield ("base", "new")
                    yield ("w1", "a")
                    yield ("hook-key", "hook")
                    yield ("w3", "b")

                report = writer.import_items(source(), window_size=2)
                self.assertTrue(report.ok)

            self.assertEqual(observed.get("base"), "old")
            self.assertEqual(observed.get("count"), 1)
        finally:
            cleanup_file(path)

    def test_legacy_short_list_update_still_works(self):
        db = SqliteDict()
        try:
            db.update([("a", 1), ("b", 2)])
            db.update({"m": 3})
            db.update(x=10)
            db.commit()
            self.assertEqual(
                sorted(db.items()),
                [("a", 1), ("b", 2), ("m", 3), ("x", 10)])
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()

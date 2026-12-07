"""Tests for the shared-commit Transaction across multiple SqliteDict tables."""
import os
import sqlite3
import tempfile
import time
import unittest
from unittest import mock

import sqlitedict
from sqlitedict import SqliteDict, Transaction, atomic_update


class FailingEncoder(Exception):
    """Raised by an encoder that refuses to accept a value."""


def reject_new_versions(value):
    if isinstance(value, str) and value.startswith('v2'):
        raise FailingEncoder('encoder refuses %r' % value)
    return sqlitedict.encode(value)


_temp_counter = 0


def unique_temp_path():
    global _temp_counter
    _temp_counter += 1
    return os.path.join(
        tempfile.gettempdir(),
        'sqldict-tx-%d-%d-%d.sqlite' % (os.getpid(), id(object()), _temp_counter),
    )


class TransactionTest(unittest.TestCase):

    def setUp(self):
        self.fname = unique_temp_path()
        self.assertFalse(os.path.exists(self.fname))
        self.left = SqliteDict(self.fname, tablename='left')
        self.right = SqliteDict(self.fname, tablename='right')

    def tearDown(self):
        self.left.close()
        self.right.close()
        for _ in range(50):
            try:
                if os.path.isfile(self.fname):
                    os.unlink(self.fname)
                break
            except PermissionError:
                time.sleep(0.02)

    def _raw_value(self, tablename, key='k'):
        conn = sqlite3.connect(self.fname)
        try:
            row = conn.execute(
                'SELECT value FROM "%s" WHERE key = ?' % tablename, (key,)
            ).fetchone()
        finally:
            conn.close()
        return None if row is None else row[0]

    def test_separate_table_usage_unchanged(self):
        # Independent readers see only their own table and its own encoding.
        self.left['k'] = 'left-v1'
        self.right['k'] = 'right-v1'
        self.left.commit()
        self.right.commit()

        fresh_left = SqliteDict(self.fname, tablename='left')
        fresh_right = SqliteDict(self.fname, tablename='right')
        try:
            self.assertEqual(fresh_left['k'], 'left-v1')
            self.assertEqual(fresh_right['k'], 'right-v1')
            self.assertEqual(list(fresh_left), ['k'])
            self.assertEqual(list(fresh_right), ['k'])
        finally:
            fresh_left.close()
            fresh_right.close()

    def test_atomic_update_commits_both_tables_together(self):
        self.left['k'] = 'left-v1'
        self.right['k'] = 'right-v1'
        self.left.commit()
        self.right.commit()

        atomic_update(
            (self.left, {'k': 'left-v2'}),
            (self.right, {'k': 'right-v2'}),
        )

        fresh_left = SqliteDict(self.fname, tablename='left')
        fresh_right = SqliteDict(self.fname, tablename='right')
        try:
            self.assertEqual(fresh_left['k'], 'left-v2')
            self.assertEqual(fresh_right['k'], 'right-v2')
        finally:
            fresh_left.close()
            fresh_right.close()

    def test_encoder_failure_keeps_previous_version_in_both_tables(self):
        strict_right = SqliteDict(
            self.fname, tablename='right', encode=reject_new_versions
        )
        self.left['k'] = 'left-v1'
        strict_right['k'] = 'right-v1'
        self.left.commit()
        strict_right.commit()

        with self.assertRaises(FailingEncoder):
            with Transaction(self.left, strict_right) as transaction:
                transaction.update(self.left, {'k': 'left-v2'})
                transaction.update(strict_right, {'k': 'v2-right'})
                transaction.commit()

        strict_right.close()
        fresh_left = SqliteDict(self.fname, tablename='left')
        fresh_right = SqliteDict(self.fname, tablename='right')
        try:
            self.assertEqual(fresh_left['k'], 'left-v1')
            self.assertEqual(fresh_right['k'], 'right-v1')
        finally:
            fresh_left.close()
            fresh_right.close()

    def test_retry_with_valid_right_value_commits_both(self):
        strict_right = SqliteDict(
            self.fname, tablename='right', encode=reject_new_versions
        )
        self.left['k'] = 'left-v1'
        strict_right['k'] = 'right-v1'
        self.left.commit()
        strict_right.commit()

        with self.assertRaises(FailingEncoder):
            atomic_update(
                (self.left, {'k': 'left-v2'}),
                (strict_right, {'k': 'v2-right'}),
            )

        # The next attempt, with a value the right encoder accepts, moves
        # both tables to their new version in one shared commit.
        atomic_update(
            (self.left, {'k': 'left-v2'}),
            (strict_right, {'k': 'right-accepted'}),
        )

        strict_right.close()
        fresh_left = SqliteDict(self.fname, tablename='left')
        fresh_right = SqliteDict(self.fname, tablename='right')
        try:
            self.assertEqual(fresh_left['k'], 'left-v2')
            self.assertEqual(fresh_right['k'], 'right-accepted')
        finally:
            fresh_left.close()
            fresh_right.close()

    def test_outside_reader_sees_old_values_until_commit(self):
        self.left['k'] = 'left-v1'
        self.right['k'] = 'right-v1'
        self.left.commit()
        self.right.commit()

        observer = SqliteDict(self.fname, tablename='left')
        try:
            with Transaction(self.left, self.right) as transaction:
                transaction.update(self.left, {'k': 'left-v2'})
                transaction.update(self.right, {'k': 'right-v2'})
                # Half-formed new version must not be an official record.
                self.assertEqual(observer['k'], 'left-v1')
                self.assertEqual(self._raw_value('left'),
                                 sqlitedict.encode('left-v1'))
                transaction.commit()
            # After the shared commit, the new version becomes official.
            self.assertEqual(observer['k'], 'left-v2')
        finally:
            observer.close()

    def test_first_failure_keeps_original_exception(self):
        original = FailingEncoder('the real reason')

        def broken_encode(value):
            raise original

        strict_right = SqliteDict(self.fname, tablename='right', encode=broken_encode)
        try:
            try:
                with Transaction(self.left, strict_right) as transaction:
                    transaction.update(self.left, {'k': 'left-v2'})
                    transaction.update(strict_right, {'k': 'right-v2'})
                    self.fail('encoder exception expected')
            except FailingEncoder as caught:
                self.assertIs(caught, original)
                self.assertEqual(str(caught), 'the real reason')
        finally:
            strict_right.close()

    def test_encoders_are_never_mixed_between_tables(self):
        def tagged_encode(tag):
            def encode(value):
                return sqlitedict.encode('%s:%s' % (tag, value))
            return encode

        def tagged_decode(tag):
            def decode(blob):
                value = sqlitedict.decode(blob)
                prefix = tag + ':'
                self.assertTrue(value.startswith(prefix))
                return value[len(prefix):]
            return decode

        custom_left = SqliteDict(
            self.fname, tablename='left',
            encode=tagged_encode('L'), decode=tagged_decode('L'),
        )
        custom_right = SqliteDict(
            self.fname, tablename='right',
            encode=tagged_encode('R'), decode=tagged_decode('R'),
        )
        try:
            atomic_update(
                (custom_left, {'k': 'value'}),
                (custom_right, {'k': 'value'}),
            )
            self.assertEqual(self._raw_value('left'),
                             sqlitedict.encode('L:value'))
            self.assertEqual(self._raw_value('right'),
                             sqlitedict.encode('R:value'))
            self.assertEqual(custom_left['k'], 'value')
            self.assertEqual(custom_right['k'], 'value')
        finally:
            custom_left.close()
            custom_right.close()

    def test_write_lock_failure_commits_nothing(self):
        self.left['k'] = 'left-v1'
        self.right['k'] = 'right-v1'
        self.left.commit()
        self.right.commit()

        # A direct writer holding an uncommitted write lock.
        blocker = sqlite3.connect(self.fname, timeout=0.1)
        blocker.execute('BEGIN IMMEDIATE')
        try:
            with self.assertRaises(sqlite3.OperationalError):
                atomic_update(
                    (self.left, {'k': 'left-v2'}),
                    (self.right, {'k': 'right-v2'}),
                    timeout=0.1,
                )
        finally:
            blocker.rollback()
            blocker.close()

        fresh_left = SqliteDict(self.fname, tablename='left')
        fresh_right = SqliteDict(self.fname, tablename='right')
        try:
            self.assertEqual(fresh_left['k'], 'left-v1')
            self.assertEqual(fresh_right['k'], 'right-v1')
        finally:
            fresh_left.close()
            fresh_right.close()

    def test_explicit_rollback_discards_everything(self):
        self.left['k'] = 'left-v1'
        self.right['k'] = 'right-v1'
        self.left.commit()
        self.right.commit()

        with Transaction(self.left, self.right) as transaction:
            transaction.update(self.left, {'k': 'left-v2'})
            transaction.update(self.right, {'k': 'right-v2'})
            transaction.rollback()

        fresh_left = SqliteDict(self.fname, tablename='left')
        fresh_right = SqliteDict(self.fname, tablename='right')
        try:
            self.assertEqual(fresh_left['k'], 'left-v1')
            self.assertEqual(fresh_right['k'], 'right-v1')
        finally:
            fresh_left.close()
            fresh_right.close()

    def test_single_commit_log_represents_both_tables(self):
        with mock.patch('sqlitedict.logger') as log:
            with Transaction(self.left, self.right) as transaction:
                transaction.update(self.left, {'k': 'left-v2'})
                transaction.update(self.right, {'k': 'right-v2'})
                transaction.commit()

        commit_logs = [
            call for call in log.debug.call_args_list
            if call[0] and call[0][0] == 'committed transaction across tables %r in %r'
        ]
        self.assertEqual(len(commit_logs), 1)
        logged_tables = commit_logs[0][0][1]
        self.assertEqual(sorted(logged_tables), ['left', 'right'])

    def test_readonly_table_is_refused(self):
        self.left['k'] = 'left-v1'
        self.left.commit()
        readonly = SqliteDict(self.fname, tablename='left', flag='r')
        try:
            with self.assertRaises(RuntimeError):
                Transaction(readonly)
        finally:
            readonly.close()

    def test_tables_must_share_one_file(self):
        other = SqliteDict()
        try:
            with self.assertRaises(ValueError):
                Transaction(self.left, other)
        finally:
            other.close()


if __name__ == '__main__':
    unittest.main()

"""Tests for the generation-bound peek/take ("take with a credential") API.

The scenario below is the motivating one: a value is read on one connection
but not removed immediately. Another connection then updates the key (even
writing the very same value back) and commits. The original credential must
no longer be able to consume the entry, while the plain value-based interface
keeps seeing the current value.
"""
import os
import tempfile
import time
import unittest

from sqlitedict import SqliteDict, StaleTokenError, Token
from accessories import norm_file


def _unlink(path):
    """Remove a sqlite file, tolerating Windows' delayed handle release."""
    for _ in range(20):
        try:
            if os.path.isfile(path):
                os.unlink(path)
            return
        except PermissionError:
            time.sleep(0.1)


class TakeTest(unittest.TestCase):
    def setUp(self):
        self.fname = norm_file(os.path.join(
            tempfile.gettempdir(), 'sqlitedict-take-test.sqlite',
        ))
        _unlink(self.fname)
        # Two independent connections pointing at the same SQLite file.
        self.first = SqliteDict(self.fname, autocommit=True)
        self.second = SqliteDict(self.fname, autocommit=True)
        self._extra = []

    def tearDown(self):
        self.first.close()
        self.second.close()
        for db in self._extra:
            db.close()
        _unlink(self.fname)

    def test_peek_returns_value_and_token(self):
        self.first['A'] = 8
        value, token = self.first.peek('A')
        self.assertEqual(value, 8)
        self.assertIsInstance(token, Token)
        self.assertEqual(token.key, 'A')
        self.assertEqual(token.tablename, self.first.tablename)
        # peek must not remove anything.
        self.assertIn('A', self.first)
        self.assertEqual(self.first['A'], 8)

    def test_side_update_same_value_stales_credential(self):
        # Read task A's value (8) but do not delete yet.
        self.first['A'] = 8
        value, credential = self.first.peek('A')
        self.assertEqual(value, 8)

        # Another connection changes the key to something else, then writes
        # the original value (8) back and commits both steps.
        self.second['A'] = 'different'
        self.second['A'] = 8

        # The current-value-only interface still sees the number 8.
        self.assertEqual(self.first['A'], 8)

        # The early credential is now stale and cannot consume the entry.
        with self.assertRaises(StaleTokenError):
            self.first.take(credential)
        self.assertIsInstance(StaleTokenError(), KeyError)

        # The new 8 survives and stays readable.
        self.assertEqual(self.first['A'], 8)
        self.assertIn('A', self.first)

    def test_take_without_modification_returns_deleted_value(self):
        self.first['A'] = 8
        _, token = self.first.peek('A')

        # With no other modification in between, take succeeds.
        taken = self.first.take(token)
        self.assertEqual(taken, 8)
        self.assertNotIn('A', self.first)

    def test_recreated_key_rejects_old_credential(self):
        self.first['A'] = 8
        _, token = self.first.peek('A')
        self.assertEqual(self.first.take(token), 8)

        # Another process recreates the same-named key; the old credential
        # must not become valid again.
        self.second['A'] = 8
        with self.assertRaises(StaleTokenError):
            self.first.take(token)
        self.assertEqual(self.first['A'], 8)

    def test_credential_cannot_be_consumed_twice(self):
        self.first['A'] = 8
        _, token = self.first.peek('A')
        self.assertEqual(self.first.take(token), 8)
        with self.assertRaises(StaleTokenError):
            self.first.take(token)

    def test_plain_read_and_delete_unchanged(self):
        self.first['A'] = 8
        # Existing read/delete usage keeps working independently of tokens.
        self.assertEqual(self.first['A'], 8)
        del self.first['A']
        self.assertNotIn('A', self.first)
        with self.assertRaises(KeyError):
            self.first.peek('A')

    def test_foreign_and_unknown_tokens_are_rejected(self):
        other = SqliteDict(self.fname, tablename='other', autocommit=True)
        self._extra.append(other)
        other['A'] = 1
        _, foreign = other.peek('A')
        with self.assertRaises(StaleTokenError):
            self.first.take(foreign)

        self.first['A'] = 8
        with self.assertRaises(StaleTokenError):
            self.first.take(Token(self.first.tablename, 'A', 999999))
        with self.assertRaises(StaleTokenError):
            self.first.take('not-a-token')

    def test_read_only_peek_and_take(self):
        self.first['A'] = 8
        readonly = SqliteDict(self.fname, flag='r')
        self._extra.append(readonly)
        value, token = readonly.peek('A')
        self.assertEqual(value, 8)
        with self.assertRaises(RuntimeError):
            readonly.take(token)

    def test_update_advances_generation_for_equal_value(self):
        self.first['U'] = 1
        _, token = self.first.peek('U')
        # Re-writing the identical value still counts as a new generation.
        self.first.update([('U', 1)])
        with self.assertRaises(StaleTokenError):
            self.first.take(token)
        self.assertEqual(self.first['U'], 1)


if __name__ == '__main__':
    unittest.main()

# std imports
import base64
import json
import os
import pickle
import shutil
import sqlite3
import unittest

# local
from sqlitedict import (
    KEY_PREFIX,
    KeyConflictError,
    SqliteDict,
    decode_key,
    encode_key,
)


def _raw_storage_keys(path, table='unnamed'):
    conn = sqlite3.connect(path)
    try:
        return [row[0] for row in conn.execute('SELECT key FROM "%s" ORDER BY rowid' % table)]
    finally:
        conn.close()


def _legacy_database(path, mapping, table='unnamed'):
    """Write a table the way pre-upgrade clients did: plain string storage keys."""
    conn = sqlite3.connect(path)
    try:
        conn.execute('CREATE TABLE "%s" (key TEXT PRIMARY KEY, value BLOB)' % table)
        for key, value in mapping.items():
            blob = sqlite3.Binary(pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL))
            conn.execute(
                'INSERT INTO "%s" (key, value) VALUES (?, ?)' % table,
                (key, blob),
            )
        conn.commit()
    finally:
        conn.close()


class LegacyKeyMigrationTest(unittest.TestCase):
    _counter = 0

    def setUp(self):
        # Keep scratch data inside the workspace: some sandboxed environments do
        # not allow sqlite to open files under the system temp directory, and
        # deeply nested temp paths can exceed sqlite's path limits on Windows.
        LegacyKeyMigrationTest._counter += 1
        self.dir = os.path.join(
            os.getcwd(), 'tmp_tests', 'm%d' % LegacyKeyMigrationTest._counter
        )
        os.makedirs(self.dir, exist_ok=True)
        self.path = os.path.join(self.dir, 'c.sqlite')

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_read_legacy_then_migrate_on_write(self):
        _legacy_database(self.path, {'cache-key': {'v': 1}, 'other-key': 'keep'})

        db = SqliteDict(self.path)
        # Legacy rows are readable without any explicit migration step.
        self.assertEqual(db['cache-key'], {'v': 1})
        self.assertEqual(db['other-key'], 'keep')
        self.assertEqual(len(db), 2)
        self.assertEqual(sorted(db.keys()), ['cache-key', 'other-key'])

        # Update an already-read legacy record and add a brand new one.
        db['cache-key'] = {'v': 2}
        db['next'] = 'next-value'
        # One logical key counts once even while legacy and prefixed rows coexist.
        self.assertEqual(len(db), 3)
        self.assertEqual(
            dict(db),
            {'cache-key': {'v': 2}, 'other-key': 'keep', 'next': 'next-value'},
        )
        db.commit()
        db.close()

        # Reopen with a fresh (default-codec) client and query by name and iteration.
        db = SqliteDict(self.path)
        self.assertEqual(db['cache-key'], {'v': 2})
        self.assertEqual(db['next'], 'next-value')
        self.assertEqual(db['other-key'], 'keep')
        self.assertEqual(len(db), 3)
        self.assertEqual(sorted(db.keys()), ['cache-key', 'next', 'other-key'])
        storage_keys = _raw_storage_keys(self.path)
        self.assertNotIn('cache-key', storage_keys)
        self.assertIn('other-key', storage_keys)  # untouched key stays legacy
        db.close()

    def test_delete_does_not_resurrect_legacy_value(self):
        _legacy_database(self.path, {'cache-key': 'old'})
        db = SqliteDict(self.path)
        db['cache-key'] = 'new'
        db.commit()
        del db['cache-key']
        db.commit()
        db.close()

        db = SqliteDict(self.path)
        self.assertNotIn('cache-key', db)
        self.assertEqual(len(db), 0)
        self.assertEqual(list(db.keys()), [])
        db.close()

    def test_repeated_write_is_idempotent(self):
        _legacy_database(self.path, {'cache-key': 'old', 'other': 'x'})
        db = SqliteDict(self.path)
        db['cache-key'] = 'new'
        db.commit()
        db.close()

        before = len(_raw_storage_keys(self.path))
        db = SqliteDict(self.path)
        db['cache-key'] = 'new'
        db['cache-key'] = 'new'
        db.commit()
        db.close()
        after = len(_raw_storage_keys(self.path))

        self.assertEqual(before, after)
        db = SqliteDict(self.path)
        self.assertEqual(len(db), 2)
        db.close()

    def test_write_conflict_is_reported_and_untouched_rows_survive(self):
        # One logical key stored both as a plain legacy row and a prefixed row.
        conn = sqlite3.connect(self.path)
        try:
            conn.execute('CREATE TABLE "unnamed" (key TEXT PRIMARY KEY, value BLOB)')
            conn.execute(
                'INSERT INTO "unnamed" (key, value) VALUES (?, ?)',
                ('x', sqlite3.Binary(pickle.dumps('legacy', protocol=pickle.HIGHEST_PROTOCOL))),
            )
            conn.execute(
                'INSERT INTO "unnamed" (key, value) VALUES (?, ?)',
                (KEY_PREFIX + encode_key('x'),
                 sqlite3.Binary(pickle.dumps('prefixed', protocol=pickle.HIGHEST_PROTOCOL))),
            )
            conn.execute(
                'INSERT INTO "unnamed" (key, value) VALUES (?, ?)',
                ('keep', sqlite3.Binary(pickle.dumps('kept', protocol=pickle.HIGHEST_PROTOCOL))),
            )
            conn.commit()
        finally:
            conn.close()

        db = SqliteDict(self.path)
        with self.assertRaises(KeyConflictError) as ctx:
            db['x'] = 'attempted'
        error = ctx.exception
        self.assertEqual(error.legacy_key, 'x')
        self.assertEqual(error.prefixed_key, KEY_PREFIX + encode_key('x'))
        self.assertEqual(error.prefixed_decoded, 'x')
        # Reads still work and unrelated rows are untouched.
        self.assertEqual(db['x'], 'prefixed')
        self.assertEqual(db['keep'], 'kept')
        self.assertEqual(
            _raw_storage_keys(self.path),
            ['x', KEY_PREFIX + encode_key('x'), 'keep'],
        )
        db.close()

    def test_enumeration_conflict_for_two_unreconcilable_storage_keys(self):
        conn = sqlite3.connect(self.path)
        try:
            conn.execute('CREATE TABLE "unnamed" (key TEXT PRIMARY KEY, value BLOB)')
            blob = sqlite3.Binary(pickle.dumps(1, protocol=pickle.HIGHEST_PROTOCOL))
            # Two distinct physical prefixed keys decoding to the same logical key,
            # neither of which is the canonical encoding.
            alt_a = KEY_PREFIX + base64.b64encode(pickle.dumps('x', protocol=0)).decode('ascii')
            alt_b = KEY_PREFIX + base64.b64encode(pickle.dumps('x', protocol=1)).decode('ascii')
            canonical = KEY_PREFIX + encode_key('x')
            self.assertNotEqual(alt_a, alt_b)
            self.assertNotEqual(alt_a, canonical)
            conn.execute('INSERT INTO "unnamed" (key, value) VALUES (?, ?)', (alt_a, blob))
            conn.execute('INSERT INTO "unnamed" (key, value) VALUES (?, ?)', (alt_b, blob))
            conn.commit()
        finally:
            conn.close()

        db = SqliteDict(self.path)
        with self.assertRaises(KeyConflictError) as ctx:
            list(db.keys())
        self.assertEqual(ctx.exception.prefixed_decoded, 'x')
        db.close()

    def test_inflight_legacy_and_prefixed_collapse_to_one_key(self):
        conn = sqlite3.connect(self.path)
        try:
            conn.execute('CREATE TABLE "unnamed" (key TEXT PRIMARY KEY, value BLOB)')
            conn.execute(
                'INSERT INTO "unnamed" (key, value) VALUES (?, ?)',
                ('x', sqlite3.Binary(pickle.dumps('legacy', protocol=pickle.HIGHEST_PROTOCOL))),
            )
            conn.execute(
                'INSERT INTO "unnamed" (key, value) VALUES (?, ?)',
                (KEY_PREFIX + encode_key('x'),
                 sqlite3.Binary(pickle.dumps('prefixed', protocol=pickle.HIGHEST_PROTOCOL))),
            )
            conn.commit()
        finally:
            conn.close()

        db = SqliteDict(self.path)
        self.assertEqual(list(db.keys()), ['x'])
        self.assertEqual(list(db.items()), [('x', 'prefixed')])
        self.assertEqual(len(db), 1)
        self.assertEqual(db['x'], 'prefixed')
        db.close()

    def test_explicit_key_codecs_keep_prefix_free_storage(self):
        db = SqliteDict(
            self.path, tablename='custom',
            encode_key=encode_key, decode_key=decode_key,
        )
        db[(1, 2)] = 7
        db['z'] = 8
        db.commit()
        db.close()

        storage_keys = _raw_storage_keys(self.path, table='custom')
        self.assertTrue(storage_keys)
        self.assertFalse(any(key.startswith(KEY_PREFIX) for key in storage_keys))

        db = SqliteDict(
            self.path, tablename='custom',
            encode_key=encode_key, decode_key=decode_key,
        )
        self.assertEqual(db[(1, 2)], 7)
        self.assertEqual(db['z'], 8)
        db.close()

    def test_value_codec_remains_independent(self):
        db = SqliteDict(
            self.path, tablename='json',
            encode=json.dumps, decode=json.loads,
        )
        db['k'] = {'a': 1}
        db.commit()
        db.close()

        conn = sqlite3.connect(self.path)
        try:
            stored_value = conn.execute('SELECT value FROM json').fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(stored_value, json.dumps({'a': 1}))

        db = SqliteDict(
            self.path, tablename='json',
            encode=json.dumps, decode=json.loads,
        )
        self.assertEqual(db['k'], {'a': 1})
        db.close()

    def test_migrated_record_visible_to_another_default_client(self):
        db = SqliteDict(self.path)
        db['cache-key'] = 'old'
        db.commit()
        db.close()

        db = SqliteDict(self.path)
        db['cache-key'] = 'new'
        db['next'] = 2
        db.commit()
        db.close()

        other = SqliteDict(self.path)
        self.assertEqual(other['cache-key'], 'new')
        self.assertEqual(other['next'], 2)
        self.assertEqual(len(other), 2)
        other.close()

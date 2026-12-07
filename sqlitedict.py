#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# This code is distributed under the terms and conditions
# from the Apache License, Version 2.0
#
# http://opensource.org/licenses/apache2.0.php
#
# This code was inspired by:
#  * http://code.activestate.com/recipes/576638-draft-for-an-sqlite3-based-dbm/
#  * http://code.activestate.com/recipes/526618/

"""
A lightweight wrapper around Python's sqlite3 database, with a dict-like interface
and multi-thread access support::

>>> mydict = SqliteDict('some.db', autocommit=True) # the mapping will be persisted to file `some.db`
>>> mydict['some_key'] = any_picklable_object
>>> print mydict['some_key']
>>> print len(mydict) # etc... all dict functions work

Pickle is used internally to serialize the values. Keys are strings.

If you don't use autocommit (default is no autocommit for performance), then
don't forget to call `mydict.commit()` when done with a transaction.

"""

import sqlite3
import os
import sys
import tempfile
import threading
import logging
import traceback
from base64 import b64decode, b64encode
import weakref

__version__ = '2.1.0'


def reraise(tp, value, tb=None):
    if value is None:
        value = tp()
    if value.__traceback__ is not tb:
        raise value.with_traceback(tb)
    raise value


try:
    from cPickle import dumps, loads, HIGHEST_PROTOCOL as PICKLE_PROTOCOL
except ImportError:
    from pickle import dumps, loads, HIGHEST_PROTOCOL as PICKLE_PROTOCOL

# some Python 3 vs 2 imports
try:
    from collections import UserDict as DictClass
except ImportError:
    from UserDict import DictMixin as DictClass

try:
    from queue import Queue
except ImportError:
    from Queue import Queue


logger = logging.getLogger(__name__)

#
# There's a thread that holds the actual SQL connection (SqliteMultithread).
# We communicate with this thread via queues (request and responses).
# The requests can either be SQL commands or one of the "special" commands
# below:
#
# _REQUEST_CLOSE: request that the SQL connection be closed
# _REQUEST_COMMIT: request that any changes be committed to the DB
#
# Responses are either SQL records (e.g. results of a SELECT) or the magic
# _RESPONSE_NO_MORE command, which indicates nothing else will ever be written
# to the response queue.
#
_REQUEST_CLOSE = '--close--'
_REQUEST_COMMIT = '--commit--'
_RESPONSE_NO_MORE = '--no more--'

#
# We work with weak references for better memory efficiency.
# Dereferencing, checking the referent queue still exists, and putting to it
# is boring and repetitive, so we have a _put function to handle it for us.
#
_PUT_OK, _PUT_REFERENT_DESTROYED, _PUT_NOOP = 0, 1, 2


def _put(queue_reference, item):
    if queue_reference is not None:
        queue = queue_reference()
        if queue is None:
            #
            # We got a reference to a queue, but that queue no longer exists
            #
            retval = _PUT_REFERENT_DESTROYED
        else:
            queue.put(item)
            retval = _PUT_OK

        del queue
        return retval

    #
    # We didn't get a reference to a queue, so do nothing (no-op).
    #
    return _PUT_NOOP


def open(*args, **kwargs):
    """See documentation of the SqliteDict class."""
    return SqliteDict(*args, **kwargs)


def encode(obj):
    """Serialize an object using pickle to a binary format accepted by SQLite."""
    return sqlite3.Binary(dumps(obj, protocol=PICKLE_PROTOCOL))


def decode(obj):
    """Deserialize objects retrieved from SQLite."""
    return loads(bytes(obj))


def encode_key(key):
    """Serialize a key using pickle + base64 encoding to text accepted by SQLite."""
    return b64encode(dumps(key, protocol=PICKLE_PROTOCOL)).decode("ascii")


def decode_key(key):
    """Deserialize a key retrieved from SQLite."""
    return loads(b64decode(key.encode("ascii")))


def identity(obj):
    """Identity f(x) = x function for encoding/decoding."""
    return obj


#
# Storage keys written by the default key codec carry this prefix, marking them
# as format-prefixed (new-style) keys. Unprefixed rows are legacy keys stored as
# plain strings by older sqlitedict versions and are migrated lazily, on access.
#
KEY_PREFIX = 'sqlitedict+base64:'


class KeyConflictError(Exception):
    """Raised when a logical key maps to two storage rows that cannot be reconciled.

    This happens when the same logical key is present both as a legacy plain-string
    storage key and as a format-prefixed storage key, but the two rows disagree
    (e.g. their decoded logical keys differ), so it is impossible to tell which
    row represents the intended entry.

    The exception exposes the offending storage keys and (when available) the
    decoded logical keys so callers can inspect and resolve the conflict manually.
    """

    def __init__(self, message, legacy_key=None, prefixed_key=None,
                 legacy_decoded=None, prefixed_decoded=None):
        super(KeyConflictError, self).__init__(message)
        self.legacy_key = legacy_key
        self.prefixed_key = prefixed_key
        self.legacy_decoded = legacy_decoded
        self.prefixed_decoded = prefixed_decoded


#
# Sentinel defaults: they let us distinguish "caller passed their own key codec"
# (retain the old, prefix-free behavior exactly) from "use the default codec"
# (enable format-prefixed storage keys plus lazy legacy migration).
#
_DEFAULT_ENCODE_KEY = object()
_DEFAULT_DECODE_KEY = object()


class SqliteDict(DictClass):
    VALID_FLAGS = ['c', 'r', 'w', 'n']

    def __init__(self, filename=None, tablename='unnamed', flag='c',
                 autocommit=False, journal_mode="DELETE", encode=encode,
                 decode=decode, encode_key=_DEFAULT_ENCODE_KEY,
                 decode_key=_DEFAULT_DECODE_KEY,
                 timeout=5, outer_stack=True):
        """
        Initialize a thread-safe sqlite-backed dictionary. The dictionary will
        be a table `tablename` in database file `filename`. A single file (=database)
        may contain multiple tables.

        If no `filename` is given, a random file in temp will be used (and deleted
        from temp once the dict is closed/deleted).

        If you enable `autocommit`, changes will be committed after each operation
        (more inefficient but safer). Otherwise, changes are committed on `self.commit()`,
        `self.clear()` and `self.close()`.

        Set `journal_mode` to 'OFF' if you're experiencing sqlite I/O problems
        or if you need performance and don't care about crash-consistency.

        Set `outer_stack` to False to disable the output of the outer exception
        to the error logs.  This may improve the efficiency of sqlitedict
        operation at the expense of a detailed exception trace.

        The `flag` parameter. Exactly one of:
          'c': default mode, open for read/write, creating the db/table if necessary.
          'w': open for r/w, but drop `tablename` contents first (start with empty table)
          'r': open as read-only
          'n': create a new database (erasing any existing tables, not just `tablename`!).

        The `encode` and `decode` parameters are used to customize how the values
        are serialized and deserialized.
        The `encode` parameter must be a function that takes a single Python
        object and returns a serialized representation.
        The `decode` function must be a function that takes the serialized
        representation produced by `encode` and returns a deserialized Python
        object.
        The default is to use pickle.

        The `encode_key` and `decode_key` parameters customize how keys are
        (de)serialized. By default, keys are stored with a format-prefixed
        encoding (see `KEY_PREFIX`). Tables written by older sqlitedict versions
        instead hold plain-string "legacy" keys; those rows are read transparently
        and migrated lazily to the prefixed form the first time the corresponding
        logical key is written, without ever requiring an external migration step.
        Passing explicit `encode_key`/`decode_key` callables keeps the historical,
        prefix-free behavior untouched (no legacy fallback, no migration).

        The `timeout` defines the maximum time (in seconds) to wait for initial Thread startup.

        """
        self.in_temp = filename is None
        if self.in_temp:
            fd, filename = tempfile.mkstemp(prefix='sqldict')
            os.close(fd)

        if flag not in SqliteDict.VALID_FLAGS:
            raise RuntimeError("Unrecognized flag: %s" % flag)
        self.flag = flag

        if flag == 'n':
            if os.path.exists(filename):
                os.remove(filename)

        dirname = os.path.dirname(filename)
        if dirname:
            if not os.path.exists(dirname):
                raise RuntimeError('Error! The directory does not exist, %s' % dirname)

        self.filename = filename

        # Use standard SQL escaping of double quote characters in identifiers, by doubling them.
        # See https://github.com/RaRe-Technologies/sqlitedict/pull/113
        self.tablename = tablename.replace('"', '""')

        self.autocommit = autocommit
        self.journal_mode = journal_mode
        self.encode = encode
        self.decode = decode
        # Explicitly supplied key codecs opt out of the default prefixed encoding
        # and the legacy-key migration machinery, preserving their old behavior.
        self.custom_key_codec = (
            encode_key is not _DEFAULT_ENCODE_KEY
            or decode_key is not _DEFAULT_DECODE_KEY
        )
        if self.custom_key_codec:
            self.encode_key = identity if encode_key is _DEFAULT_ENCODE_KEY else encode_key
            self.decode_key = identity if decode_key is _DEFAULT_DECODE_KEY else decode_key
        else:
            self.encode_key = self._default_encode_key
            self.decode_key = self._default_decode_key
        self._outer_stack = outer_stack

        logger.debug("opening Sqlite table %r in %r" % (tablename, filename))
        self.conn = self._new_conn()
        if self.flag == 'r':
            if self.tablename not in SqliteDict.get_tablenames(self.filename):
                msg = 'Refusing to create a new table "%s" in read-only DB mode' % tablename
                raise RuntimeError(msg)
        else:
            MAKE_TABLE = 'CREATE TABLE IF NOT EXISTS "%s" (key TEXT PRIMARY KEY, value BLOB)' % self.tablename
            self.conn.execute(MAKE_TABLE)
            self.conn.commit()
        if flag == 'w':
            self.clear()

    def _new_conn(self):
        return SqliteMultithread(
            self.filename,
            autocommit=self.autocommit,
            journal_mode=self.journal_mode,
            outer_stack=self._outer_stack,
        )

    #
    # Default, format-prefixed key codec. The prefix marks new-style storage
    # keys so they can always be told apart from legacy plain-string keys.
    #
    @staticmethod
    def _default_encode_key(key):
        return KEY_PREFIX + encode_key(key)

    @staticmethod
    def _default_decode_key(storage_key):
        if SqliteDict._is_prefixed(storage_key):
            return decode_key(storage_key[len(KEY_PREFIX):])
        # A legacy plain-string storage key is its own logical key.
        return storage_key

    @staticmethod
    def _is_prefixed(storage_key):
        """Return True for storage keys written in the format-prefixed form."""
        return isinstance(storage_key, str) and storage_key.startswith(KEY_PREFIX)

    def _storage_keys(self, key):
        """Return all storage keys under which ``key`` may currently be stored.

        With the default codec a logical string key has a prefixed (new-style)
        storage key and, when it is a string, a legacy plain-string storage key.
        Custom key codecs only ever use their single encoded form.
        """
        if self.custom_key_codec:
            return (self.encode_key(key),)
        encoded = self.encode_key(key)
        if isinstance(key, str):
            return (encoded, key)
        return (encoded,)

    def _select_row(self, storage_key):
        GET_ITEM = 'SELECT value FROM "%s" WHERE key = ?' % self.tablename
        return self.conn.select_one(GET_ITEM, (storage_key,))

    def _find_rows(self, key):
        """Return ``(rows, prefixed_key, legacy_key)`` for a logical key.

        ``rows`` maps each storage key that currently exists to its stored value.
        With the default codec the prefixed storage key is listed first so that
        it always wins over a stale legacy row.
        """
        storage_keys = self._storage_keys(key)
        if self.custom_key_codec:
            storage_key = storage_keys[0]
            row = self._select_row(storage_key)
            return ({storage_key: row[0]} if row is not None else {}), storage_key, None

        prefixed_key = storage_keys[0]
        legacy_key = storage_keys[1] if len(storage_keys) > 1 else None
        rows = {}
        row = self._select_row(prefixed_key)
        if row is not None:
            rows[prefixed_key] = row[0]
        if legacy_key is not None:
            row = self._select_row(legacy_key)
            if row is not None:
                rows[legacy_key] = row[0]
        return rows, prefixed_key, legacy_key

    def _check_write_conflict(self, key, target_key, legacy_key, rows):
        """Guard against overwriting an unrelated row while migrating a key.

        The genuinely ambiguous state is one logical key having two storage rows
        at once: a plain legacy row and a prefixed row (possible when mixed client
        versions touch the same table). Replacing either row risks silently
        dropping data, so surface a checkable conflict instead.
        """
        if self.custom_key_codec:
            return
        if target_key not in rows or legacy_key is None or legacy_key not in rows:
            return
        raise KeyConflictError(
            "storage key %r collides with an existing legacy row while "
            "writing logical key %r" % (target_key, key),
            legacy_key=legacy_key, prefixed_key=target_key,
            legacy_decoded=self.decode_key(legacy_key),
            prefixed_decoded=self.decode_key(target_key),
        )

    def __enter__(self):
        if not hasattr(self, 'conn') or self.conn is None:
            self.conn = self._new_conn()
        return self

    def __exit__(self, *exc_info):
        self.close()

    def __str__(self):
        return "SqliteDict(%s)" % (self.filename)

    def __repr__(self):
        return str(self)  # no need of something complex

    def __len__(self):
        # `select count (*)` is super slow in sqlite (does a linear scan!!)
        # As a result, len() is very slow too once the table size grows beyond trivial.
        # We could keep the total count of rows ourselves, by means of triggers,
        # but that seems too complicated and would slow down normal operation
        # (insert/delete etc).
        # Count logical keys, not storage rows: a legacy row and the prefixed row
        # of the same in-flight key must never be counted twice.
        return sum(1 for _ in self.iterkeys())

    def __bool__(self):
        # No elements is False, otherwise True
        GET_MAX = 'SELECT MAX(ROWID) FROM "%s"' % self.tablename
        m = self.conn.select_one(GET_MAX)[0]
        # Explicit better than implicit and bla bla
        return True if m is not None else False

    def _iter_storage_rows(self):
        """Yield deduplicated ``(logical_key, storage_key, value)`` rows.

        Normally a logical key has exactly one storage row. During lazy migration
        a legacy plain-string row and its format-prefixed replacement may briefly
        coexist; the prefixed row is authoritative and wins. When the two rows
        decode to *different* logical keys they cannot be reconciled, so raise a
        checkable `KeyConflictError` instead of silently dropping data.
        """
        GET_ITEMS = 'SELECT key, value FROM "%s" ORDER BY rowid' % self.tablename
        if self.custom_key_codec:
            for storage_key, value in self.conn.select(GET_ITEMS):
                yield self.decode_key(storage_key), storage_key, value
            return

        # Stream rows lazily (the underlying select is itself a generator) so an
        # early `break` by the caller stops the scan just like the raw select.
        # The canonical prefixed row of a logical key is authoritative. Plain
        # string legacy rows are buffered (a small, steady-state-empty set) until
        # the scan finishes so a prefixed twin can supersede them; non-string and
        # prefixed rows are yielded immediately as they arrive.
        emitted = set()                 # logical keys already yielded
        canonical = set()               # logical keys with a canonical prefixed row
        non_canonical = {}              # logical key -> first non-canonical storage key
        pending_legacy = {}             # legacy storage key -> raw value
        for row in self.conn.select(GET_ITEMS):
            storage_key = row[0]
            value = row[1] if len(row) > 1 else None
            if self._is_prefixed(storage_key):
                logical_key = decode_key(storage_key[len(KEY_PREFIX):])
                if storage_key == self._default_encode_key(logical_key):
                    canonical.add(logical_key)
                    pending_legacy.pop(logical_key, None)
                    if logical_key not in emitted:
                        emitted.add(logical_key)
                        yield logical_key, storage_key, value
                elif logical_key in canonical:
                    # A canonical prefixed row already represents this key.
                    continue
                elif logical_key in non_canonical:
                    # Two distinct non-canonical physical keys, no canonical row:
                    # the storage keys cannot be reconciled.
                    raise KeyConflictError(
                        "storage keys %r and %r both decode to logical key %r "
                        "and cannot be reconciled"
                        % (non_canonical[logical_key], storage_key, logical_key),
                        legacy_key=non_canonical[logical_key],
                        prefixed_key=storage_key,
                        legacy_decoded=logical_key, prefixed_decoded=logical_key,
                    )
                elif logical_key in emitted:
                    # A non-canonical twin was already yielded; skip the duplicate.
                    continue
                else:
                    non_canonical[logical_key] = storage_key
                    emitted.add(logical_key)
                    yield logical_key, storage_key, value
                continue

            # Non-string keys (e.g. custom/legacy binary keys or test doubles)
            # cannot carry the string prefix and therefore have no prefixed twin
            # to reconcile: stream them immediately.
            if not isinstance(storage_key, str):
                if storage_key in emitted:
                    continue
                emitted.add(storage_key)
                yield storage_key, storage_key, value
                continue

            # Plain string legacy row: buffer until the scan ends so a canonical
            # prefixed twin encountered later can take precedence.
            if storage_key not in emitted:
                pending_legacy[storage_key] = value

        for storage_key, value in pending_legacy.items():
            if storage_key in emitted:
                continue
            emitted.add(storage_key)
            yield storage_key, storage_key, value

    def iterkeys(self):
        for logical_key, _storage_key, _value in self._iter_storage_rows():
            yield logical_key

    def itervalues(self):
        for _logical_key, _storage_key, value in self._iter_storage_rows():
            yield self.decode(value)

    def iteritems(self):
        for logical_key, _storage_key, value in self._iter_storage_rows():
            yield logical_key, self.decode(value)

    def keys(self):
        return self.iterkeys()

    def values(self):
        return self.itervalues()

    def items(self):
        return self.iteritems()

    def __contains__(self, key):
        rows, _, _ = self._find_rows(key)
        return bool(rows)

    def __getitem__(self, key):
        rows, _, _ = self._find_rows(key)
        if not rows:
            raise KeyError(key)
        # New-style (prefixed) rows take precedence over legacy rows.
        return self.decode(next(iter(rows.values())))

    def __setitem__(self, key, value):
        if self.flag == 'r':
            raise RuntimeError('Refusing to write to read-only SqliteDict')

        target_key = self.encode_key(key)
        if not self.custom_key_codec:
            rows, _, legacy_key = self._find_rows(key)
            self._check_write_conflict(key, target_key, legacy_key, rows)

        ADD_ITEM = 'REPLACE INTO "%s" (key, value) VALUES (?,?)' % self.tablename
        self.conn.execute(ADD_ITEM, (target_key, self.encode(value)))

        if not self.custom_key_codec:
            # Lazily migrate: drop any legacy plain-string row for this key so a
            # logical key always maps to exactly one storage row. Repeating the
            # same write is a no-op here and therefore never inflates the length.
            for storage_key in self._storage_keys(key):
                if storage_key == target_key:
                    continue
                if self._select_row(storage_key) is not None:
                    DEL_ITEM = 'DELETE FROM "%s" WHERE key = ?' % self.tablename
                    self.conn.execute(DEL_ITEM, (storage_key,))
        if self.autocommit:
            self.commit()

    def __delitem__(self, key):
        if self.flag == 'r':
            raise RuntimeError('Refusing to delete from read-only SqliteDict')

        if key not in self:
            raise KeyError(key)
        DEL_ITEM = 'DELETE FROM "%s" WHERE key = ?' % self.tablename
        for storage_key in self._storage_keys(key):
            self.conn.execute(DEL_ITEM, (storage_key,))
        if self.autocommit:
            self.commit()

    def update(self, items=(), **kwds):
        if self.flag == 'r':
            raise RuntimeError('Refusing to update read-only SqliteDict')

        try:
            items = items.items()
        except AttributeError:
            pass

        # Materialize so we can perform conflict checks and legacy cleanup while
        # honoring the same one-logical-key semantics as __setitem__.
        items = list(items)
        for key, value in items:
            self[key] = value

        if kwds:
            self.update(kwds)
        if self.autocommit:
            self.commit()

    def __iter__(self):
        return self.iterkeys()

    def clear(self):
        if self.flag == 'r':
            raise RuntimeError('Refusing to clear read-only SqliteDict')

        # avoid VACUUM, as it gives "OperationalError: database schema has changed"
        CLEAR_ALL = 'DELETE FROM "%s";' % self.tablename
        self.conn.commit()
        self.conn.execute(CLEAR_ALL)
        self.conn.commit()

    @staticmethod
    def get_tablenames(filename):
        """get the names of the tables in an sqlite db as a list"""
        if not os.path.isfile(filename):
            raise IOError('file %s does not exist' % (filename))
        GET_TABLENAMES = 'SELECT name FROM sqlite_master WHERE type="table"'
        with sqlite3.connect(filename) as conn:
            cursor = conn.execute(GET_TABLENAMES)
            res = cursor.fetchall()

        return [name[0] for name in res]

    def commit(self, blocking=True):
        """
        Persist all data to disk.

        When `blocking` is False, the commit command is queued, but the data is
        not guaranteed persisted (default implication when autocommit=True).
        """
        if self.conn is not None:
            self.conn.commit(blocking)
    sync = commit

    def close(self, do_log=True, force=False):
        if do_log:
            logger.debug("closing %s" % self)
        if hasattr(self, 'conn') and self.conn is not None:
            if self.conn.autocommit and not force:
                # typically calls to commit are non-blocking when autocommit is
                # used.  However, we need to block on close() to ensure any
                # awaiting exceptions are handled and that all data is
                # persisted to disk before returning.
                self.conn.commit(blocking=True)
            self.conn.close(force=force)
            self.conn = None
        if self.in_temp:
            try:
                os.remove(self.filename)
            except Exception:
                pass

    def terminate(self):
        """Delete the underlying database file. Use with care."""
        if self.flag == 'r':
            raise RuntimeError('Refusing to terminate read-only SqliteDict')

        self.close()

        if self.filename == ':memory:':
            return

        logger.info("deleting %s" % self.filename)
        try:
            if os.path.isfile(self.filename):
                os.remove(self.filename)
        except (OSError, IOError):
            logger.exception("failed to delete %s" % (self.filename))

    def __del__(self):
        # like close(), but assume globals are gone by now (do not log!)
        try:
            self.close(do_log=False, force=True)
        except Exception:
            # prevent error log flood in case of multiple SqliteDicts
            # closed after connection lost (exceptions are always ignored
            # in __del__ method.
            pass


class SqliteMultithread(threading.Thread):
    """
    Wrap sqlite connection in a way that allows concurrent requests from multiple threads.

    This is done by internally queueing the requests and processing them sequentially
    in a separate thread (in the same order they arrived).

    """
    def __init__(self, filename, autocommit, journal_mode, outer_stack=True):
        super(SqliteMultithread, self).__init__()
        self.filename = filename
        self.autocommit = autocommit
        self.journal_mode = journal_mode
        # use request queue of unlimited size
        self.reqs = Queue()
        self.daemon = True
        self._outer_stack = outer_stack
        self.log = logging.getLogger('sqlitedict.SqliteMultithread')

        #
        # Parts of this object's state get accessed from different threads, so
        # we use synchronization to avoid race conditions.  For example,
        # .exception gets set inside the new daemon thread that we spawned, but
        # gets read from the main thread.  This is particularly important
        # during initialization: the Thread needs some time to actually start
        # working, and until this happens, any calls to e.g.
        # check_raise_error() will prematurely return None, meaning all is
        # well.  If the that connection happens to fail, we'll never know about
        # it, and instead wait for a result that never arrives (effectively,
        # deadlocking).  Locking solves this problem by eliminating the race
        # condition.
        #
        self._lock = threading.Lock()
        self._lock.acquire()
        self.exception = None

        self.start()

    def _connect(self):
        """Connect to the underlying database.

        Raises an exception on failure.  Returns the connection and cursor on success.
        """
        try:
            if self.autocommit:
                conn = sqlite3.connect(self.filename, isolation_level=None, check_same_thread=False)
            else:
                conn = sqlite3.connect(self.filename, check_same_thread=False)
        except Exception:
            self.log.exception("Failed to initialize connection for filename: %s" % self.filename)
            self.exception = sys.exc_info()
            raise

        try:
            conn.execute('PRAGMA journal_mode = %s' % self.journal_mode)
            conn.text_factory = str
            cursor = conn.cursor()
            conn.commit()
            cursor.execute('PRAGMA synchronous=OFF')
        except Exception:
            self.log.exception("Failed to execute PRAGMA statements.")
            self.exception = sys.exc_info()
            raise

        return conn, cursor

    def run(self):
        #
        # Nb. this is what actually runs inside the new daemon thread.
        # self._lock is locked at this stage - see the initializer function.
        #
        try:
            conn, cursor = self._connect()
        finally:
            self._lock.release()

        res_ref = None
        while True:
            #
            # req: an SQL command or one of the --magic-- commands we use internally
            # arg: arguments for the command
            # res_ref: a weak reference to the queue into which responses must be placed
            # outer_stack: the outer stack, for producing more informative traces in case of error
            #
            req, arg, res_ref, outer_stack = self.reqs.get()

            if req == _REQUEST_CLOSE:
                assert res_ref, ('--close-- without return queue', res_ref)
                break
            elif req == _REQUEST_COMMIT:
                conn.commit()
                _put(res_ref, _RESPONSE_NO_MORE)
            else:
                try:
                    cursor.execute(req, arg)
                except Exception:
                    with self._lock:
                        self.exception = (e_type, e_value, e_tb) = sys.exc_info()

                    inner_stack = traceback.extract_stack()

                    # An exception occurred in our thread, but we may not
                    # immediately able to throw it in our calling thread, if it has
                    # no return `res` queue: log as level ERROR both the inner and
                    # outer exception immediately.
                    #
                    # Any iteration of res.get() or any next call will detect the
                    # inner exception and re-raise it in the calling Thread; though
                    # it may be confusing to see an exception for an unrelated
                    # statement, an ERROR log statement from the 'sqlitedict.*'
                    # namespace contains the original outer stack location.
                    self.log.error('Inner exception:')
                    for item in traceback.format_list(inner_stack):
                        self.log.error(item)
                    self.log.error('')  # deliniate traceback & exception w/blank line
                    for item in traceback.format_exception_only(e_type, e_value):
                        self.log.error(item)

                    self.log.error('')  # exception & outer stack w/blank line

                    if self._outer_stack:
                        self.log.error('Outer stack:')
                        for item in traceback.format_list(outer_stack):
                            self.log.error(item)
                        self.log.error('Exception will be re-raised at next call.')
                    else:
                        self.log.error(
                            'Unable to show the outer stack. Pass '
                            'outer_stack=True when initializing the '
                            'SqliteDict instance to show the outer stack.'
                        )

                if res_ref:
                    for rec in cursor:
                        if _put(res_ref, rec) == _PUT_REFERENT_DESTROYED:
                            #
                            # The queue we are sending responses to got garbage
                            # collected.  Nobody is listening anymore, so we
                            # stop sending responses.
                            #
                            break

                    _put(res_ref, _RESPONSE_NO_MORE)

                if self.autocommit:
                    conn.commit()

        self.log.debug('received: %s, send: --no more--', req)
        conn.close()

        _put(res_ref, _RESPONSE_NO_MORE)

    def check_raise_error(self):
        """
        Check for and raise exception for any previous sqlite query.

        For the `execute*` family of method calls, such calls are non-blocking and any
        exception raised in the thread cannot be handled by the calling Thread (usually
        MainThread).  This method is called on `close`, and prior to any subsequent
        calls to the `execute*` methods to check for and raise an exception in a
        previous call to the MainThread.
        """
        with self._lock:
            if self.exception:
                e_type, e_value, e_tb = self.exception

                # clear self.exception, if the caller decides to handle such
                # exception, we should not repeatedly re-raise it.
                self.exception = None

                self.log.error('An exception occurred from a previous statement, view '
                               'the logging namespace "sqlitedict" for outer stack.')

                # The third argument to raise is the traceback object, and it is
                # substituted instead of the current location as the place where
                # the exception occurred, this is so that when using debuggers such
                # as `pdb', or simply evaluating the naturally raised traceback, we
                # retain the original (inner) location of where the exception
                # occurred.
                reraise(e_type, e_value, e_tb)

    def execute(self, req, arg=None, res=None):
        """
        `execute` calls are non-blocking: just queue up the request and return immediately.

        :param req: The request (an SQL command)
        :param arg: Arguments to the SQL command
        :param res: A queue in which to place responses as they become available
        """
        self.check_raise_error()
        stack = None

        if self._outer_stack:
            # NOTE: This might be a lot of information to pump into an input
            # queue, affecting performance.  I've also seen earlier versions of
            # jython take a severe performance impact for throwing exceptions
            # so often.
            stack = traceback.extract_stack()[:-1]

        #
        # We pass a weak reference to the response queue instead of a regular
        # reference, because we want the queues to be garbage-collected
        # more aggressively.
        #
        res_ref = None
        if res:
            res_ref = weakref.ref(res)

        self.reqs.put((req, arg or tuple(), res_ref, stack))

    def executemany(self, req, items):
        for item in items:
            self.execute(req, item)
        self.check_raise_error()

    def select(self, req, arg=None):
        """
        Unlike sqlite's native select, this select doesn't handle iteration efficiently.

        The result of `select` starts filling up with values as soon as the
        request is dequeued, and although you can iterate over the result normally
        (`for res in self.select(): ...`), the entire result will be in memory.
        """
        res = Queue()  # results of the select will appear as items in this queue
        self.execute(req, arg, res)
        while True:
            rec = res.get()
            self.check_raise_error()
            if rec == _RESPONSE_NO_MORE:
                break
            yield rec

    def select_one(self, req, arg=None):
        """Return only the first row of the SELECT, or None if there are no matching rows."""
        try:
            return next(iter(self.select(req, arg)))
        except StopIteration:
            return None

    def commit(self, blocking=True):
        if blocking:
            # by default, we await completion of commit() unless
            # blocking=False.  This ensures any available exceptions for any
            # previous statement are thrown before returning, and that the
            # data has actually persisted to disk!
            self.select_one(_REQUEST_COMMIT)
        else:
            # otherwise, we fire and forget as usual.
            self.execute(_REQUEST_COMMIT)

    def close(self, force=False):
        if force:
            # If a SqliteDict is being killed or garbage-collected, then select_one()
            # could hang forever because run() might already have exited and therefore
            # can't process the request. Instead, push the close command to the requests
            # queue directly. If run() is still alive, it will exit gracefully. If not,
            # then there's nothing we can do anyway.
            self.reqs.put((_REQUEST_CLOSE, None, weakref.ref(Queue()), None))
        else:
            # we abuse 'select' to "iter" over a "--close--" statement so that we
            # can confirm the completion of close before joining the thread and
            # returning (by semaphore '--no more--'
            self.select_one(_REQUEST_CLOSE)
            self.join()


#
# This is here for .github/workflows/release.yml
#
if __name__ == '__main__':
    print(__version__)

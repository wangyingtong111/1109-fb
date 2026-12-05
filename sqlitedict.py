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


class SqliteDictReadViewError(RuntimeError):
    """Raised when a held read view cannot continue from its snapshot."""

    def __init__(self, reason, cause=None):
        self.reason = reason
        self.cause = cause
        super(SqliteDictReadViewError, self).__init__(reason)


class SqliteDictReadViewClosed(SqliteDictReadViewError):
    """Raised when reading from an explicitly closed read view."""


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


class SqliteDict(DictClass):
    VALID_FLAGS = ['c', 'r', 'w', 'n']

    def __init__(self, filename=None, tablename='unnamed', flag='c',
                 autocommit=False, journal_mode="DELETE", encode=encode,
                 decode=decode, encode_key=identity, decode_key=identity,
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

        The `timeout` defines the maximum time (in seconds) to wait for initial Thread startup.

        """
        self.in_temp = filename is None
        if self.in_temp:
            fd, filename = tempfile.mkstemp(prefix='sqldict')
            os.close(fd)

        if flag not in SqliteDict.VALID_FLAGS:
            raise RuntimeError("Unrecognized flag: %s" % flag)
        self.flag = flag

        is_new_database = filename == ':memory:'
        if not is_new_database:
            try:
                is_new_database = not os.path.exists(filename) or os.path.getsize(filename) == 0
            except OSError:
                is_new_database = False
        if flag == 'n':
            if os.path.exists(filename):
                os.remove(filename)
            is_new_database = True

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
        self.encode_key = encode_key
        self.decode_key = decode_key
        self.timeout = timeout
        self._outer_stack = outer_stack

        logger.debug("opening Sqlite table %r in %r" % (tablename, filename))
        self.conn = self._new_conn()
        if self.flag == 'r':
            if self.tablename not in SqliteDict.get_tablenames(self.filename):
                msg = 'Refusing to create a new table "%s" in read-only DB mode' % tablename
                raise RuntimeError(msg)
        else:
            MAKE_TABLE = (
                'CREATE TABLE IF NOT EXISTS "%s" '
                '(key TEXT PRIMARY KEY, value BLOB, seq INTEGER)'
            ) % self.tablename
            self.conn.execute(MAKE_TABLE)
            self._ensure_insertion_order(check_columns=not is_new_database)
            self.conn.commit()
        if flag == 'w':
            self.clear()

    def _ensure_insertion_order(self, check_columns=True):
        """Add and populate the persistent insertion-order column if needed."""
        if check_columns:
            GET_COLUMNS = 'PRAGMA table_info("%s")' % self.tablename
            columns = [row[1] for row in self.conn.select(GET_COLUMNS)]

            if 'seq' not in columns:
                ADD_COLUMN = 'ALTER TABLE "%s" ADD COLUMN seq INTEGER' % self.tablename
                self.conn.execute(ADD_COLUMN)
                INITIALISE_ORDER = (
                    'UPDATE "%s" SET seq = rowid WHERE seq IS NULL'
                ) % self.tablename
                self.conn.execute(INITIALISE_ORDER)

        CREATE_ORDER_INDEX = (
            'CREATE UNIQUE INDEX IF NOT EXISTS "%s__sqlitedict_seq" ON "%s" (seq)'
        ) % (self.tablename, self.tablename)
        self.conn.execute(CREATE_ORDER_INDEX)
        self.conn.commit()

    def _new_conn(self):
        return SqliteMultithread(
            self.filename,
            autocommit=self.autocommit,
            journal_mode=self.journal_mode,
            outer_stack=self._outer_stack,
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
        GET_LEN = 'SELECT COUNT(*) FROM "%s"' % self.tablename
        rows = self.conn.select_one(GET_LEN)[0]
        return rows if rows is not None else 0

    def __bool__(self):
        # No elements is False, otherwise True
        GET_MAX = 'SELECT MAX(ROWID) FROM "%s"' % self.tablename
        m = self.conn.select_one(GET_MAX)[0]
        # Explicit better than implicit and bla bla
        return True if m is not None else False

    def _iterkeys(self):
        GET_KEYS = 'SELECT key FROM "%s" ORDER BY rowid' % self.tablename
        for key in self.conn.select(GET_KEYS):
            yield self.decode_key(key[0])

    def iterkeys(self, page_size=None):
        if page_size is not None:
            return self.read_view(page_size=page_size, kind='keys')
        return self._iterkeys()

    def _itervalues(self):
        GET_VALUES = 'SELECT value FROM "%s" ORDER BY rowid' % self.tablename
        for value in self.conn.select(GET_VALUES):
            yield self.decode(value[0])

    def itervalues(self, page_size=None):
        if page_size is not None:
            return self.read_view(page_size=page_size, kind='values')
        return self._itervalues()

    def _iteritems(self):
        GET_ITEMS = 'SELECT key, value FROM "%s" ORDER BY rowid' % self.tablename
        for key, value in self.conn.select(GET_ITEMS):
            yield self.decode_key(key), self.decode(value)

    def iteritems(self, page_size=None):
        if page_size is not None:
            return self.read_view(page_size=page_size, kind='items')
        return self._iteritems()

    def keys(self, page_size=None):
        return self.iterkeys(page_size=page_size)

    def values(self, page_size=None):
        return self.itervalues(page_size=page_size)

    def items(self, page_size=None):
        return self.iteritems(page_size=page_size)

    def read_view(self, page_size=100, kind='items', batch_size=None):
        """Open a held, snapshot-backed read view that is consumed in pages.

        The returned view keeps the rows and their insertion order fixed at the
        moment it was opened. Each call to ``next_page`` reads at most one page;
        the complete mapping is never materialised in memory. The snapshot is
        independent of the normal SqliteDict connection, so another connection
        may continue to update and commit while this view is being consumed.

        ``kind`` may be ``'items'``, ``'keys'`` or ``'values'``. ``page_size``
        controls how many rows are returned per page. ``batch_size`` is accepted
        as a synonym for callers that use batch terminology.
        """
        if batch_size is not None:
            page_size = batch_size
        return SqliteDictReadView(self, page_size=page_size, kind=kind)

    def iter_pages(self, page_size=100, kind='items', batch_size=None):
        """Return a held read view; iterating it yields pages of rows."""
        return self.read_view(page_size=page_size, kind=kind, batch_size=batch_size)

    def paginate(self, page_size=100, kind='items', batch_size=None):
        """Alias for :meth:`iter_pages`."""
        return self.iter_pages(page_size=page_size, kind=kind, batch_size=batch_size)

    def iter_batches(self, page_size=100, kind='items', batch_size=None):
        """Alias for :meth:`iter_pages` for batch-oriented callers."""
        return self.iter_pages(page_size=page_size, kind=kind, batch_size=batch_size)

    def paged_items(self, page_size=100, batch_size=None):
        """Return a held read view that yields pages of ``(key, value)`` pairs."""
        return self.read_view(page_size=page_size, kind='items', batch_size=batch_size)

    def __contains__(self, key):
        HAS_ITEM = 'SELECT 1 FROM "%s" WHERE key = ?' % self.tablename
        return self.conn.select_one(HAS_ITEM, (self.encode_key(key),)) is not None

    def __getitem__(self, key):
        GET_ITEM = 'SELECT value FROM "%s" WHERE key = ?' % self.tablename
        item = self.conn.select_one(GET_ITEM, (self.encode_key(key),))
        if item is None:
            raise KeyError(key)
        return self.decode(item[0])

    def __setitem__(self, key, value):
        if self.flag == 'r':
            raise RuntimeError('Refusing to write to read-only SqliteDict')

        # Keep the normal SQLite rowid semantics (REPLACE gives the rewritten
        # row a fresh physical position), but carry the persistent insertion
        # sequence for held read views.  An ordinary value update reuses its
        # old sequence; a delete followed by insert starts a new one.
        ADD_ITEM = (
            'INSERT OR REPLACE INTO "%s" (key, value, seq) '
            'VALUES (?, ?, COALESCE('
            '(SELECT seq FROM "%s" WHERE key = ?), '
            '(SELECT COALESCE(MAX(seq), 0) + 1 FROM "%s")))'
        ) % (self.tablename, self.tablename, self.tablename)
        encoded_key = self.encode_key(key)
        self.conn.execute(ADD_ITEM, (encoded_key, self.encode(value), encoded_key))
        if self.autocommit:
            self.commit()

    def __delitem__(self, key):
        if self.flag == 'r':
            raise RuntimeError('Refusing to delete from read-only SqliteDict')

        if key not in self:
            raise KeyError(key)
        DEL_ITEM = 'DELETE FROM "%s" WHERE key = ?' % self.tablename
        self.conn.execute(DEL_ITEM, (self.encode_key(key),))
        if self.autocommit:
            self.commit()

    def update(self, items=(), **kwds):
        if self.flag == 'r':
            raise RuntimeError('Refusing to update read-only SqliteDict')

        try:
            items = items.items()
        except AttributeError:
            pass
        items = [(self.encode_key(k), self.encode(v), self.encode_key(k)) for k, v in items]

        UPDATE_ITEMS = (
            'INSERT OR REPLACE INTO "%s" (key, value, seq) '
            'VALUES (?, ?, COALESCE('
            '(SELECT seq FROM "%s" WHERE key = ?), '
            '(SELECT COALESCE(MAX(seq), 0) + 1 FROM "%s")))'
        ) % (self.tablename, self.tablename, self.tablename)
        self.conn.executemany(UPDATE_ITEMS, items)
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


class SqliteDictReadView(object):
    """A held, snapshot-backed pagination view over a :class:`SqliteDict`.

    Rows are ordered by their SQLite rowid.  ``SqliteDict`` updates an existing
    key in place, so changing a value keeps its original position; deleting and
    re-inserting a key gives it a new position.  The snapshot is taken when the
    view is created, making the view independent from later writes.

    A view reads only the requested page from its snapshot.  Call :meth:`close`
    (or use it as a context manager) to release the snapshot and its SQLite
    connection.  An exhausted view closes itself after delivering its last
    page.
    """

    VALID_KINDS = ('items', 'keys', 'values')

    def __init__(self, db, page_size=100, kind='items'):
        if not isinstance(page_size, int) or isinstance(page_size, bool) or page_size <= 0:
            raise ValueError('page_size must be a positive integer')
        if kind not in self.VALID_KINDS:
            raise ValueError('kind must be one of %r' % (self.VALID_KINDS,))

        self.db = db
        self.page_size = page_size
        self.batch_size = page_size
        self.kind = kind
        self._last_order = None
        self._order_column = 'rowid'
        self._exhausted = False
        self._closed = False
        self._close_reason = None
        self._conn = None
        self._snapshot_path = None
        self._open_snapshot()

    @property
    def conn(self):
        """The private SQLite connection used to read this snapshot."""
        return self._conn

    @property
    def snapshot_path(self):
        """Path to the temporary SQLite snapshot, if one is still held."""
        return self._snapshot_path

    @property
    def closed(self):
        return self._closed

    @property
    def exhausted(self):
        return self._exhausted

    @property
    def close_reason(self):
        return self._close_reason

    @property
    def has_more(self):
        return not self._exhausted and not self._closed

    def _open_snapshot(self):
        fd, snapshot_path = tempfile.mkstemp(prefix='sqlitedict-read-view-', suffix='.sqlite')
        os.close(fd)
        self._snapshot_path = snapshot_path

        source = None
        try:
            if self.db.filename == ':memory:':
                # A normal second connection cannot see an in-memory database.
                # VACUUM INTO materialises the current database through the
                # existing worker connection, still without loading it into a
                # Python list.
                if self.db.conn is None:
                    raise RuntimeError('the source SqliteDict is closed')
                self.db.conn.select_one('VACUUM INTO ?', (snapshot_path,))
                self._conn = sqlite3.connect(snapshot_path, timeout=self.db.timeout)
            else:
                source = sqlite3.connect(self.db.filename, timeout=self.db.timeout)
                self._conn = sqlite3.connect(snapshot_path, timeout=self.db.timeout)
                source.backup(self._conn)

            self._conn.execute('PRAGMA query_only = ON')
            GET_COLUMNS = 'PRAGMA table_info("%s")' % self.db.tablename
            columns = [row[1] for row in self._conn.execute(GET_COLUMNS)]
            self._order_column = 'seq' if 'seq' in columns else 'rowid'
        except Exception as exc:
            self._release_resources()
            reason = 'unable to establish held read view: %s' % exc
            raise SqliteDictReadViewError(reason, cause=exc)
        finally:
            if source is not None:
                source.close()

    def _release_resources(self):
        conn = self._conn
        self._conn = None
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass

        snapshot_path = self._snapshot_path
        self._snapshot_path = None
        if snapshot_path:
            try:
                os.remove(snapshot_path)
            except OSError:
                pass

    def _query_page(self):
        limit = self.page_size + 1
        order_column = self._order_column
        if self._last_order is None:
            query = (
                'SELECT %s, key, value FROM "%s" ORDER BY %s LIMIT ?'
            ) % (order_column, self.db.tablename, order_column)
            args = (limit,)
        else:
            query = (
                'SELECT %s, key, value FROM "%s" '
                'WHERE %s > ? ORDER BY %s LIMIT ?'
            ) % (order_column, self.db.tablename, order_column, order_column)
            args = (self._last_order, limit)
        return self._conn.execute(query, args).fetchall()

    def _decode_page(self, rows):
        if self.kind == 'keys':
            return [self.db.decode_key(row[1]) for row in rows]
        if self.kind == 'values':
            return [self.db.decode(row[2]) for row in rows]
        return [(self.db.decode_key(row[1]), self.db.decode(row[2])) for row in rows]

    def next_page(self):
        """Return the next page, or an empty list once the view is exhausted."""
        if self._exhausted:
            return []
        if self._closed:
            reason = self._close_reason or 'read view has been released'
            raise SqliteDictReadViewClosed(
                'cannot restore held read view: %s' % reason
            )

        try:
            rows = self._query_page()
        except Exception as exc:
            reason = 'cannot restore held read view from its snapshot: %s' % exc
            self.close(reason=reason)
            raise SqliteDictReadViewError(reason, cause=exc)

        has_more = len(rows) > self.page_size
        rows = rows[:self.page_size]
        page = self._decode_page(rows)

        if rows:
            self._last_order = rows[-1][0]
        if not has_more:
            self._exhausted = True
            self.close(reason='read view exhausted')
        return page

    def read_page(self):
        """Alias for :meth:`next_page`."""
        return self.next_page()

    def next_batch(self):
        """Alias for :meth:`next_page` for batch-oriented callers."""
        return self.next_page()

    def read_batch(self):
        """Alias for :meth:`next_page` for batch-oriented callers."""
        return self.next_page()

    def page(self):
        """Alias for :meth:`next_page`."""
        return self.next_page()

    def close(self, reason=None):
        """Release the snapshot connection and temporary database."""
        if self._closed:
            return
        self._close_reason = reason
        self._closed = True
        self._release_resources()

    release = close

    def __enter__(self):
        if self._closed:
            raise SqliteDictReadViewClosed('cannot enter a closed read view')
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close(reason='read view closed by context manager')
        return False

    def __iter__(self):
        return self

    def __next__(self):
        page = self.next_page()
        if not page:
            raise StopIteration
        return page

    next = __next__

    def __del__(self):
        try:
            self.close(reason='read view garbage collected')
        except Exception:
            pass


# Friendly aliases for callers that import the view type directly.
ReadView = SqliteDictReadView
SqliteDictViewError = SqliteDictReadViewError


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

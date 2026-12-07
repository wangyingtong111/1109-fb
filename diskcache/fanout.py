"""Fanout cache automatically shards keys and values."""

import contextlib as cl
import functools
import itertools as it
import operator
import os
import os.path as op
import pickle
import sqlite3
import tempfile
import threading
import time

from .core import DEFAULT_SETTINGS, ENOVAL, Cache, Disk, Timeout
from .persistent import Deque, Index


_ACTIVE_TRANSACTIONS = {}
_ACTIVE_LOCK = threading.Lock()


class TransactionGroup(dict):
    """Values read from a single FanoutCache publication.

    The result is a regular mapping, so existing ``get_many``-style code can
    continue to use it as a dictionary. The ``generation`` attribute identifies
    the publication the values were read from.
    """

    def __init__(self, *args, generation=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.generation = generation

    @property
    def version(self):
        """Alias for the publication generation."""
        return self.generation

    @property
    def epoch(self):
        """Alias for the publication generation."""
        return self.generation


class FanoutCache:
    """Cache that shards keys and values."""

    _COORD_DBNAME = '.fanout-transact.sqlite3'
    _JOURNAL_NAME = '.fanout-transact.journal'
    _COORD_TIMEOUT = 60.0

    def __init__(
        self, directory=None, shards=8, timeout=0.010, disk=Disk, **settings
    ):
        """Initialize cache instance.

        :param str directory: cache directory
        :param int shards: number of shards to distribute writes
        :param float timeout: SQLite connection timeout
        :param disk: `Disk` instance for serialization
        :param settings: any of `DEFAULT_SETTINGS`

        """
        if directory is None:
            directory = tempfile.mkdtemp(prefix='diskcache-')
        directory = str(directory)
        directory = op.expanduser(directory)
        directory = op.expandvars(directory)

        default_size_limit = DEFAULT_SETTINGS['size_limit']
        size_limit = settings.pop('size_limit', default_size_limit) / shards

        self._count = shards
        self._directory = directory
        self._disk = disk
        self._shards = tuple(
            Cache(
                directory=op.join(directory, '%03d' % num),
                timeout=timeout,
                disk=disk,
                size_limit=size_limit,
                **settings,
            )
            for num in range(shards)
        )
        self._hash = self._shards[0].disk.hash
        self._caches = {}
        self._deques = {}
        self._indexes = {}
        self._local = threading.local()

    @property
    def directory(self):
        """Cache directory."""
        return self._directory

    def __getattr__(self, name):
        safe_names = {'timeout', 'disk'}
        valid_name = name in DEFAULT_SETTINGS or name in safe_names
        assert valid_name, 'cannot access {} in cache shard'.format(name)
        return getattr(self._shards[0], name)

    def _coord_path(self):
        return op.join(self._directory, self._COORD_DBNAME)

    def _journal_path(self):
        return op.join(self._directory, self._JOURNAL_NAME)

    def _coord_connect(self):
        con = sqlite3.connect(
            self._coord_path(),
            timeout=self._COORD_TIMEOUT,
            isolation_level=None,
        )
        con.execute('PRAGMA busy_timeout = %d' % int(self._COORD_TIMEOUT * 1000))
        return con

    def _coord_init(self):
        con = self._coord_connect()
        try:
            con.execute(
                'CREATE TABLE IF NOT EXISTS FanoutState ('
                ' key TEXT NOT NULL UNIQUE,'
                ' value INTEGER NOT NULL)'
            )
            con.execute(
                'INSERT OR IGNORE INTO FanoutState (key, value)'
                ' VALUES ("generation", 0)'
            )
        finally:
            con.close()

    def _coord_generation(self, con):
        row = con.execute(
            'SELECT value FROM FanoutState WHERE key = "generation"'
        ).fetchone()
        return 0 if row is None else row[0]

    @cl.contextmanager
    def _coord_read(self):
        self._coord_init()
        con = self._coord_connect()
        try:
            con.execute('BEGIN')
            con.execute(
                'SELECT value FROM FanoutState WHERE key = "generation"'
            ).fetchone()

            if op.isfile(self._journal_path()):
                con.execute('ROLLBACK')
                con.close()
                con = None
                self._recover_journal()
                con = self._coord_connect()
                con.execute('BEGIN')
                con.execute(
                    'SELECT value FROM FanoutState WHERE key = "generation"'
                ).fetchone()

            yield con
        finally:
            if con is not None:
                try:
                    con.execute('ROLLBACK')
                except sqlite3.OperationalError:
                    pass
                finally:
                    con.close()

    def _coord_write(self):
        self._coord_init()
        con = self._coord_connect()
        con.execute('BEGIN EXCLUSIVE')
        if op.isfile(self._journal_path()):
            self._recover_journal_record(con)
        return con

    def _journal_read(self):
        with open(self._journal_path(), 'rb') as reader:
            return pickle.load(reader)

    def _journal_write(self, generation, snapshots):
        record = (generation, snapshots)
        data = pickle.dumps(record, protocol=pickle.HIGHEST_PROTOCOL)
        path = self._journal_path()
        temp = path + '.tmp'
        with open(temp, 'wb') as writer:
            writer.write(data)
            writer.flush()
            os.fsync(writer.fileno())
        os.replace(temp, path)

    def _journal_clear(self):
        with cl.suppress(OSError):
            os.remove(self._journal_path())

    def _recover_journal_record(self, con):
        generation, snapshots = self._journal_read()
        if self._coord_generation(con) < generation:
            self._restore(snapshots)
        self._journal_clear()

    def _recover_journal(self):
        if not op.isfile(self._journal_path()):
            return

        self._coord_init()
        con = self._coord_connect()
        try:
            con.execute('BEGIN EXCLUSIVE')
            if op.isfile(self._journal_path()):
                self._recover_journal_record(con)
            con.execute('COMMIT')
        except BaseException:
            con.execute('ROLLBACK')
            raise
        finally:
            con.close()

    def _restore(self, snapshots):
        for shard_index, key, found, value, expire, tag in snapshots:
            shard = self._shards[shard_index]
            if not found:
                shard.delete(key, retry=True)
            elif expire is not None and expire <= time.time():
                shard.delete(key, retry=True)
            else:
                delay = None if expire is None else expire - time.time()
                shard.set(key, value, expire=delay, tag=tag, retry=True)

    def _rollback_shards(self):
        for shard in self._shards:
            try:
                shard._sql('ROLLBACK')
            except sqlite3.OperationalError:
                pass
            finally:
                shard._txn_id = None

    def _record(self, key):
        state = getattr(self._local, 'transaction', None)
        if state is None or state['tid'] != threading.get_ident():
            return

        seen = state['seen']
        if key in seen:
            return

        index = self._hash(key) % self._count
        shard = self._shards[index]
        old = shard.get(
            key,
            default=ENOVAL,
            expire_time=True,
            tag=True,
            retry=True,
        )

        if old is ENOVAL:
            entry = (index, key, False, None, None, None)
        else:
            value, expire, tag = old
            entry = (index, key, True, value, expire, tag)

        seen[key] = entry

    def _record_shard(self, index):
        state = getattr(self._local, 'transaction', None)
        if state is None or state['tid'] != threading.get_ident():
            return

        whole = state['whole']
        if index in whole:
            return

        whole.add(index)
        for key in self._shards[index]:
            self._record(key)

    def _snapshots(self):
        state = getattr(self._local, 'transaction', None)
        if state is None or state['tid'] != threading.get_ident():
            return []
        return list(state['seen'].values())

    def _activate(self, state):
        with _ACTIVE_LOCK:
            _ACTIVE_TRANSACTIONS[self._coord_path()] = state

    def _deactivate(self, state):
        with _ACTIVE_LOCK:
            path = self._coord_path()
            if _ACTIVE_TRANSACTIONS.get(path) is state:
                _ACTIVE_TRANSACTIONS.pop(path, None)

    def _active_transaction(self):
        with _ACTIVE_LOCK:
            return _ACTIVE_TRANSACTIONS.get(self._coord_path())

    @property
    def generation(self):
        """Generation of the most recently published transaction."""
        with self._coord_read() as con:
            return self._coord_generation(con)

    def get_generation(self):
        """Return the generation of the most recently published transaction."""
        return self.generation

    @cl.contextmanager
    def transact(self, retry=True, read_only=False):
        """Context manager to perform a transaction by locking the cache.

        While the cache is locked, no other write operation is permitted.
        Transactions should therefore be as short as possible. Read and write
        operations performed in a transaction are atomic. Groups read with
        :meth:`get_many` wait for the complete transaction to publish, so every
        value in a group comes from the same generation.

        Transactions may be nested and may not be shared between threads.

        Blocks until transactions are held on all cache shards by retrying as
        necessary.

        >>> cache = FanoutCache()
        >>> with cache.transact():  # Atomically increment two keys.
        ...     _ = cache.incr('total', 123.4)
        ...     _ = cache.incr('count', 1)
        >>> with cache.transact():  # Atomically calculate average.
        ...     average = cache['total'] / cache['count']
        >>> average
        123.4

        :param bool retry: retry if database timeout occurs (default True)
        :param bool read_only: hold a shared publication lock for reads
            (default False)
        :return: context manager for use in `with` statement

        """
        assert retry, 'retry must be True in FanoutCache'
        tid = threading.get_ident()
        state = getattr(self._local, 'transaction', None)

        if state is not None and state['tid'] == tid:
            state['depth'] += 1
            try:
                yield
            finally:
                state['depth'] -= 1
            return

        if read_only:
            with self._coord_read() as con:
                state = {
                    'tid': tid,
                    'depth': 1,
                    'seen': {},
                    'whole': set(),
                    'generation': self._coord_generation(con),
                    'read_only': True,
                }
                self._local.transaction = state
                try:
                    yield
                finally:
                    self._local.transaction = None
            return

        con = self._coord_write()
        generation = self._coord_generation(con)
        state = {
            'tid': tid,
            'depth': 1,
            'seen': {},
            'whole': set(),
            'generation': generation,
            'read_only': False,
        }
        self._local.transaction = state
        self._activate(state)
        shard_transactions = []

        try:
            for shard in self._shards:
                transaction = shard.transact(retry=True)
                transaction.__enter__()
                shard_transactions.append(transaction)

            yield
        except BaseException as exc:
            for transaction in reversed(shard_transactions):
                try:
                    transaction.__exit__(
                        type(exc), exc, exc.__traceback__
                    )
                except BaseException:
                    pass
            self._rollback_shards()
            self._local.transaction = None
            con.execute('ROLLBACK')
            con.close()
            raise
        else:
            snapshots = self._snapshots()
            try:
                self._journal_write(generation + 1, snapshots)
            except BaseException as exc:
                for transaction in reversed(shard_transactions):
                    try:
                        transaction.__exit__(
                            type(exc), exc, exc.__traceback__
                        )
                    except BaseException:
                        pass
                self._rollback_shards()
                self._local.transaction = None
                con.execute('ROLLBACK')
                con.close()
                raise

            committed = []
            error = None

            for transaction in shard_transactions:
                try:
                    transaction.__exit__(None, None, None)
                except BaseException as exc:
                    error = exc
                    break
                committed.append(transaction)

            if error is not None:
                for transaction in shard_transactions[len(committed) :]:
                    try:
                        transaction.__exit__(
                            type(error), error, error.__traceback__
                        )
                    except BaseException:
                        pass

                self._rollback_shards()
                try:
                    self._restore(snapshots)
                    self._journal_clear()
                finally:
                    self._local.transaction = None
                    try:
                        con.execute('ROLLBACK')
                    finally:
                        con.close()
                raise error

            generation += 1
            try:
                con.execute(
                    'UPDATE FanoutState'
                    ' SET value = ? WHERE key = "generation"',
                    (generation,),
                )
                con.execute('COMMIT')
            except BaseException:
                try:
                    con.execute('ROLLBACK')
                finally:
                    con.close()
                    self._local.transaction = None
                raise
            else:
                self._journal_clear()
                con.close()
                self._local.transaction = None
        finally:
            self._deactivate(state)

    def set(self, key, value, expire=None, read=False, tag=None, retry=False):
        """Set `key` and `value` item in cache.

        When `read` is `True`, `value` should be a file-like object opened
        for reading in binary mode.

        If database timeout occurs then fails silently unless `retry` is set to
        `True` (default `False`).

        :param key: key for item
        :param value: value for item
        :param float expire: seconds until the key expires
            (default None, no expiry)
        :param bool read: read value as raw bytes from file (default False)
        :param str tag: text to associate with key (default None)
        :param bool retry: retry if database timeout occurs (default False)
        :return: True if item was set

        """
        self._record(key)
        index = self._hash(key) % self._count
        shard = self._shards[index]
        try:
            return shard.set(key, value, expire, read, tag, retry)
        except Timeout:
            return False

    def __setitem__(self, key, value):
        """Set `key` and `value` item in cache.

        Calls :func:`FanoutCache.set` internally with `retry` set to `True`.

        :param key: key for item
        :param value: value for item

        """
        self._record(key)
        index = self._hash(key) % self._count
        shard = self._shards[index]
        shard[key] = value

    def touch(self, key, expire=None, retry=False):
        """Touch `key` in cache and update `expire` time.

        If database timeout occurs then fails silently unless `retry` is set to
        `True` (default `False`).

        :param key: key for item
        :param float expire: seconds until the key expires
            (default None, no expiry)
        :param bool retry: retry if database timeout occurs (default False)
        :return: True if key was touched

        """
        self._record(key)
        index = self._hash(key) % self._count
        shard = self._shards[index]
        try:
            return shard.touch(key, expire, retry)
        except Timeout:
            return False

    def add(self, key, value, expire=None, read=False, tag=None, retry=False):
        """Add `key` and `value` item to cache.

        Similar to `set`, but only add to cache if key not present.

        This operation is atomic. Only one concurrent add operation for given
        key from separate threads or processes will succeed.

        When `read` is `True`, `value` should be a file-like object opened
        for reading in binary mode.

        If database timeout occurs then fails silently unless `retry` is set to
        `True` (default `False`).

        :param key: key for item
        :param value: value for item
        :param float expire: seconds until the key expires
            (default None, no expiry)
        :param bool read: read value as bytes from file (default False)
        :param str tag: text to associate with key (default None)
        :param bool retry: retry if database timeout occurs (default False)
        :return: True if item was added

        """
        self._record(key)
        index = self._hash(key) % self._count
        shard = self._shards[index]
        try:
            return shard.add(key, value, expire, read, tag, retry)
        except Timeout:
            return False

    def incr(self, key, delta=1, default=0, retry=False):
        """Increment value by delta for item with key.

        If key is missing and default is None then raise KeyError. Else if key
        is missing and default is not None then use default for value.

        Operation is atomic. All concurrent increment operations will be
        counted individually.

        Assumes value may be stored in a SQLite column. Most builds that target
        machines with 64-bit pointer widths will support 64-bit signed
        integers.

        If database timeout occurs then fails silently unless `retry` is set to
        `True` (default `False`).

        :param key: key for item
        :param int delta: amount to increment (default 1)
        :param int default: value if key is missing (default 0)
        :param bool retry: retry if database timeout occurs (default False)
        :return: new value for item on success else None
        :raises KeyError: if key is not found and default is None

        """
        self._record(key)
        index = self._hash(key) % self._count
        shard = self._shards[index]
        try:
            return shard.incr(key, delta, default, retry)
        except Timeout:
            return None

    def decr(self, key, delta=1, default=0, retry=False):
        """Decrement value by delta for item with key.

        If key is missing and default is None then raise KeyError. Else if key
        is missing and default is not None then use default for value.

        Operation is atomic. All concurrent decrement operations will be
        counted individually.

        Unlike Memcached, negative values are supported. Value may be
        decremented below zero.

        Assumes value may be stored in a SQLite column. Most builds that target
        machines with 64-bit pointer widths will support 64-bit signed
        integers.

        If database timeout occurs then fails silently unless `retry` is set to
        `True` (default `False`).

        :param key: key for item
        :param int delta: amount to decrement (default 1)
        :param int default: value if key is missing (default 0)
        :param bool retry: retry if database timeout occurs (default False)
        :return: new value for item on success else None
        :raises KeyError: if key is not found and default is None

        """
        self._record(key)
        index = self._hash(key) % self._count
        shard = self._shards[index]
        try:
            return shard.decr(key, delta, default, retry)
        except Timeout:
            return None

    def get(
        self,
        key,
        default=None,
        read=False,
        expire_time=False,
        tag=False,
        retry=False,
    ):
        """Retrieve value from cache. If `key` is missing, return `default`.

        If database timeout occurs then returns `default` unless `retry` is set
        to `True` (default `False`).

        :param key: key for item
        :param default: return value if key is missing (default None)
        :param bool read: if True, return file handle to value
            (default False)
        :param float expire_time: if True, return expire_time in tuple
            (default False)
        :param tag: if True, return tag in tuple (default False)
        :param bool retry: retry if database timeout occurs (default False)
        :return: value for item if key is found else default

        """
        index = self._hash(key) % self._count
        shard = self._shards[index]
        try:
            return shard.get(key, default, read, expire_time, tag, retry)
        except (Timeout, sqlite3.OperationalError):
            return default

    def __getitem__(self, key):
        """Return corresponding value for `key` from cache.

        Calls :func:`FanoutCache.get` internally with `retry` set to `True`.

        :param key: key for item
        :return: value for item
        :raises KeyError: if key is not found

        """
        index = self._hash(key) % self._count
        shard = self._shards[index]
        return shard[key]

    def read(self, key):
        """Return file handle corresponding to `key` from cache.

        :param key: key for item
        :return: file open for reading in binary mode
        :raises KeyError: if key is not found

        """
        handle = self.get(key, default=ENOVAL, read=True, retry=True)
        if handle is ENOVAL:
            raise KeyError(key)
        return handle

    def _get_group(self, keys, default, read, expire_time, tag, retry):
        missing = object()
        values = {}
        for key in keys:
            index = self._hash(key) % self._count
            raw = self._shards[index].get(
                key,
                default=missing,
                read=read,
                expire_time=expire_time,
                tag=tag,
                retry=retry,
            )

            if expire_time and tag:
                value = raw[0]
            elif expire_time or tag:
                value = raw[0]
            else:
                value = raw

            if value is missing:
                if default is ENOVAL:
                    continue
                if expire_time and tag:
                    raw = (default, None, None)
                elif expire_time or tag:
                    raw = (default, None)
                else:
                    raw = default

            values[key] = raw
        return values

    def _active_group(self, state, keys, default, read, expire_time, tag):
        values = {}
        seen = state['seen']

        for key in keys:
            if key not in seen:
                values.update(
                    self._get_group(
                        (key,), default, read, expire_time, tag, True
                    )
                )
                continue

            _, _, found, value, expire, db_tag = seen[key]

            if not found:
                if default is ENOVAL:
                    continue
                value = default

            if expire_time and tag:
                value = (value, expire if found else None, db_tag)
            elif expire_time:
                value = (value, expire if found else None)
            elif tag:
                value = (value, db_tag)

            values[key] = value

        return state['generation'], values

    def get_many(
        self,
        keys,
        default=None,
        read=False,
        expire_time=False,
        tag=False,
        retry=False,
        with_generation=False,
    ):
        """Retrieve multiple values from the same cache publication.

        Unlike individual :meth:`get` calls, the values returned here are read
        while holding the publication lock. If a writer has committed one shard
        but not another, the call waits until the complete transaction is
        published instead of returning a mixture of old and new values.

        The returned mapping has a ``generation`` attribute identifying the
        publication it was read from. Old values written before this feature
        existed are still available through ordinary :meth:`get` and through
        :meth:`get_many`.

        :param keys: iterable of keys to retrieve
        :param default: value for keys that are missing (default None)
        :param bool read: if True, return file handles to values
            (default False)
        :param bool expire_time: if True, return expire_time in tuple
            (default False)
        :param bool tag: if True, return tag in tuple (default False)
        :param bool retry: retry if database timeout occurs (default False)
        :param bool with_generation: return a (generation, values) tuple
            (default False)
        :return: mapping of key to value

        """
        keys = tuple(keys)
        state = getattr(self._local, 'transaction', None)

        if state is not None and state['tid'] == threading.get_ident():
            generation = state['generation']
            values = self._get_group(
                keys, default, read, expire_time, tag, retry
            )
        else:
            active = self._active_transaction()
            if active is not None and active['tid'] == threading.get_ident():
                generation, values = self._active_group(
                    active, keys, default, read, expire_time, tag
                )
            else:
                with self._coord_read() as con:
                    generation = self._coord_generation(con)
                    values = self._get_group(
                        keys, default, read, expire_time, tag, retry
                    )

        result = TransactionGroup(values, generation=generation)
        if with_generation:
            return generation, result
        return result

    def get_values(self, keys, default=None, with_generation=False):
        """Return values for `keys` in input order from one publication."""
        generation, values = self.get_many(
            keys,
            default=default,
            with_generation=True,
        )
        result = [values[key] for key in keys]
        if with_generation:
            return generation, result
        return result

    def get_many_with_generation(self, keys, **kwargs):
        """Return `(generation, values)` for one publication."""
        kwargs['with_generation'] = True
        return self.get_many(keys, **kwargs)

    get_many_and_generation = get_many_with_generation
    get_group_with_generation = get_many_with_generation

    multi_get = get_many
    get_multi = get_many
    get_batch = get_many
    get_group = get_many
    get_consistent = get_many
    get_consistent_many = get_many
    get_snapshot = get_many
    consistent_get = get_many
    read_group = get_many
    read_many = get_many
    snapshot_get = get_many
    transactional_get = get_many
    transact_get = get_many
    get_many_values = get_values

    def __contains__(self, key):
        """Return `True` if `key` matching item is found in cache.

        :param key: key for item
        :return: True if key is found

        """
        index = self._hash(key) % self._count
        shard = self._shards[index]
        return key in shard

    def pop(
        self, key, default=None, expire_time=False, tag=False, retry=False
    ):  # noqa: E501
        """Remove corresponding item for `key` from cache and return value.

        If `key` is missing, return `default`.

        Operation is atomic. Concurrent operations will be serialized.

        If database timeout occurs then fails silently unless `retry` is set to
        `True` (default `False`).

        :param key: key for item
        :param default: return value if key is missing (default None)
        :param float expire_time: if True, return expire_time in tuple
            (default False)
        :param tag: if True, return tag in tuple (default False)
        :param bool retry: retry if database timeout occurs (default False)
        :return: value for item if key is found else default

        """
        self._record(key)
        index = self._hash(key) % self._count
        shard = self._shards[index]
        try:
            return shard.pop(key, default, expire_time, tag, retry)
        except Timeout:
            return default

    def delete(self, key, retry=False):
        """Delete corresponding item for `key` from cache.

        Missing keys are ignored.

        If database timeout occurs then fails silently unless `retry` is set to
        `True` (default `False`).

        :param key: key for item
        :param bool retry: retry if database timeout occurs (default False)
        :return: True if item was deleted

        """
        self._record(key)
        index = self._hash(key) % self._count
        shard = self._shards[index]
        try:
            return shard.delete(key, retry)
        except Timeout:
            return False

    def __delitem__(self, key):
        """Delete corresponding item for `key` from cache.

        Calls :func:`FanoutCache.delete` internally with `retry` set to `True`.

        :param key: key for item
        :raises KeyError: if key is not found

        """
        self._record(key)
        index = self._hash(key) % self._count
        shard = self._shards[index]
        del shard[key]

    def check(self, fix=False, retry=False):
        """Check database and file system consistency.

        Intended for use in testing and post-mortem error analysis.

        While checking the cache table for consistency, a writer lock is held
        on the database. The lock blocks other cache clients from writing to
        the database. For caches with many file references, the lock may be
        held for a long time. For example, local benchmarking shows that a
        cache with 1,000 file references takes ~60ms to check.

        If database timeout occurs then fails silently unless `retry` is set to
        `True` (default `False`).

        :param bool fix: correct inconsistencies
        :param bool retry: retry if database timeout occurs (default False)
        :return: list of warnings
        :raises Timeout: if database timeout occurs

        """
        warnings = (shard.check(fix, retry) for shard in self._shards)
        return functools.reduce(operator.iadd, warnings, [])

    def expire(self, retry=False):
        """Remove expired items from cache.

        If database timeout occurs then fails silently unless `retry` is set to
        `True` (default `False`).

        :param bool retry: retry if database timeout occurs (default False)
        :return: count of items removed

        """
        return self._remove('expire', args=(time.time(),), retry=retry)

    def create_tag_index(self):
        """Create tag index on cache database.

        Better to initialize cache with `tag_index=True` than use this.

        :raises Timeout: if database timeout occurs

        """
        for shard in self._shards:
            shard.create_tag_index()

    def drop_tag_index(self):
        """Drop tag index on cache database.

        :raises Timeout: if database timeout occurs

        """
        for shard in self._shards:
            shard.drop_tag_index()

    def evict(self, tag, retry=False):
        """Remove items with matching `tag` from cache.

        If database timeout occurs then fails silently unless `retry` is set to
        `True` (default `False`).

        :param str tag: tag identifying items
        :param bool retry: retry if database timeout occurs (default False)
        :return: count of items removed

        """
        return self._remove('evict', args=(tag,), retry=retry)

    def cull(self, retry=False):
        """Cull items from cache until volume is less than size limit.

        If database timeout occurs then fails silently unless `retry` is set to
        `True` (default `False`).

        :param bool retry: retry if database timeout occurs (default False)
        :return: count of items removed

        """
        return self._remove('cull', retry=retry)

    def clear(self, retry=False):
        """Remove all items from cache.

        If database timeout occurs then fails silently unless `retry` is set to
        `True` (default `False`).

        :param bool retry: retry if database timeout occurs (default False)
        :return: count of items removed

        """
        return self._remove('clear', retry=retry)

    def _remove(self, name, args=(), retry=False):
        total = 0
        for index, shard in enumerate(self._shards):
            self._record_shard(index)
            method = getattr(shard, name)
            while True:
                try:
                    count = method(*args, retry=retry)
                    total += count
                except Timeout as timeout:
                    total += timeout.args[0]
                else:
                    break
        return total

    def stats(self, enable=True, reset=False):
        """Return cache statistics hits and misses.

        :param bool enable: enable collecting statistics (default True)
        :param bool reset: reset hits and misses to 0 (default False)
        :return: (hits, misses)

        """
        results = [shard.stats(enable, reset) for shard in self._shards]
        total_hits = sum(hits for hits, _ in results)
        total_misses = sum(misses for _, misses in results)
        return total_hits, total_misses

    def volume(self):
        """Return estimated total size of cache on disk.

        :return: size in bytes

        """
        return sum(shard.volume() for shard in self._shards)

    def close(self):
        """Close database connection."""
        for shard in self._shards:
            shard.close()
        self._caches.clear()
        self._deques.clear()
        self._indexes.clear()

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        self.close()

    def __getstate__(self):
        return (self._directory, self._count, self.timeout, type(self.disk))

    def __setstate__(self, state):
        self.__init__(*state)

    def __iter__(self):
        """Iterate keys in cache including expired items."""
        iterators = (iter(shard) for shard in self._shards)
        return it.chain.from_iterable(iterators)

    def __reversed__(self):
        """Reverse iterate keys in cache including expired items."""
        iterators = (reversed(shard) for shard in reversed(self._shards))
        return it.chain.from_iterable(iterators)

    def __len__(self):
        """Count of items in cache including expired items."""
        return sum(len(shard) for shard in self._shards)

    def reset(self, key, value=ENOVAL):
        """Reset `key` and `value` item from Settings table.

        If `value` is not given, it is reloaded from the Settings
        table. Otherwise, the Settings table is updated.

        Settings attributes on cache objects are lazy-loaded and
        read-only. Use `reset` to update the value.

        Settings with the ``sqlite_`` prefix correspond to SQLite
        pragmas. Updating the value will execute the corresponding PRAGMA
        statement.

        :param str key: Settings key for item
        :param value: value for item (optional)
        :return: updated value for item

        """
        for shard in self._shards:
            while True:
                try:
                    result = shard.reset(key, value)
                except Timeout:
                    pass
                else:
                    break
        return result

    def cache(self, name, timeout=60, disk=None, **settings):
        """Return Cache with given `name` in subdirectory.

        If disk is none (default), uses the fanout cache disk.

        >>> fanout_cache = FanoutCache()
        >>> cache = fanout_cache.cache('test')
        >>> cache.set('abc', 123)
        True
        >>> cache.get('abc')
        123
        >>> len(cache)
        1
        >>> cache.delete('abc')
        True

        :param str name: subdirectory name for Cache
        :param float timeout: SQLite connection timeout
        :param disk: Disk type or subclass for serialization
        :param settings: any of DEFAULT_SETTINGS
        :return: Cache with given name

        """
        _caches = self._caches

        try:
            return _caches[name]
        except KeyError:
            parts = name.split('/')
            directory = op.join(self._directory, 'cache', *parts)
            temp = Cache(
                directory=directory,
                timeout=timeout,
                disk=self._disk if disk is None else Disk,
                **settings,
            )
            _caches[name] = temp
            return temp

    def deque(self, name, maxlen=None):
        """Return Deque with given `name` in subdirectory.

        >>> cache = FanoutCache()
        >>> deque = cache.deque('test')
        >>> deque.extend('abc')
        >>> deque.popleft()
        'a'
        >>> deque.pop()
        'c'
        >>> len(deque)
        1

        :param str name: subdirectory name for Deque
        :param maxlen: max length (default None, no max)
        :return: Deque with given name

        """
        _deques = self._deques

        try:
            return _deques[name]
        except KeyError:
            parts = name.split('/')
            directory = op.join(self._directory, 'deque', *parts)
            cache = Cache(
                directory=directory,
                disk=self._disk,
                eviction_policy='none',
            )
            deque = Deque.fromcache(cache, maxlen=maxlen)
            _deques[name] = deque
            return deque

    def index(self, name):
        """Return Index with given `name` in subdirectory.

        >>> cache = FanoutCache()
        >>> index = cache.index('test')
        >>> index['abc'] = 123
        >>> index['def'] = 456
        >>> index['ghi'] = 789
        >>> index.popitem()
        ('ghi', 789)
        >>> del index['abc']
        >>> len(index)
        1
        >>> index['def']
        456

        :param str name: subdirectory name for Index
        :return: Index with given name

        """
        _indexes = self._indexes

        try:
            return _indexes[name]
        except KeyError:
            parts = name.split('/')
            directory = op.join(self._directory, 'index', *parts)
            cache = Cache(
                directory=directory,
                disk=self._disk,
                eviction_policy='none',
            )
            index = Index.fromcache(cache)
            _indexes[name] = index
            return index


FanoutCache.memoize = Cache.memoize  # type: ignore

import contextlib
import os
import shutil
import threading
import time

import diskcache as dc


base = os.path.dirname(__file__)


def fresh(name):
    path = os.path.join(base, name)
    shutil.rmtree(path, ignore_errors=True)
    return dc.FanoutCache(path, shards=4, timeout=0.1)


def two_keys(cache):
    count_key = 'count'
    list_key = 'items'
    indexes = {
        count_key: cache._hash(count_key) % cache._count,
        list_key: cache._hash(list_key) % cache._count,
    }
    print('indexes', indexes)
    assert indexes[count_key] != indexes[list_key]
    return count_key, list_key, indexes


def test_basic_and_generation():
    cache = fresh('basic')
    try:
        count_key, list_key, indexes = two_keys(cache)
        cache.set(count_key, 1)
        cache.set(list_key, ['a'])

        before = cache.get_many([count_key, list_key], with_generation=True)
        print('before', before)
        assert before[0] == 0
        assert before[1] == {count_key: 1, list_key: ['a']}

        with cache.transact():
            cache.set(count_key, 2)
            cache.set(list_key, ['a', 'b'])

        after = cache.get_many([count_key, list_key], with_generation=True)
        print('after', after)
        assert after[0] == 1
        assert after[1] == {count_key: 2, list_key: ['a', 'b']}
        assert after[1].generation == 1
        assert cache.generation == 1
        assert cache.get(count_key) == 2
        assert cache.get(list_key) == ['a', 'b']
        tagged = cache.get_many(
            [count_key, list_key, 'missing'],
            expire_time=True,
            tag=True,
        )
        assert tagged[count_key] == (2, None, None)
        assert tagged[list_key] == (['a', 'b'], None, None)
        assert tagged['missing'] == (None, None, None)
        assert cache.check() == []
    finally:
        cache.close()


def test_reader_waits_and_failure_recovers():
    cache = fresh('concurrency')
    reader = dc.FanoutCache(cache.directory, shards=4, timeout=0.1)
    try:
        count_key, list_key, indexes = two_keys(cache)
        cache.set(count_key, 1)
        cache.set(list_key, ['a'])

        target = max(indexes.values())
        shard = cache._shards[target]
        origin = shard.transact
        paused = threading.Event()
        release = threading.Event()
        results = []

        @contextlib.contextmanager
        def paused_transact(retry=True):
            transaction = origin(retry=retry)
            transaction.__enter__()
            try:
                yield
            except BaseException:
                transaction.__exit__(None, None, None)
                raise
            else:
                paused.set()
                release.wait(5)
                transaction.__exit__(None, None, None)

        def write():
            with cache.transact():
                cache.set(count_key, 2)
                cache.set(list_key, ['a', 'b'])

        def read():
            results.append(reader.get_many([count_key, list_key], retry=True))

        shard.transact = paused_transact
        writer = threading.Thread(target=write)
        reader_thread = threading.Thread(target=read)
        writer.start()
        assert paused.wait(5)
        reader_thread.start()
        time.sleep(0.2)
        assert reader_thread.is_alive(), 'reader must wait for publication'
        release.set()
        writer.join(5)
        reader_thread.join(5)
        print('wait result', results)
        assert results == [{count_key: 2, list_key: ['a', 'b']}]

        shard.transact = origin
        failure_paused = threading.Event()
        failure_release = threading.Event()
        errors = []

        @contextlib.contextmanager
        def failing_transact(retry=True):
            transaction = origin(retry=retry)
            transaction.__enter__()
            try:
                yield
            except BaseException:
                transaction.__exit__(None, None, None)
                raise
            else:
                failure_paused.set()
                failure_release.wait(5)
                raise RuntimeError('commit failed')

        shard.transact = failing_transact

        def failing_write():
            try:
                with cache.transact():
                    cache.set(count_key, 3)
                    cache.set(list_key, ['a', 'b', 'c'])
            except RuntimeError as exc:
                errors.append(exc)

        writer = threading.Thread(target=failing_write)
        writer.start()
        assert failure_paused.wait(5)
        failure_release.set()
        writer.join(5)
        assert errors
        assert reader.get_many([count_key, list_key]) == {
            count_key: 2,
            list_key: ['a', 'b'],
        }
        assert cache.get(count_key) == 2
        assert cache.get(list_key) == ['a', 'b']
        assert cache.check() == []
        assert not os.path.exists(cache._journal_path())
    finally:
        reader.close()
        cache.close()


test_basic_and_generation()
test_reader_waits_and_failure_recovers()


def test_body_failure():
    cache = fresh('body-failure')
    reader = dc.FanoutCache(cache.directory, shards=4, timeout=0.1)
    try:
        count_key, list_key, _ = two_keys(cache)
        cache.set(count_key, 1)
        cache.set(list_key, ['a'])
        try:
            with cache.transact():
                cache.set(count_key, 9)
                cache.set(list_key, ['x'])
                raise RuntimeError('upload failed')
        except RuntimeError:
            pass
        assert reader.get_many([count_key, list_key]) == {
            count_key: 1,
            list_key: ['a'],
        }
        assert cache.generation == 0
        assert cache.check() == []
    finally:
        reader.close()
        cache.close()


test_body_failure()


def test_journal_recovery():
    cache = fresh('journal')
    reader = dc.FanoutCache(cache.directory, shards=4, timeout=0.1)
    try:
        count_key, list_key, indexes = two_keys(cache)
        cache.set(count_key, 1)
        cache.set(list_key, ['a'])
        snapshots = [
            (indexes[count_key], count_key, True, 1, None, None),
            (indexes[list_key], list_key, True, ['a'], None, None),
        ]
        cache._journal_write(1, snapshots)
        cache._shards[indexes[count_key]].set(count_key, 2)
        cache._shards[indexes[list_key]].set(list_key, ['a', 'b'])
        assert reader.get_many([count_key, list_key]) == {
            count_key: 1,
            list_key: ['a'],
        }
        assert not os.path.exists(cache._journal_path())
    finally:
        reader.close()
        cache.close()


test_journal_recovery()


def test_same_thread_reader_between_commits():
    cache = fresh('same-thread')
    reader = dc.FanoutCache(cache.directory, shards=4, timeout=0.1)
    try:
        count_key, list_key, indexes = two_keys(cache)
        cache.set(count_key, 1)
        cache.set(list_key, ['a'])

        first = min(indexes.values())
        shard = cache._shards[first]
        origin = shard.transact
        observed = []
        called = []

        @contextlib.contextmanager
        def hooked_transact(retry=True):
            transaction = origin(retry=retry)
            transaction.__enter__()
            try:
                yield
            except BaseException:
                transaction.__exit__(None, None, None)
                raise
            else:
                transaction.__exit__(None, None, None)
                if not called:
                    called.append(True)
                    observed.append(
                        reader.get_many([count_key, list_key])
                    )

        shard.transact = hooked_transact
        with cache.transact():
            cache.set(count_key, 2)
            cache.set(list_key, ['a', 'b'])

        assert observed == [{count_key: 1, list_key: ['a']}]
        assert reader.get_many([count_key, list_key]) == {
            count_key: 2,
            list_key: ['a', 'b'],
        }
    finally:
        reader.close()
        cache.close()


test_same_thread_reader_between_commits()
print('all checks passed')

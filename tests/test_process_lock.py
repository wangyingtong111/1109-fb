# -*- coding: utf-8 -*-

# Copyright 2011 OpenStack Foundation.
# Copyright 2011 Justin Santa Barbara
#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

import contextlib
import errno
import multiprocessing
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import pytest

from fasteners import process_lock as pl
from fasteners.process_mechanism import _interprocess_mechanism

WIN32 = os.name == 'nt'

REENTRANT_CHILD_CODE = """
import sys

from fasteners import process_lock as pl

lock = pl.InterProcessLock(sys.argv[1], reentrant=True)
got = lock.acquire(blocking=False)
if got:
    lock.release()
sys.exit(0 if got else 1)
"""


def _child_can_acquire_reentrant(lock_file):
    result = subprocess.run(
        [sys.executable, '-c', REENTRANT_CHILD_CODE, lock_file],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
    assert result.returncode in (0, 1), result.stderr.decode()
    return result.returncode == 0


def _thread_can_acquire(lock):
    result = []

    def attempt():
        result.append(lock.acquire(blocking=False))
        if result[-1]:
            lock.release()

    thread = threading.Thread(target=attempt)
    thread.start()
    thread.join(10)
    assert not thread.is_alive()
    return result[0]


@pytest.fixture()
def mechanism_calls(monkeypatch):
    calls = {'trylock': 0, 'unlock': 0}
    old_trylock = _interprocess_mechanism.trylock
    old_unlock = _interprocess_mechanism.unlock

    def trylock(lockfile):
        old_trylock(lockfile)
        calls['trylock'] += 1

    def unlock(lockfile):
        old_unlock(lockfile)
        calls['unlock'] += 1

    monkeypatch.setattr(_interprocess_mechanism, 'trylock', trylock)
    monkeypatch.setattr(_interprocess_mechanism, 'unlock', unlock)
    return calls


@contextlib.contextmanager
def scoped_child_processes(children, timeout=0.1, exitcode=0):
    for child in children:
        child.daemon = True
        child.start()
    yield
    start = time.time()
    timed_out = 0

    for child in children:
        child.join(max(timeout - (time.time() - start), 0))
        if child.is_alive():
            timed_out += 1
        child.terminate()

    if timed_out:
        msg = "{} child processes killed due to timeout\n".format(timed_out)
        sys.stderr.write(msg)

    if exitcode is not None:
        for child in children:
            c_code = child.exitcode
            msg = "Child exitcode {} != {}"
            assert c_code == exitcode, msg.format(c_code, exitcode)


def try_lock(lock_file):
    try:
        my_lock = pl.InterProcessLock(lock_file)
        my_lock.lockfile = open(lock_file, 'w')
        my_lock.trylock()
        my_lock.unlock()
        sys.exit(1)
    except IOError:
        sys.exit(0)


def inter_processlock_helper(lockname, lock_filename, pipe):
    lock2 = pl.InterProcessLock(lockname)
    lock2.lockfile = open(lock_filename, 'w')
    have_lock = False
    while not have_lock:
        try:
            lock2.trylock()
            have_lock = True
        except IOError:
            pass
    # Hold the lock and wait for the parent
    pipe.send(None)
    pipe.recv()


@pytest.fixture()
def lock_dir():
    tmp_dir = tempfile.mkdtemp()
    yield tmp_dir
    shutil.rmtree(tmp_dir, ignore_errors=True)


@pytest.fixture()
def handles_dir():
    tmp_dir = tempfile.mkdtemp()
    yield tmp_dir
    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_lock_acquire_release_file_lock(lock_dir):
    lock_file = os.path.join(lock_dir, 'lock')
    lock = pl.InterProcessLock(lock_file)

    def attempt_acquire(count):
        children = [
            multiprocessing.Process(target=try_lock, args=(lock_file,))
            for i in range(count)]
        with scoped_child_processes(children, timeout=10, exitcode=None):
            pass
        return sum(c.exitcode for c in children)

    assert lock.acquire()
    try:
        acquired_children = attempt_acquire(10)
        assert acquired_children == 0
    finally:
        lock.release()

    acquired_children = attempt_acquire(5)
    assert acquired_children != 0


def test_nested_synchronized_external_works(lock_dir):
    sentinel = object()

    @pl.interprocess_locked(os.path.join(lock_dir, 'test-lock-1'))
    def outer_lock():
        @pl.interprocess_locked(os.path.join(lock_dir, 'test-lock-2'))
        def inner_lock():
            return sentinel

        return inner_lock()

    assert outer_lock() == sentinel


def _lock_files(lock_path, handles_dir, num_handles=50):
    with pl.InterProcessLock(lock_path):

        # Open some files we can use for locking
        handles = []
        for n in range(num_handles):
            path = os.path.join(handles_dir, ('file-%s' % n))
            handles.append(open(path, 'w'))

        # Loop over all the handles and try locking the file
        # without blocking, keep a count of how many files we
        # were able to lock and then unlock. If the lock fails
        # we get an IOError and bail out with bad exit code
        count = 0
        for handle in handles:
            try:
                _interprocess_mechanism.trylock(handle)
                count += 1
                _interprocess_mechanism.unlock(handle)
            except IOError:
                sys.exit(2)
            finally:
                handle.close()

        # Check if we were able to open all files
        if count != num_handles:
            raise AssertionError("Unable to open all handles")


def _do_test_lock_externally(lock_dir_, handles_dir_):
    lock_path = os.path.join(lock_dir_, "lock")

    num_handles = 50
    num_processes = 50
    args = (lock_path, handles_dir_, num_handles)
    children = [multiprocessing.Process(target=_lock_files, args=args)
                for _ in range(num_processes)]

    with scoped_child_processes(children, timeout=30, exitcode=0):
        pass


def test_lock_externally(lock_dir, handles_dir):
    _do_test_lock_externally(lock_dir, handles_dir)


def test_lock_externally_lock_dir_not_exist(lock_dir, handles_dir):
    os.rmdir(lock_dir)
    _do_test_lock_externally(lock_dir, handles_dir)


def test_lock_file_exists(lock_dir):
    lock_file = os.path.join(lock_dir, 'lock')

    @pl.interprocess_locked(lock_file)
    def foo():
        assert os.path.exists(lock_file)

    foo()


def test_bad_release(lock_dir):
    lock_file = os.path.join(lock_dir, 'lock')
    lock = pl.InterProcessLock(lock_file)
    with pytest.raises(threading.ThreadError):
        lock.release()


def test_interprocess_lock(lock_dir):
    lock_file = os.path.join(lock_dir, 'lock')
    lock_name = 'foo'

    child_pipe, them = multiprocessing.Pipe()
    child = multiprocessing.Process(
        target=inter_processlock_helper, args=(lock_name, lock_file, them))

    with scoped_child_processes((child,)):

        # Make sure the child grabs the lock first
        if not child_pipe.poll(5):
            pytest.fail('Timed out waiting for child to grab lock')

        start = time.time()
        lock1 = pl.InterProcessLock(lock_name)
        lock1.lockfile = open(lock_file, 'w')
        # NOTE(bnemec): There is a brief window between when the lock file
        # is created and when it actually becomes locked.  If we happen to
        # context switch in that window we may succeed in locking the
        # file. Keep retrying until we either get the expected exception
        # or timeout waiting.
        while time.time() - start < 5:
            try:
                lock1.trylock()
                lock1.unlock()
                time.sleep(0)
            except IOError:
                # This is what we expect to happen
                break
        else:
            pytest.fail('Never caught expected lock exception')

        child_pipe.send(None)


@pytest.mark.skipif(WIN32, reason='Windows cannot open file handles twice')
def test_non_destructive(lock_dir):
    lock_file = os.path.join(lock_dir, 'not-destroyed')
    with open(lock_file, 'w') as f:
        f.write('test')
    with pl.InterProcessLock(lock_file):
        with open(lock_file) as f:
            assert f.read() == 'test'


class BrokenLock(pl.InterProcessLock):
    def __init__(self, name, errno_code):
        super(BrokenLock, self).__init__(name)
        self.errno_code = errno_code

    def unlock(self):
        pass

    def trylock(self):
        err = IOError()
        err.errno = self.errno_code
        raise err


def test_bad_acquire(lock_dir):
    lock_file = os.path.join(lock_dir, 'lock')
    lock = BrokenLock(lock_file, errno.EBUSY)
    with pytest.raises(threading.ThreadError):
        lock.acquire()


def test_lock_twice(lock_dir):
    lock_file = os.path.join(lock_dir, 'lock')
    lock = pl.InterProcessLock(lock_file)

    ok = lock.acquire(blocking=False)
    assert ok

    # ok on Unix, not ok on Windows
    ok = lock.acquire(blocking=False)
    assert ok or not ok

    # should release without crashing
    lock.release()


def test_reentrant_same_object(lock_dir, mechanism_calls):
    lock_file = os.path.join(lock_dir, 'lock')
    lock = pl.InterProcessLock(lock_file, reentrant=True)

    with lock:
        with lock:
            assert lock.acquired
        assert lock.acquired

    assert not lock.acquired
    assert mechanism_calls == {'trylock': 1, 'unlock': 1}


def test_reentrant_nested_objects_and_inner_exception(lock_dir,
                                                      mechanism_calls):
    lock_file = os.path.join(lock_dir, 'lock')
    relative_file = os.path.relpath(lock_file)
    outer = pl.InterProcessLock(lock_file, reentrant=True)
    inner = pl.InterProcessLock(relative_file, reentrant=True)

    with outer:
        with pytest.raises(RuntimeError):
            with inner:
                raise RuntimeError('inner failure')

        assert outer.acquired
        assert not inner.acquired
        assert not _child_can_acquire_reentrant(lock_file)
        assert not _thread_can_acquire(
            pl.InterProcessLock(relative_file, reentrant=True))

    assert mechanism_calls == {'trylock': 1, 'unlock': 1}
    assert _child_can_acquire_reentrant(lock_file)

    waiter = pl.InterProcessLock(lock_file, reentrant=True)
    assert _thread_can_acquire(waiter)
    assert mechanism_calls == {'trylock': 2, 'unlock': 2}


def test_reentrant_release_is_object_and_thread_local(lock_dir,
                                                     mechanism_calls):
    lock_file = os.path.join(lock_dir, 'lock')
    owner = pl.InterProcessLock(lock_file, reentrant=True)
    other = pl.InterProcessLock(os.path.relpath(lock_file), reentrant=True)
    errors = []

    owner.acquire()

    def release_from_other_thread():
        try:
            owner.release()
        except threading.ThreadError as exc:
            errors.append(exc)

    thread = threading.Thread(target=release_from_other_thread)
    thread.start()
    thread.join(10)
    assert not thread.is_alive()
    assert len(errors) == 1
    assert not _child_can_acquire_reentrant(lock_file)

    owner.release()
    with pytest.raises(threading.ThreadError):
        owner.release()

    other.acquire()
    with pytest.raises(threading.ThreadError):
        owner.release()

    def release_other_from_other_thread():
        try:
            other.release()
        except threading.ThreadError as exc:
            errors.append(exc)

    thread = threading.Thread(target=release_other_from_other_thread)
    thread.start()
    thread.join(10)
    assert not thread.is_alive()
    assert len(errors) == 2
    assert not _child_can_acquire_reentrant(lock_file)

    other.release()
    assert _child_can_acquire_reentrant(lock_file)
    assert mechanism_calls == {'trylock': 2, 'unlock': 2}


def test_reentrant_in_process_wait_uses_timeout(lock_dir):
    lock_file = os.path.join(lock_dir, 'lock')
    owner = pl.InterProcessLock(lock_file, reentrant=True)
    contender = pl.InterProcessLock(lock_file, reentrant=True)
    result = []

    owner.acquire()

    def attempt():
        start = time.monotonic()
        result.append(contender.acquire(timeout=0.2))
        result.append(time.monotonic() - start)

    thread = threading.Thread(target=attempt)
    thread.start()
    thread.join(10)
    assert not thread.is_alive()
    assert result[0] is False
    assert 0.15 <= result[1] < 1.5
    owner.release()


def test_reentrant_paths_are_independent(lock_dir, mechanism_calls):
    first_file = os.path.join(lock_dir, 'first-lock')
    second_file = os.path.join(lock_dir, 'second-lock')
    first = pl.InterProcessLock(first_file, reentrant=True)
    second = pl.InterProcessLock(second_file, reentrant=True)

    with first:
        assert _thread_can_acquire(second)
        assert not _thread_can_acquire(
            pl.InterProcessLock(first_file, reentrant=True))

    assert mechanism_calls == {'trylock': 2, 'unlock': 2}

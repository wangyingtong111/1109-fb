# Inter thread locks

Fasteners inter-thread locks were build specifically for the needs of
`oslo.concurrency` project and thus have a rather peculiar API. We do not
recommend using it fully, and it is hence not documented (but maintained until
the end of time).

Instead, we recommend limiting the use of fasteners inter-thread readers writer
lock to the basic API:

```python
import fasteners

# for threads
rw_lock = fasteners.ReaderWriterLock()

with rw_lock.write_lock():
    ...  # write access

with rw_lock.read_lock():
    ...  # read access
```

## (Lack of) Features

Fasteners inter-thread readers writer lock is

* not [upgradeable]. An attempt to get a reader's lock while holding a writer's
  lock (or vice versa) will raise an exception.

* [reentrant] (!). You can acquire (and correspondingly release) the lock
  multiple times.

* has writer preference. Readers will queue after writers and pending writers.

[upgradeable]: https://en.wikipedia.org/wiki/Readers%E2%80%93writer_lock#Upgradable_RW_lock>

[reentrant]: https://en.wikipedia.org/wiki/Reentrant_mutex

### Explicit read-to-write upgrade

Automatic escalation is still rejected (calling `acquire_write_lock` while
holding a read lock raises `RuntimeError`). An explicit, non-atomic upgrade is
available through `ReaderWriterLock.upgrade_read_lock` for code that follows an
optimistic "read, then write" pattern:

```python
lock = fasteners.ReaderWriterLock()

lock.acquire_read_lock()
observed_version = current_version()       # value captured while reading
handoff = lock.upgrade_read_lock(observation=observed_version)
if handoff.acquired:
    try:
        if current_version() == observed_version:
            ...                             # safe to commit the write
    finally:
        lock.release_write_lock()
```

`upgrade_read_lock` first releases the read lock and then joins the back of the
pending-writer queue, so already queued writers keep their FIFO order. Because
the read lock is dropped before the write lock is granted, the earlier
observation can become stale: re-check its version after the upgrade instead of
assuming the read value is still current. Pass `timeout` to give up waiting; the
returned `UpgradeResult` reports whether the write lock was acquired and echoes
the `observation` token (also on timeout) so a cancelled caller knows which
observation was abandoned and can re-read. Completed upgrade outcomes are also
retained in order and can be drained with `pop_handoff_result` /
`handoff_result_count`.

## Different thread creation mechanisms

If your threads are created by some other means than the standard library `threading`
module, you may need to provide corresponding thread identification and synchronisation
functions to the `ReaderWriterLock`.

### Eventlet

In particular, in case of `eventlet` threads, you should monkey_patch the stdlib threads with `eventlet.monkey_patch(tread=True)`
and initialise the `ReaderWriterLock` as `ReaderWriterLock(current_thread_functor=eventlet.getcurrent)`.


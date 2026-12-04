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

## Cancellable write waits

A write wait can be abandoned from another thread by passing a
`fasteners.CancellationToken`. On cancellation the request leaves the FIFO
queue, so the remaining readers and writers no longer wait on it, and
`acquire_write_lock` raises `fasteners.LockWaitCancelled` carrying the exact
reason recorded by `cancel`. If the write lock had already been granted when
the cancellation arrived, the call returns normally and the caller still owns
(and must release) the lock. Omitting the token keeps the original,
non-cancellable behaviour.

```python
import fasteners

rw_lock = fasteners.ReaderWriterLock()
token = fasteners.CancellationToken()

# from another thread, e.g. when shutting down:
# token.cancel("shutdown")

try:
    rw_lock.acquire_write_lock(token=token)
except fasteners.LockWaitCancelled as exc:
    print("gave up waiting:", exc.reason)
else:
    try:
        ...  # write access
    finally:
        rw_lock.release_write_lock()

# the same token works with the context manager
with rw_lock.write_lock(token=token):
    ...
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

## Different thread creation mechanisms

If your threads are created by some other means than the standard library `threading`
module, you may need to provide corresponding thread identification and synchronisation
functions to the `ReaderWriterLock`.

### Eventlet

In particular, in case of `eventlet` threads, you should monkey_patch the stdlib threads with `eventlet.monkey_patch(tread=True)`
and initialise the `ReaderWriterLock` as `ReaderWriterLock(current_thread_functor=eventlet.getcurrent)`.


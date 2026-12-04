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

## Write-to-read handoff

Releasing a write lock and then calling `read_lock()` are two separate steps.
If another writer is already waiting in the FIFO queue, that writer can acquire
the lock between those steps and change the value the exporting thread wants to
observe.

For the delivery boundary where a writer has just published the value that the
next local step must read, use `transition_write_to_read()` or the
`write_to_read_lock()` context manager. The conversion from the current write
lease to the retained read window happens inside the lock's condition critical
section, so the queued writer cannot win the gap:

```python
import fasteners

rw_lock = fasteners.ReaderWriterLock()
marker = [1]

with rw_lock.write_lock():
    marker[0] = 1  # publish the delivered observation

    # Another thread may already be queued in rw_lock's writer FIFO.
    with rw_lock.write_to_read_lock(reason="deliver-marker-1") as report:
        assert report.transferred
        assert report.kind == fasteners.WriteToReadReport.HANDOFF
        assert marker[0] == 1  # the retained window still sees the published value

# The read occurrence is released when the context exits; the queued writer can
# then acquire the write lock and publish marker == 2.
```

`transition_write_to_read()` returns a `WriteToReadReport` and grants one normal
read occurrence. When using the plain method, release that occurrence with
`release_read_lock()`. Ordinary `acquire_read_lock()` calls also return a
report with `transferred=False` and `kind=WriteToReadReport.REACQUIRED`; the
latest report is available as `rw_lock.last_read_report`. A successful handoff
uses `kind=WriteToReadReport.HANDOFF`.

Only the active writer can perform a handoff. A call from another thread raises
`RuntimeError` without changing ownership. Pending writers remain in their
original FIFO order and wait for the retained read; readers that do not own the
converted write lease cannot use the handoff to move ahead of a queued writer.

With reentrant write layers, the transition consumes the most recent write
occurrence - the layer making the delivery decision. If outer write occurrences
remain, the caller still owns the active writer and `report.write_entries` is
nonzero; enclosing `write_lock()` scopes release their own leases and are not
ended early. The handed-off read is still released through the ordinary read
path, including when the guarded block raises.

## (Lack of) Features

Fasteners inter-thread readers writer lock is

* not generally [upgradeable] from reader to writer. An active reader that
  attempts `write_lock()` still gets `RuntimeError`. An explicit atomic
  writer-to-reader handoff is available through
  `transition_write_to_read()` / `write_to_read_lock()`.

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


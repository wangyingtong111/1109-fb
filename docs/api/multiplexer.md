# MI request routing and global events

The multiplexer adds a thread-safe, token-aware layer above the ordinary
batch-reading `GdbController` API. Each request is written with a unique MI
token. Its terminal result is delivered only to the matching request handle.
Asynchronous records (`*running`, `*stopped`, `=thread-exited`, console and
target output, and similar records) are kept in one FIFO event stream in the
exact order in which they were observed.

```python
from pygdbmi.gdbcontroller import GdbController

gdb = GdbController()
mi = gdb.create_mi_dispatcher(
    max_pending_requests=64,
    max_pending_events=1024,
)

# A single-request call style is still available.
mi.execute("-file-exec-and-symbols /path/to/target.elf", timeout=5)
mi.execute("-break-insert main", timeout=5)

continue_request = mi.submit("-exec-continue")
continue_result = continue_request.wait(timeout=5)

stopped = mi.get_event(timeout=5)
if stopped is not None and stopped.message == "stopped":
    registers = mi.read_register_values(
        thread_id=stopped.payload["thread-id"],
        registers=["rax", "rbx", "rsp", "rip"],
    )

# A timed-out request keeps its token. Its later terminal record is marked
# `late` and is delivered to that same request, never to a newer command.
late = continue_request.wait(timeout=10)
if late is not None and late.late:
    print("late terminal record", late.token, late.sequence)

gdb.exit()
```

`MIEvent` is a `dict` subclass containing the original parsed record. It adds
`sequence`, `round_id`, `late`, `kind`, `token`, and `request_id` attributes.
`MIRouter` is the transport-independent routing core; `MIDispatcher` adds a
background reader for a `GdbController` or `IoManager`.

## Ordering and rounds

The `journal` property exposes every record in actual ingestion order. The
global event queue preserves that order for asynchronous records. A
`round_id` is attached when a record is routed, so an event read by the
application after a rapid stop/resume still identifies the run cycle in which
it was observed. `get_round(round_id)` returns the `RunRound` grouping the
`running` records, the continue/run command tokens, and the closing `*stopped`
record.

## Register reads

`read_register_values(thread_id=...)` writes `-thread-select` and the register
query as one contiguous command group. This makes the answer independent of
GDB's current-thread selection when several consumers share the session. If
`thread_id` is omitted, the thread from the most recently observed `*stopped`
record is used when one is available.

## Capacity

Unfinished requests and pending events are both bounded. `MIRequestCapacityError`
is raised when the unfinished-request limit is reached, and
`MIEventCapacityError` (also a `queue.Full`) is raised by non-blocking event
publication when the event queue is full. Completed answers remain attached to
their `MIRequest` handles and can still be retrieved.

::: pygdbmi.multiplexer

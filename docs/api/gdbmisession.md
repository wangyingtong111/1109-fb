# GdbMiSession

Dictionary-oriented facade around the token-routed MI router. It starts one
background reader for an `IoManager`-compatible object and exposes request
handles, FIFO global events, timeout-aware response polling, and explicit
capacity errors.

::: pygdbmi.gdbmisession

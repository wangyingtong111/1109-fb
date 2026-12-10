#
# This file is part of LiteI2C
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

"""Pytest compatibility for the pinned simulation Migen snapshot.

Its ``MemoryToArray`` transformer assumes every memory port has read data, while
``Memory.get_port(write_capable=True, read_capable=False)`` creates a write-only port with
``dat_r=None``. Depth > 1 stream FIFOs use such a port. The simulation-only shim gives those
ports an unused read-data signal so the existing FIFO and clock-domain tests elaborate.
"""

import migen.fhdl.specials as _migen_specials


_original_memory_get_port = _migen_specials.Memory.get_port


def _memory_get_port_with_read(self, *args, **kwargs):
    kwargs["read_capable"] = True
    return _original_memory_get_port(self, *args, **kwargs)


_migen_specials.Memory.get_port = _memory_get_port_with_read

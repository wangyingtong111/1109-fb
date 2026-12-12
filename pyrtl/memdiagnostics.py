"""
Memory access provenance diagnostics for multi-port :class:`~pyrtl.MemBlock` memories.

The regular PyRTL traces record the values that were driven onto the write enable,
address and data wires cycle by cycle, but they deliberately do not explain *which
accesses were actually accepted* when several write ports are active in the same
cycle.  When two ports target the same row and happen to drive the same final word
value (for example ``52``), a waveform-only replay cannot distinguish:

* a single accepted write with the other port masked,
* two writes to different addresses (independent activity / different rows),
* two writes to the same address with identical data, or
* a real same-address conflict whose winning value is chosen by the simulator's
  existing write-application order.

This module provides the shared, backend-independent recording engine used by
:class:`pyrtl.Simulation`, :class:`pyrtl.FastSimulation` and
:class:`pyrtl.CompiledSimulation`.  Every recorded record uses the *real* runtime
addresses, data values and cycle/clock indices observed by the running backend --
occurrence counts are never inferred backwards from a final memory value.

The recorder keeps an append-only, bounded event window.  Events are immutable
records with globally increasing sequence numbers, so a later write to the same
address never overwrites an older event; pausing the recorder only stops new records
from being appended.  When the window is full the oldest complete events are
evicted and :meth:`MemoryDiagnostics.window_status` reports exactly which sequence
range remains fully readable.

The module is intentionally dependency free (standard library only) so that every
simulation backend can import it without creating an import cycle.
"""

from __future__ import annotations

import json
from collections import OrderedDict, deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from pyrtl.pyrtlexceptions import PyrtlError

__all__ = [
    "FORMAT_NAME",
    "FORMAT_VERSION",
    "PORT_MASKED",
    "WRITE",
    "READ",
    "SINGLE",
    "DISTINCT_ADDRESSES",
    "SAME_VALUE",
    "CONFLICT",
    "ARBITRATION_LAST_APPLIED",
    "MemAccessEvent",
    "MemoryDiagnostics",
    "coerce_memory_diagnostics",
    "export_memory_diagnostics",
]

# ---------------------------------------------------------------------------
# Event / classification vocabulary
# ---------------------------------------------------------------------------

FORMAT_NAME = "pyrtl.memory-diagnostics"
FORMAT_VERSION = 1

#: Event kinds stored in the diagnostic window.
PORT_MASKED = "port_masked"
"""A write port was sampled with ``enable == 0`` and therefore not accepted."""

WRITE = "write"
"""A resolved write situation for one (memory, address) in one cycle."""

READ = "read"
"""A memory read port observed the value present at its read time point."""

#: How the active write ports of one (memory, address) in a cycle relate.
SINGLE = "single"
"""Exactly one enabled write port targeted the address (other ports masked or
targeting other addresses)."""

DISTINCT_ADDRESSES = "distinct_addresses"
"""Two or more enabled ports were active in the cycle but targeted different
addresses (independent parallel activity, e.g. different rows/banks)."""

SAME_VALUE = "same_address_same_value"
"""Two or more enabled ports targeted the same address and drove identical data."""

CONFLICT = "same_address_conflict"
"""Two or more enabled ports targeted the same address with different data."""

#: PyRTL applies the ``@`` memory write nets in the backend's net-application
#: order, each enabled write overwriting the cell; the last applied write wins.
ARBITRATION_LAST_APPLIED = "last_enabled_write_in_application_order"

#: Read events in a cycle observe the memory *before* that cycle's writes are
#: applied (PyRTL's documented read-before-write synchronous-memory semantics).
READ_TIME_POINT = "combinational_read_before_cycle_writes"
WRITE_TIME_POINT = "rising_edge_accept"


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


@dataclass
class _WriteObs:
    """Raw per-write-port observation for one cycle (before classification)."""

    cycle: int
    memory_id: int
    memory_name: str
    port: int
    address: int
    value: int
    enable: int
    address_wire: str = ""
    data_wire: str = ""
    enable_wire: str = ""
    backend: str = ""
    order: int = 0


@dataclass
class _ReadObs:
    """Raw per-read-port observation for one cycle."""

    cycle: int
    memory_id: int
    memory_name: str
    port: int
    address: int
    value: int
    read_wire: str = ""
    backend: str = ""


@dataclass
class MemAccessEvent:
    """One fully described memory access event.

    Instances support both attribute access (``event.kind``) and mapping access
    (``event["kind"]``); :meth:`to_dict` returns a JSON-safe plain dictionary.
    """

    kind: str
    cycle: int
    clock: int
    memory_id: int
    memory_name: str
    seq: int = -1
    transaction_id: str = ""
    port: int | None = None
    port_name: str | None = None
    address: int | None = None
    value: int | None = None
    enable: int | None = None
    time_point: str = ""
    mode: str | None = None
    conflict: bool = False
    writers: list[dict[str, Any]] = field(default_factory=list)
    effective_value: int | None = None
    effective_port: int | None = None
    arbitration: str | None = None
    actual_memory_value: int | None = None
    semantics_consistent: bool | None = None
    attribution: dict[str, Any] | None = None
    same_cycle_writes: list[dict[str, Any]] = field(default_factory=list)
    backend: str = ""
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def __repr__(self) -> str:
        return (
            f"MemAccessEvent(seq={self.seq}, {self.kind}, cycle={self.cycle}, "
            f"mem={self.memory_name!r}, addr={self.address}, value={self.value}, "
            f"mode={self.mode!r})"
        )


def _clock_for_cycle(cycle: int) -> int:
    # Cycles are zero-based (they index SimulationTrace arrays); clocks are the
    # one-based rising-edge ordinal a hardware engineer would read on a scope.
    return int(cycle) + 1


def _port_label(memory_name: str, port: int) -> str:
    return f"{memory_name}.write_port[{port}]"


# ---------------------------------------------------------------------------
# Recorder
# ---------------------------------------------------------------------------


class MemoryDiagnostics:
    """Bounded, append-only recorder that classifies multi-port memory accesses.

    A single recorder can be shared with one simulation backend (or driven
    manually).  It is safe to keep using the ordinary simulation API with
    diagnostics attached: the simulator's memory semantics are never modified.

    :param event_capacity: Maximum number of complete :class:`MemAccessEvent`
        records retained in the sliding window.  The oldest events are evicted
        first; :meth:`window_status` reports the readable sequence range.
    :param enabled: When ``False`` the recorder starts paused (no records are
        appended); use :meth:`resume`/:meth:`pause` to toggle.
    :param name: Human readable name embedded in exported reports.
    """

    def __init__(
        self,
        event_capacity: int = 10_000,
        *,
        enabled: bool = True,
        name: str = "memory-diagnostics",
    ):
        if not isinstance(event_capacity, int) or event_capacity < 1:
            msg = "event_capacity must be a positive integer"
            raise PyrtlError(msg)
        self.capacity = event_capacity
        self.name = name
        self.recording = bool(enabled)
        self.backend = "manual"

        self._ring: deque[MemAccessEvent] = deque()
        self._cycle_reports: deque[dict[str, Any]] = deque(maxlen=event_capacity)
        # Latest retained write-resolution event per (memory id, address).
        self._latest_write: dict[tuple[int, int], MemAccessEvent] = {}
        self.port_catalog: dict[int, dict[str, Any]] = {}
        self._write_port_index: dict[int, tuple[int, int]] = {}
        self._read_port_index: dict[int, tuple[int, int]] = {}
        self._bound_block_id: int | None = None

        self._seq = 0
        self._emitted = 0
        self._cycle = -1
        self._writes: list[_WriteObs] = []
        self._reads: list[_ReadObs] = []

    # -- lifecycle / pause --------------------------------------------------

    def pause(self) -> None:
        """Stop recording new events; existing window contents are preserved."""
        self.recording = False

    def resume(self) -> None:
        """Resume recording after a :meth:`pause`."""
        self.recording = True

    @property
    def paused(self) -> bool:
        return not self.recording

    # -- block / port catalog ----------------------------------------------

    def bind_block(self, block: Any) -> None:
        """Discover the observable read/write ports of ``block``'s memories.

        The catalog bounds the port identity information the diagnostics may
        report: only ports that actually exist as memory ``m``/``@`` nets are
        named.  Calling this repeatedly with the same block is a no-op.
        """
        if block is None or id(block) == self._bound_block_id:
            return
        catalog: dict[int, dict[str, Any]] = {}
        write_index: dict[int, tuple[int, int]] = {}
        read_index: dict[int, tuple[int, int]] = {}
        memories = {net.op_param[1] for net in block.logic_subset("m@")}
        for mem in memories:
            mid = mem.id
            entry = catalog.setdefault(
                mid,
                {
                    "memory_id": mid,
                    "memory_name": mem.name,
                    "bitwidth": mem.bitwidth,
                    "addrwidth": mem.addrwidth,
                    "write_ports": [],
                    "read_ports": [],
                },
            )
            for port_index, net in enumerate(getattr(mem, "writeport_nets", [])):
                entry["write_ports"].append(
                    {
                        "port_index": port_index,
                        "port_name": _port_label(mem.name, port_index),
                        "address_wire": net.args[0].name,
                        "data_wire": net.args[1].name,
                        "enable_wire": net.args[2].name,
                    }
                )
                write_index[id(net)] = (mid, port_index)
            for port_index, net in enumerate(getattr(mem, "readport_nets", [])):
                entry["read_ports"].append(
                    {
                        "port_index": port_index,
                        "port_name": f"{mem.name}.read_port[{port_index}]",
                        "address_wire": net.args[0].name,
                        "data_wire": net.dests[0].name if net.dests else None,
                    }
                )
                read_index[id(net)] = (mid, port_index)
        self.port_catalog = catalog
        self._write_port_index = write_index
        self._read_port_index = read_index
        self._bound_block_id = id(block)

    # -- cycle ingestion -----------------------------------------------------

    def begin_cycle(self, cycle: int) -> None:
        """Start collecting observations for ``cycle`` (zero-based step)."""
        self._cycle = int(cycle)
        self._writes = []
        self._reads = []

    def record_write_net(
        self,
        net: Any,
        address: int,
        value: int,
        enable: int,
        cycle: int | None = None,
    ) -> None:
        """Record a ``@`` memory write net exactly where the simulator applies it."""
        if not self.recording:
            return
        mem = net.op_param[1]
        located = self._write_port_index.get(id(net))
        port = located[1] if located is not None else len(mem.writeport_nets)
        self._writes.append(
            _WriteObs(
                cycle=self._cycle if cycle is None else int(cycle),
                memory_id=mem.id,
                memory_name=mem.name,
                port=port,
                address=int(address),
                value=int(value),
                enable=int(bool(enable)),
                address_wire=net.args[0].name,
                data_wire=net.args[1].name,
                enable_wire=net.args[2].name,
                backend=self.backend,
            )
        )

    def record_read_net(
        self,
        net: Any,
        address: int,
        value: int,
        cycle: int | None = None,
    ) -> None:
        """Record an ``m`` memory read net with the value actually delivered."""
        if not self.recording:
            return
        mem = net.op_param[1]
        located = self._read_port_index.get(id(net))
        port = located[1] if located is not None else len(mem.readport_nets)
        self._reads.append(
            _ReadObs(
                cycle=self._cycle if cycle is None else int(cycle),
                memory_id=mem.id,
                memory_name=mem.name,
                port=port,
                address=int(address),
                value=int(value),
                read_wire=net.dests[0].name if net.dests else None,
                backend=self.backend,
            )
        )

    def record_write(
        self,
        *,
        cycle: int,
        memory_id: int,
        memory_name: str,
        port: int,
        address: int,
        value: int,
        enable: int,
        address_wire: str = "",
        data_wire: str = "",
        enable_wire: str = "",
        backend: str | None = None,
        order: int = 0,
    ) -> None:
        """Backend-agnostic raw write-port observation (used by generated backends)."""
        if not self.recording:
            return
        self._writes.append(
            _WriteObs(
                cycle=int(cycle),
                memory_id=int(memory_id),
                memory_name=str(memory_name),
                port=int(port),
                address=int(address),
                value=int(value),
                enable=int(bool(enable)),
                address_wire=address_wire,
                data_wire=data_wire,
                enable_wire=enable_wire,
                backend=self.backend if backend is None else backend,
                order=int(order),
            )
        )

    def record_read(
        self,
        *,
        cycle: int,
        memory_id: int,
        memory_name: str,
        port: int,
        address: int,
        value: int,
        read_wire: str = "",
        backend: str | None = None,
    ) -> None:
        """Backend-agnostic raw read-port observation (used by generated backends)."""
        if not self.recording:
            return
        self._reads.append(
            _ReadObs(
                cycle=int(cycle),
                memory_id=int(memory_id),
                memory_name=str(memory_name),
                port=int(port),
                address=int(address),
                value=int(value),
                read_wire=read_wire,
                backend=self.backend if backend is None else backend,
            )
        )

    # -- classification ------------------------------------------------------

    def end_cycle(
        self,
        cycle: int | None = None,
        store: dict[int, dict[int, int]] | None = None,
    ) -> list[MemAccessEvent]:
        """Classify the collected cycle and append the resulting events.

        :param cycle: Cycle index; defaults to the value passed to
            :meth:`begin_cycle`.
        :param store: Optional mapping ``{memory_id: {address: current_value}}``
            of the real memory store *after* the cycle's writes were applied.
            When provided, the reported effective value is cross-checked
            against the actual cell (``semantics_consistent``).
        :return: The events emitted for this cycle, in stream order.
        """
        if not self.recording:
            self._writes = []
            self._reads = []
            return []
        cycle = self._cycle if cycle is None else int(cycle)
        emitted_before = self._emitted

        # Assign application order from ingestion order (backends feed records in
        # exactly the order their write nets are applied).
        for order, obs in enumerate(self._writes):
            obs.order = order

        # Classify write situations per memory, but build read events first so
        # that stream sequence order follows hardware time (reads before edge
        # writes).  Current-cycle writes are not yet in the attribution index,
        # which correctly models read-before-write visibility.
        write_specs: list[tuple[_WriteObs | None, dict[str, Any]]] = []
        cycle_mem_reports: list[dict[str, Any]] = []
        current_write_events: list[MemAccessEvent] = []

        by_memory: OrderedDict[int, list[_WriteObs]] = OrderedDict()
        for obs in self._writes:
            by_memory.setdefault(obs.memory_id, []).append(obs)

        for mem_id, wobs in by_memory.items():
            mem_name = wobs[0].memory_name
            transaction_id = f"memory-{mem_id}-cycle-{cycle}"
            active = [w for w in wobs if w.enable]
            masked = [w for w in wobs if not w.enable]

            for obs in masked:
                write_specs.append(
                    (
                        obs,
                        {
                            "memory_id": mem_id,
                            "memory_name": mem_name,
                            "kind": PORT_MASKED,
                            "time_point": WRITE_TIME_POINT,
                            "port": obs.port,
                            "port_name": _port_label(mem_name, obs.port),
                            "address": obs.address,
                            "value": obs.value,
                            "enable": 0,
                            "transaction_id": transaction_id,
                            "writers": [self._source_dict(obs, accepted=False)],
                            "detail": {
                                "address_wire": obs.address_wire,
                                "data_wire": obs.data_wire,
                                "enable_wire": obs.enable_wire,
                                "accepted": False,
                            },
                        },
                    )
                )

            addr_groups: OrderedDict[int, list[_WriteObs]] = OrderedDict()
            for obs in active:
                addr_groups.setdefault(obs.address, []).append(obs)
            distinct_address_count = len(addr_groups)

            memory_report = {
                "memory_id": mem_id,
                "memory_name": mem_name,
                "transaction_id": transaction_id,
                "active_ports": [
                    {
                        "port": w.port,
                        "port_name": _port_label(mem_name, w.port),
                        "address": w.address,
                        "data": w.value,
                        "data_wire": w.data_wire,
                        "enable_wire": w.enable_wire,
                    }
                    for w in wobs
                    if w.enable
                ],
                "masked_ports": [
                    {
                        "port": w.port,
                        "port_name": _port_label(mem_name, w.port),
                        "address": w.address,
                        "data": w.value,
                        "enable_wire": w.enable_wire,
                    }
                    for w in masked
                ],
                "addresses": list(addr_groups.keys()),
                "situations": [],
            }

            for address, group in addr_groups.items():
                data_values = [w.value for w in group]
                if len(group) == 1:
                    mode = SINGLE if distinct_address_count == 1 else DISTINCT_ADDRESSES
                elif all(value == data_values[0] for value in data_values):
                    mode = SAME_VALUE
                else:
                    mode = CONFLICT

                winner = group[-1]  # last applied enabled write wins
                actual_value = None
                consistent = None
                if store is not None:
                    mem_store = store.get(mem_id)
                    if mem_store is not None and address in mem_store:
                        actual_value = int(mem_store[address])
                        consistent = actual_value == winner.value

                source_dicts = [self._source_dict(w, accepted=True) for w in group]
                spec = {
                    "memory_id": mem_id,
                    "memory_name": mem_name,
                    "kind": WRITE,
                    "time_point": WRITE_TIME_POINT,
                    "port": winner.port,
                    "port_name": _port_label(mem_name, winner.port),
                    "address": address,
                    "value": winner.value,
                    "enable": 1,
                    "transaction_id": transaction_id,
                    "mode": mode,
                    "conflict": mode == CONFLICT,
                    "writers": source_dicts,
                    "effective_value": winner.value,
                    "effective_port": winner.port,
                    "arbitration": ARBITRATION_LAST_APPLIED,
                    "actual_memory_value": actual_value,
                    "semantics_consistent": consistent,
                    "detail": {
                        "application_order": [w.port for w in group],
                        "distinct_addresses_in_cycle": distinct_address_count,
                        "accepted_write_count": len(group),
                    },
                }
                write_specs.append((None, spec))
                memory_report["situations"].append(
                    {
                        "address": address,
                        "mode": mode,
                        "conflict": mode == CONFLICT,
                        "effective_value": winner.value,
                        "effective_port": winner.port,
                        "source_ports": [w.port for w in group],
                        "source_values": data_values,
                        "actual_memory_value": actual_value,
                        "semantics_consistent": consistent,
                    }
                )

            cycle_mem_reports.append(memory_report)

        # Build and emit read events first (their attribution only sees prior
        # cycles because current-cycle write events have not been emitted yet).
        read_events: list[MemAccessEvent] = []
        for obs in self._reads:
            attribution = self._attribute_read(obs, cycle)
            ev = MemAccessEvent(
                kind=READ,
                cycle=cycle,
                clock=_clock_for_cycle(cycle),
                memory_id=obs.memory_id,
                memory_name=obs.memory_name,
                transaction_id=f"memory-{obs.memory_id}-cycle-{cycle}",
                port=obs.port,
                port_name=f"{obs.memory_name}.read_port[{obs.port}]",
                address=obs.address,
                value=obs.value,
                time_point=READ_TIME_POINT,
                attribution=attribution,
                backend=obs.backend or self.backend,
                detail={"read_wire": obs.read_wire},
            )
            read_events.append(self._emit(ev))

        # Emit masked events and resolved write events in classification order.
        for obs, spec in write_specs:
            spec = dict(spec)
            memory_id = spec.pop("memory_id")
            memory_name = spec.pop("memory_name")
            backend = self.backend
            if obs is not None and obs.backend:
                backend = obs.backend
            ev = MemAccessEvent(
                cycle=cycle,
                clock=_clock_for_cycle(cycle),
                memory_id=memory_id,
                memory_name=memory_name,
                backend=backend,
                **spec,
            )
            ev = self._emit(ev)
            if ev.kind == WRITE:
                self._latest_write[(ev.memory_id, ev.address)] = ev
                current_write_events.append(ev)

        # Link reads to the same-cycle writes they cannot see (read-before-write).
        for read_ev in read_events:
            linked = []
            for write_ev in current_write_events:
                if (
                    write_ev.memory_id == read_ev.memory_id
                    and write_ev.address == read_ev.address
                ):
                    linked.append(
                        {
                            "write_seq": write_ev.seq,
                            "cycle": write_ev.cycle,
                            "mode": write_ev.mode,
                            "effective_value": write_ev.effective_value,
                            "effective_port": write_ev.effective_port,
                            "visible_to_this_read": False,
                            "reason": "PyRTL reads use the pre-write memory state",
                        }
                    )
            read_ev.same_cycle_writes = linked

        report = {
            "cycle": cycle,
            "clock": _clock_for_cycle(cycle),
            "events_emitted": self._emitted - emitted_before,
            "memories": cycle_mem_reports,
        }
        self._cycle_reports.append(report)

        emitted = list(self._ring)
        # Return only this cycle's events in emission order.
        this_cycle = [ev for ev in emitted if ev.cycle == cycle]
        self._writes = []
        self._reads = []
        return this_cycle

    @staticmethod
    def _source_dict(obs: _WriteObs, *, accepted: bool) -> dict[str, Any]:
        return {
            "port": obs.port,
            "port_name": _port_label(obs.memory_name, obs.port),
            "address_wire": obs.address_wire,
            "data_wire": obs.data_wire,
            "enable_wire": obs.enable_wire,
            "address": obs.address,
            "data": obs.value,
            "enable": obs.enable,
            "accepted": accepted,
            "application_order": obs.order,
            "backend": obs.backend,
        }

    def _attribute_read(self, obs: _ReadObs, cycle: int) -> dict[str, Any]:
        idx = self._latest_write.get((obs.memory_id, obs.address))
        if idx is not None and idx.cycle < cycle:
            matches = idx.effective_value == obs.value
            return {
                "status": "attributed",
                "write_seq": idx.seq,
                "write_cycle": idx.cycle,
                "write_clock": idx.clock,
                "source_port": idx.effective_port,
                "effective_value": idx.effective_value,
                "mode": idx.mode,
                "value_matches_readback": matches,
            }
        if idx is not None and idx.cycle == cycle:
            return {
                "status": "same_cycle_not_visible",
                "write_seq": idx.seq,
                "write_cycle": idx.cycle,
                "effective_value": idx.effective_value,
                "value_matches_readback": idx.effective_value == obs.value,
            }
        return {
            "status": "no_retained_prior_write",
            "write_seq": None,
            "write_cycle": None,
            "source_port": None,
            "effective_value": None,
            "value_matches_readback": None,
            "note": (
                "No accepted write to this (memory, address) is present in the "
                "retained window before this read; the observed value is the "
                "initial/default contents or an event aged out of the window."
            ),
        }

    # -- window management ---------------------------------------------------

    def _emit(self, event: MemAccessEvent) -> MemAccessEvent:
        event.seq = self._seq
        self._seq += 1
        self._emitted += 1
        self._ring.append(event)
        if len(self._ring) > self.capacity:
            old = self._ring.popleft()
            if old.kind == WRITE:
                key = (old.memory_id, old.address)
                if self._latest_write.get(key) is old:
                    del self._latest_write[key]
        return event

    def window_status(self) -> dict[str, Any]:
        """Describe the bounded event window and which sequences remain readable."""
        first_seq = self._ring[0].seq if self._ring else None
        last_seq = self._ring[-1].seq if self._ring else None
        dropped = self._emitted - len(self._ring)
        kinds: dict[str, int] = {}
        for ev in self._ring:
            kinds[ev.kind] = kinds.get(ev.kind, 0) + 1
        return {
            "capacity": self.capacity,
            "retained_events": len(self._ring),
            "emitted_events": self._emitted,
            "dropped_events": dropped,
            "first_seq": first_seq,
            "last_seq": last_seq,
            "complete_seq_range": (
                [first_seq, last_seq] if first_seq is not None else None
            ),
            "truncated": dropped > 0,
            "retained_kinds": kinds,
            "readable_sequences": (
                list(range(first_seq, last_seq + 1)) if first_seq is not None else []
            ),
        }

    # -- queries -------------------------------------------------------------

    @property
    def events(self) -> list[MemAccessEvent]:
        """All complete events currently in the window (oldest first)."""
        return list(self._ring)

    @property
    def cycle_reports(self) -> list[dict[str, Any]]:
        return list(self._cycle_reports)

    def __iter__(self):
        return iter(self._ring)

    def __len__(self) -> int:
        return len(self._ring)

    def query(
        self,
        *,
        kind: str | None = None,
        memory_id: int | None = None,
        memory: Any = None,
        address: int | None = None,
        cycle: int | None = None,
        mode: str | None = None,
        conflict: bool | None = None,
    ) -> list[MemAccessEvent]:
        """Filter retained events by any combination of fields."""
        memory_name = getattr(memory, "name", None)
        if memory_name is None and isinstance(memory, str):
            memory_name = memory
        memory_obj_id = getattr(memory, "id", None)
        result = []
        for ev in self._ring:
            if kind is not None and ev.kind != kind:
                continue
            if memory_id is not None and ev.memory_id != memory_id:
                continue
            if memory_obj_id is not None and ev.memory_id != memory_obj_id:
                continue
            if memory_name is not None and ev.memory_name != memory_name:
                continue
            if address is not None and ev.address != address:
                continue
            if cycle is not None and ev.cycle != cycle:
                continue
            if mode is not None and ev.mode != mode:
                continue
            if conflict is not None and bool(ev.conflict) != bool(conflict):
                continue
            result.append(ev)
        return result

    def write_events(self) -> list[MemAccessEvent]:
        return self.query(kind=WRITE)

    def read_events(self) -> list[MemAccessEvent]:
        return self.query(kind=READ)

    def masked_events(self) -> list[MemAccessEvent]:
        return self.query(kind=PORT_MASKED)

    def single_writes(self) -> list[MemAccessEvent]:
        return self.query(mode=SINGLE)

    def distinct_address_events(self) -> list[MemAccessEvent]:
        return self.query(mode=DISTINCT_ADDRESSES)

    def same_value_collisions(self) -> list[MemAccessEvent]:
        return self.query(mode=SAME_VALUE)

    def conflicts(self) -> list[MemAccessEvent]:
        """Same-address writes carrying different data (real collisions)."""
        return self.query(mode=CONFLICT)

    def summary(self) -> dict[str, Any]:
        status = self.window_status()
        return {
            "name": self.name,
            "recording": self.recording,
            "window": {k: status[k] for k in (
                "capacity", "retained_events", "emitted_events", "dropped_events",
                "complete_seq_range", "truncated",
            )},
            "events_by_kind": status["retained_kinds"],
            "situations": {
                SINGLE: len(self.single_writes()),
                DISTINCT_ADDRESSES: len(self.distinct_address_events()),
                SAME_VALUE: len(self.same_value_collisions()),
                CONFLICT: len(self.conflicts()),
                PORT_MASKED: len(self.masked_events()),
                READ: len(self.read_events()),
            },
        }

    # -- export / rendering --------------------------------------------------

    def export(self) -> dict[str, Any]:
        """Return the full diagnostic report as a JSON-serializable dictionary."""
        return {
            "format": FORMAT_NAME,
            "format_version": FORMAT_VERSION,
            "recorder": self.name,
            "backend": self.backend,
            "clock_convention": (
                "cycle is the zero-based simulation step index (matching "
                "SimulationTrace array indices); clock is cycle+1 (one-based "
                "rising-edge ordinal). Write events are accepted when the "
                "cycle's memory write nets are applied at the edge; read events "
                "sample memory before that cycle's writes."
            ),
            "arbitration": ARBITRATION_LAST_APPLIED,
            "window": self.window_status(),
            "port_catalog": self.port_catalog,
            "cycle_reports": list(self._cycle_reports),
            "events": [ev.to_dict() for ev in self._ring],
        }

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.export(), ensure_ascii=False, indent=indent)

    def write_json(self, path: str | Path) -> Path:
        """Write :meth:`export` as UTF-8 JSON to ``path`` and return it."""
        path = Path(path)
        payload = self.to_json()
        path.write_text(payload, encoding="utf-8")
        return path

    def render_text(self, *, limit: int | None = None) -> str:
        """Render a compact, locatable textual replay of the retained events."""
        lines = [
            f"# Memory diagnostics ({self.name}, backend={self.backend})",
            f"# window: {self.window_status()}",
        ]
        events = self.events
        if limit is not None:
            events = events[-limit:]
        for ev in events:
            loc = (
                f"seq={ev.seq:06d} cycle={ev.cycle:<5d} "
                f"clock={ev.clock:<5d} {ev.kind.upper()}"
            )
            mem = f"mem={ev.memory_name!r}(id={ev.memory_id})"
            if ev.kind == PORT_MASKED:
                lines.append(
                    f"{loc} {mem} port={ev.port} MASKED "
                    f"addr={ev.address} driven_data={ev.value} "
                    f"enable_wire={ev.detail.get('enable_wire')!r}"
                )
            elif ev.kind == READ:
                attr = ev.attribution or {}
                lines.append(
                    f"{loc} {mem} read_port={ev.port} addr={ev.address} "
                    f"readback={ev.value} "
                    f"attribution={attr.get('status')} "
                    f"write_seq={attr.get('write_seq')} "
                    f"source_port={attr.get('source_port')}"
                )
            else:
                winner = (
                    f"winner_port={ev.effective_port} "
                    f"effective={ev.effective_value}"
                )
                source_labels = (
                    f"p{w['port']}@0x{w['address']:x}={w['data']}"
                    f"({'en' if w['enable'] else 'dis'})"
                    for w in ev.writers
                )
                sources = ", ".join(source_labels)
                extra = ""
                if ev.actual_memory_value is not None:
                    extra = (
                        f" actual_cell={ev.actual_memory_value} "
                        f"consistent={ev.semantics_consistent}"
                    )
                lines.append(
                    f"{loc} {mem} mode={ev.mode} addr={ev.address} "
                    f"{winner} sources[{sources}]{extra}"
                )
        return "\n".join(lines)

    def __repr__(self) -> str:
        return (
            f"MemoryDiagnostics(capacity={self.capacity}, "
            f"retained={len(self._ring)}, emitted={self._emitted}, "
            f"recording={self.recording})"
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def coerce_memory_diagnostics(value: Any) -> MemoryDiagnostics | None:
    """Normalize the ``memory_diagnostics`` constructor argument.

    Accepted values:

    * ``None`` -- diagnostics disabled (the default; the generated hot paths are
      unchanged);
    * ``True`` -- create a :class:`MemoryDiagnostics` with default capacity;
    * a :class:`MemoryDiagnostics` instance -- use it directly;
    * a ``dict`` -- passed as keyword arguments to :class:`MemoryDiagnostics`.
    """
    if value is None:
        return None
    if isinstance(value, MemoryDiagnostics):
        return value
    if value is True:
        return MemoryDiagnostics()
    if isinstance(value, dict):
        return MemoryDiagnostics(**value)
    msg = (
        "memory_diagnostics must be None, True, a MemoryDiagnostics instance, "
        f"or a dict of options; got {type(value).__name__}"
    )
    raise PyrtlError(msg)


def export_memory_diagnostics(
    target: Any,
    path: str | Path | None = None,
    *,
    indent: int | None = 2,
) -> dict[str, Any]:
    """Export diagnostics from a recorder or any simulator carrying one.

    :param target: A :class:`MemoryDiagnostics` or a ``Simulation`` /
        ``FastSimulation`` / ``CompiledSimulation`` with a
        ``memory_diagnostics`` attribute.
    :param path: Optional JSON file to write the report to.
    :return: The JSON-serializable report dictionary.
    """
    if isinstance(target, MemoryDiagnostics):
        diag = target
    else:
        diag = getattr(target, "memory_diagnostics", None)
    if not isinstance(diag, MemoryDiagnostics):
        msg = "target has no attached MemoryDiagnostics recorder"
        raise PyrtlError(msg)
    report = diag.export()
    if path is not None:
        payload = json.dumps(report, ensure_ascii=False, indent=indent)
        Path(path).write_text(payload, encoding="utf-8")
    return report


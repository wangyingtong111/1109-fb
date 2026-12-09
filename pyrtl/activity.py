"""
Switching-activity analysis for dynamic power budgeting.

This module measures how many physical signal bits toggle on each simulated clock
cycle. Unlike a naïve count over :class:`~pyrtl.wire.WireVector` names, it first folds
the connectivity-only wiring (``w``, bit-slice ``s`` and concatenation ``c`` nets) down
to the *physical nets* that actually carry a value in the synthesized circuit. Two
named wires that are only aliases of one another therefore share a single physical net
and are never counted twice, no matter how many times the same signal is tapped or
fanned out.

The reports can be grouped by physical net, clock domain, or combinational boundary,
and they keep a bounded, re-playable window of per-cycle activity so that long traces
stay cheap while the hottest sampling cycle remains locatable.
"""

from __future__ import annotations

import enum
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from pyrtl.core import Block, LogicNet, working_block
from pyrtl.pyrtlexceptions import PyrtlError
from pyrtl.wire import Const, Input, Output, Register, WireVector


class Boundary(enum.Enum):
    """Where a physical net sits relative to the sequential/state elements."""

    INPUT = "input"
    """Driven from outside the block; value changes between clock edges."""

    REGISTER = "register"
    """The output of a state element; only changes on a clock edge."""

    COMBINATIONAL = "combinational"
    """Driven by a logic gate or memory read; settles within a cycle."""

    OUTPUT = "output"
    """A block output that is purely combinational connectivity."""

    CONSTANT = "constant"
    """Driven by a constant; never toggles."""


class ActivityScope(enum.Enum):
    """Which physical nets contribute to a profiling run's totals."""

    CLOCKED = "clocked"
    """Only stateful, clock-aligned nets (registers and clock-domain ports).

    This is the default and matches the per-cycle window observable on generated RTL:
    one count per clock edge, with combinational settling excluded.
    """

    COMBINATIONAL = "combinational"
    """Only nets that settle within a cycle and are not state elements."""

    ALL = "all"
    """Every physical net, both clocked and combinational."""


#: Name used for the single implicit clock domain PyRTL models.
DEFAULT_CLOCK = "clock"
#: Name used for nets that have no clock (constants and purely combinational cones).
NO_CLOCK = "none"
#: Clock label recorded for an interval whose value is undetermined (``None``). Such
#: an interval is counted in :attr:`ActivityReport.unknown_intervals`, never as a
#: clocked toggle, so it cannot steal transitions from a real clock domain.
UNKNOWN_CLOCK = "unknown"


class _UnionFind:
    def __init__(self, size: int):
        self._parent = list(range(size))
        self._rank = [0] * size

    def find(self, node: int) -> int:
        parent = self._parent
        root = node
        while parent[root] != root:
            root = parent[root]
        while parent[node] != node:
            grandparent = parent[node]
            parent[node] = root
            node = grandparent
        return root

    def union(self, left: int, right: int) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return
        if self._rank[left_root] < self._rank[right_root]:
            left_root, right_root = right_root, left_root
        self._parent[right_root] = left_root
        if self._rank[left_root] == self._rank[right_root]:
            self._rank[left_root] += 1


@dataclass(frozen=True)
class PhysicalNet:
    """A single physical signal bit after connectivity-only wiring is folded.

    Several :class:`~pyrtl.wire.WireVector` names (and bit positions within them) can
    refer to the same :class:`PhysicalNet`. Each member is recorded in
    :attr:`members` as ``(wire_name, bit_index)`` so that aliases and fan-out remain
    explainable while the net is counted exactly once.
    """

    id: int
    """Stable, dense identifier used in per-cycle activity vectors."""

    name: str
    """Human-readable representative name (``wire`` or ``wire[bit]``)."""

    boundary: Boundary
    """Sequential/combinational classification of the net."""

    clock: str
    """Clock domain the net belongs to."""

    bitwidth: int
    """How many folded physical bits share this net's representative wire."""

    members: tuple[tuple[str, int], ...]
    """Every ``(wire name, bit)`` alias that maps to this physical net."""

    def __str__(self) -> str:
        return self.name


@dataclass
class CycleActivity:
    """Switching observed on the transition into one sampling cycle."""

    cycle: int
    """The cycle whose value is compared against the previous cycle (0-based).

    ``cycle == k`` counts toggles between the stable values of cycles ``k - 1`` and
    ``k``. There is deliberately no entry for cycle zero, because the initial/reset
    value is not a clocked transition.
    """

    toggles: int
    """Total physical-bit toggles on this cycle across the measured scope."""

    by_clock: dict[str, int] = field(default_factory=dict)
    """Toggle count split by clock domain."""

    by_boundary: dict[Boundary, int] = field(default_factory=dict)
    """Toggle count split by combinational boundary."""

    by_net: dict[int, int] = field(default_factory=dict)
    """Per-net toggle count, keyed by :attr:`PhysicalNet.id` (only nets that moved)."""

    phase: str = "active"
    """``"active"`` or ``"reset"``; reset transitions are reported, never mixed in."""

    unknown_bits: int = 0
    """In-scope physical bits whose old or new value was undetermined on this cycle.

    These bits are excluded from :attr:`toggles` and tallied separately, so an unknown
    initial or sampled value is never misread as a zero or a real transition.
    """


def _boundary_for_wire(wire: WireVector) -> Boundary:
    if isinstance(wire, Register):
        return Boundary.REGISTER
    if isinstance(wire, Input):
        return Boundary.INPUT
    if isinstance(wire, Const):
        return Boundary.CONSTANT
    if isinstance(wire, Output):
        return Boundary.OUTPUT
    return Boundary.COMBINATIONAL


def _boundary_rank(boundary: Boundary) -> int:
    # State and ports identify the physical net; plain internal wires are the weakest.
    order = {
        Boundary.REGISTER: 0,
        Boundary.INPUT: 1,
        Boundary.OUTPUT: 2,
        Boundary.CONSTANT: 3,
        Boundary.COMBINATIONAL: 4,
    }
    return order[boundary]


class PhysicalNetlist:
    """Folds a :class:`~pyrtl.core.Block` down to its physical signal nets.

    Connectivity nets (``w``, ``s``, ``c``) only rename or reposition bits, so the
    bits they join represent one physical conductor in the generated circuit. Logic
    gates, registers and memory ports genuinely produce a new signal and therefore
    start a new physical net.
    """

    def __init__(self, block: Block | None = None, clock: str = DEFAULT_CLOCK):
        self.block = working_block(block)
        self.clock_name = clock
        self._build()

    def _build(self) -> None:
        block = self.block
        wires = sorted(block.wirevector_set, key=lambda w: w.name)
        self._wires = wires

        first_index: dict[WireVector, int] = {}
        total_bits = 0
        for wire in wires:
            first_index[wire] = total_bits
            total_bits += wire.bitwidth

        uf = _UnionFind(total_bits)
        for net in block.logic:
            self._union_net(net, first_index, uf)

        # Collect every (wire, bit) member under the root of its equivalence class.
        members: dict[int, list[tuple[str, int]]] = {}
        root_wires: dict[int, list[WireVector]] = {}
        for wire in wires:
            base = first_index[wire]
            for bit in range(wire.bitwidth):
                root = uf.find(base + bit)
                members.setdefault(root, []).append((wire.name, bit))
                root_wires.setdefault(root, []).append(wire)

        roots = sorted(members, key=lambda root: self._root_sort_key(root, root_wires))
        built: list[PhysicalNet] = []
        self._net_by_root: dict[int, PhysicalNet] = {}
        self._index_by_wire_bit: dict[tuple[str, int], int] = {}

        for net_id, root in enumerate(roots):
            representative_wire = self._pick_representative(root_wires[root])
            boundary = _boundary_for_wire(representative_wire)
            clock_domain = self._clock_for(boundary)
            alias_members = tuple(sorted(members[root]))
            rep_bit = self._representative_bit(representative_wire, alias_members)
            name = self._display_name(representative_wire, rep_bit)
            physical_net = PhysicalNet(
                id=net_id,
                name=name,
                boundary=boundary,
                clock=clock_domain,
                bitwidth=representative_wire.bitwidth,
                members=alias_members,
            )
            built.append(physical_net)
            self._net_by_root[root] = physical_net
            for wire_name, bit in alias_members:
                self._index_by_wire_bit[(wire_name, bit)] = net_id

        self.physical_nets: tuple[PhysicalNet, ...] = tuple(built)
        # Map each wire to the physical-net ids that carry its bits, in bit order.
        self.net_ids_by_wire: dict[str, tuple[int, ...]] = {
            wire.name: tuple(
                self._index_by_wire_bit[(wire.name, bit)]
                for bit in range(wire.bitwidth)
            )
            for wire in wires
        }

    def _union_net(
        self,
        net: LogicNet,
        first_index: Mapping[WireVector, int],
        uf: _UnionFind,
    ) -> None:
        if net.op == "w":
            source = net.args[0]
            dest = net.dests[0]
            for bit in range(source.bitwidth):
                uf.union(
                    first_index[source] + bit,
                    first_index[dest] + bit,
                )
        elif net.op == "s":
            source = net.args[0]
            dest = net.dests[0]
            for dest_bit, source_bit in enumerate(net.op_param):
                uf.union(
                    first_index[source] + source_bit,
                    first_index[dest] + dest_bit,
                )
        elif net.op == "c":
            dest = net.dests[0]
            # The first arg occupies the most significant bits. Each arg keeps its
            # internal bit order, and we compute the destination offset independently
            # so later args never inherit a shifted running counter.
            upper = dest.bitwidth
            for source in net.args:
                lower = upper - source.bitwidth
                for bit in range(source.bitwidth):
                    uf.union(
                        first_index[source] + bit,
                        first_index[dest] + lower + bit,
                    )
                upper = lower
        # All other ops genuinely compute a new value, so their destination starts a
        # distinct physical net (registers and memory read ports included).

    def _clock_for(self, boundary: Boundary) -> str:
        if boundary in (Boundary.REGISTER, Boundary.INPUT, Boundary.OUTPUT):
            return self.clock_name
        return NO_CLOCK

    @staticmethod
    def _root_sort_key(
        root: int, root_wires: Mapping[int, list[WireVector]]
    ) -> tuple:
        wire = PhysicalNetlist._pick_representative(root_wires[root])
        return (_boundary_rank(_boundary_for_wire(wire)), wire.name)

    @staticmethod
    def _pick_representative(group_wires: Iterable[WireVector]) -> WireVector:
        return min(
            group_wires,
            key=lambda wire: (
                _boundary_rank(_boundary_for_wire(wire)),
                wire.name,
            ),
        )

    @staticmethod
    def _representative_bit(
        representative: WireVector, members: Sequence[tuple[str, int]]
    ) -> int:
        bits = [bit for name, bit in members if name == representative.name]
        return min(bits) if bits else 0

    @staticmethod
    def _display_name(wire: WireVector, bit: int) -> str:
        if wire.bitwidth == 1:
            return wire.name
        return f"{wire.name}[{bit}]"

    def net_for(self, wire: WireVector | str, bit: int = 0) -> PhysicalNet:
        """Return the physical net carrying ``bit`` of ``wire``."""
        name = wire.name if isinstance(wire, WireVector) else wire
        try:
            net_id = self._index_by_wire_bit[(name, bit)]
        except KeyError:
            msg = f'wire "{name}" bit {bit} is not part of this block'
            raise PyrtlError(msg) from None
        return self.physical_nets[net_id]

    def aliases(self, wire: WireVector | str, bit: int = 0) -> tuple[str, ...]:
        """Return every ``wire[bit]`` name sharing one physical net."""
        net = self.net_for(wire, bit)
        return tuple(f"{name}[{bit_index}]" if bit_index else name
                     for name, bit_index in net.members)

    def physical_values(self, values: Mapping[str, int]) -> dict[int, int]:
        """Extract a ``{physical net id: bit value}`` snapshot from wire values.

        ``values`` maps each wire name to its integer value for one stable cycle.
        Aliased wires collapse onto one id, so the result has exactly one entry per
        physical net rather than one per printed name.
        """
        result = {}
        for wire in self._wires:
            # Wires absent from the snapshot (e.g. internal constants a caller did not
            # sample) are treated as undetermined rather than assumed zero.
            integer_value = values.get(wire.name)
            net_ids = self.net_ids_by_wire[wire.name]
            for bit, net_id in enumerate(net_ids):
                if integer_value is None:
                    result[net_id] = None
                else:
                    result[net_id] = (integer_value >> bit) & 1
        return result

    def __len__(self) -> int:
        return len(self.physical_nets)

    def __iter__(self):
        return iter(self.physical_nets)


class ActivityProfiler:
    """Records per-cycle switching activity over a simulation run.

    The profiler is fed one stable value snapshot per simulated clock cycle. It works
    with :class:`~pyrtl.simulation.Simulation` and
    :class:`~pyrtl.simulation.FastSimulation` through :meth:`record_simulation` or by
    attaching it as a tracer; :class:`~pyrtl.compilesim.CompiledSimulation` only exposes
    inputs/outputs, so a :class:`~pyrtl.simulation.SimulationTrace` (which may track
    internal wires) can be analyzed instead via :meth:`record_trace`.

    Only physical nets toggle, so aliases created by probes, ``w`` nets, slices and
    fan-out never inflate the count.

    :param physical_netlist: Net folding to use. Built from ``block`` when omitted.
    :param reset_cycles: Number of leading cycles treated as the reset phase. The
        transition *into* each of these cycles is reported under ``"reset"`` and kept
        out of the active totals so reset activity can never be claimed as workload.
    :param window: Number of most recent :class:`CycleActivity` records retained for
        detailed replay. Aggregate totals and the global peak always cover the whole
        run, keeping long traces bounded in memory.
    :param include_constants: Include constant physical nets. They never toggle but
        listing them makes the physical-net inventory complete.
    :param scope: Which physical nets contribute to the totals. Defaults to
        :attr:`ActivityScope.CLOCKED`, counting one transition per clock edge. Use
        :attr:`ActivityScope.COMBINATIONAL` to measure unselected but still switching
        datapaths separately, or :attr:`ActivityScope.ALL` for every physical net.
    """

    def __init__(
        self,
        physical_netlist: PhysicalNetlist | None = None,
        *,
        block: Block | None = None,
        reset_cycles: int = 0,
        window: int | None = None,
        include_constants: bool = False,
        scope: ActivityScope = ActivityScope.CLOCKED,
    ):
        self.netlist = physical_netlist or PhysicalNetlist(working_block(block))
        if reset_cycles < 0:
            msg = "reset_cycles must be non-negative"
            raise PyrtlError(msg)
        if window is not None and window < 1:
            msg = "window must be at least one cycle"
            raise PyrtlError(msg)
        self.reset_cycles = reset_cycles
        self.window = window
        self.include_constants = include_constants
        self.scope = self._validate_scope(scope)

        self._previous: dict[int, int] | None = None
        self._cycle_count = 0
        self._cycles: list[CycleActivity] = []
        # Aggregate statistics accumulated for the entire run regardless of window.
        self._total_by_net: dict[int, int] = {}
        self._total_by_clock: dict[str, int] = {}
        self._total_by_boundary: dict[Boundary, int] = {}
        self._active_total = 0
        self._reset_total = 0
        self._unknown_intervals = 0
        self._peak: CycleActivity | None = None

    @staticmethod
    def _validate_scope(scope: ActivityScope | str) -> ActivityScope:
        if isinstance(scope, str):
            try:
                return ActivityScope(scope)
            except ValueError:
                msg = (
                    "scope must be one of "
                    f"{[member.value for member in ActivityScope]}"
                )
                raise PyrtlError(msg) from None
        if not isinstance(scope, ActivityScope):
            msg = "scope must be an ActivityScope member"
            raise PyrtlError(msg)
        return scope

    def _in_scope(self, physical_net: PhysicalNet) -> bool:
        if physical_net.boundary is Boundary.CONSTANT and not self.include_constants:
            return False
        if self.scope is ActivityScope.ALL:
            return True
        if self.scope is ActivityScope.CLOCKED:
            return physical_net.clock != NO_CLOCK
        return physical_net.clock == NO_CLOCK

    # ------------------------------------------------------------------
    # Tracer protocol (an ActivityProfiler can be passed as `tracer`).
    # ------------------------------------------------------------------
    def _set_initial_values(self, default_value, register_value_map, memory_value_map):
        # Reset to a clean run if the simulator re-initializes the same object.
        self.__init__(
            self.netlist,
            reset_cycles=self.reset_cycles,
            window=self.window,
            include_constants=self.include_constants,
            scope=self.scope,
        )

    def add_step(self, value_map):
        self.record({wire.name: value for wire, value in value_map.items()})

    def add_fast_step(self, fastsim):
        self.record(fastsim.context)

    # ------------------------------------------------------------------
    # Core recording.
    # ------------------------------------------------------------------
    def record(self, values: Mapping[str, int]) -> CycleActivity | None:
        """Record one stable-cycle snapshot keyed by wire name.

        The first snapshot establishes the initial/reset baseline and produces no
        toggles. Subsequent snapshots are compared against the previous one.
        """
        current = self.netlist.physical_values(values)
        cycle = self._cycle_count
        self._cycle_count += 1

        if self._previous is None:
            self._previous = current
            return None

        by_net: dict[int, int] = {}
        unknown = False
        unknown_bits = 0
        for net_id, bit_value in current.items():
            old_value = self._previous.get(net_id)
            physical_net = self.netlist.physical_nets[net_id]
            if not self._in_scope(physical_net):
                continue
            if old_value is None or bit_value is None or old_value not in (0, 1):
                unknown = True
                unknown_bits += 1
                continue
            if bit_value != old_value:
                by_net[net_id] = 1

        phase = "reset" if cycle < self.reset_cycles else "active"
        activity = CycleActivity(
            cycle=cycle,
            toggles=sum(by_net.values()),
            by_clock={},
            by_boundary={},
            by_net=by_net,
            phase=phase,
            unknown_bits=unknown_bits,
        )
        for net_id in by_net:
            physical_net = self.netlist.physical_nets[net_id]
            activity.by_clock[physical_net.clock] = (
                activity.by_clock.get(physical_net.clock, 0) + 1
            )
            activity.by_boundary[physical_net.boundary] = (
                activity.by_boundary.get(physical_net.boundary, 0) + 1
            )

        self._accumulate(activity, unknown)
        self._previous = current
        return activity

    def _accumulate(self, activity: CycleActivity, unknown: bool) -> None:
        if unknown:
            self._unknown_intervals += 1
        for net_id, count in activity.by_net.items():
            self._total_by_net[net_id] = self._total_by_net.get(net_id, 0) + count
        for clock, count in activity.by_clock.items():
            self._total_by_clock[clock] = self._total_by_clock.get(clock, 0) + count
        for boundary, count in activity.by_boundary.items():
            self._total_by_boundary[boundary] = (
                self._total_by_boundary.get(boundary, 0) + count
            )
        if activity.phase == "reset":
            self._reset_total += activity.toggles
        else:
            self._active_total += activity.toggles
            if self._peak is None or activity.toggles > self._peak.toggles:
                # Keep a private snapshot so a rolling window can discard the record
                # while the global peak stays available for the full run.
                self._peak = replace(activity)

        self._cycles.append(activity)
        if self.window is not None and len(self._cycles) > self.window:
            del self._cycles[0]

    def record_trace(self, trace) -> "ActivityReport":
        """Consume every cycle of a :class:`~pyrtl.simulation.SimulationTrace`."""
        names = list(trace.trace)
        length = len(trace)
        for cycle in range(length):
            snapshot = {name: trace.trace[name][cycle] for name in names}
            self.record(snapshot)
        return self.report()

    def record_simulation(self, sim, nsteps: int) -> "ActivityReport":
        """Drive ``sim`` for ``nsteps`` cycles while recording each one.

        Inputs are taken from the simulator's pending supplied values, so this is aimed
        at designs with no inputs or at callers that drive ``sim`` themselves and only
        need a bounded tail of profiling; prefer attaching the profiler as a tracer for
        interactive step-by-step use.
        """
        for _ in range(nsteps):
            sim.step()
        return self.report()

    def report(self) -> "ActivityReport":
        """Freeze the statistics gathered so far into an :class:`ActivityReport`."""
        return ActivityReport(
            netlist=self.netlist,
            cycles=tuple(self._cycles),
            total_by_net=dict(self._total_by_net),
            total_by_clock=dict(self._total_by_clock),
            total_by_boundary=dict(self._total_by_boundary),
            active_total=self._active_total,
            reset_total=self._reset_total,
            unknown_intervals=self._unknown_intervals,
            observed_cycles=self._cycle_count,
            reset_cycles=self.reset_cycles,
            window=self.window,
            peak=self._peak,
            scope=self.scope,
        )


@dataclass
class ActivityReport:
    """Immutable summary of a profiled run, with grouping and comparison helpers.

    All cycle numbers refer to the same clock-aligned sampling window as a PyRTL
    simulation trace: cycle ``k`` holds the stable post-edge value, and a toggle on
    cycle ``k`` is the transition from cycle ``k - 1`` to cycle ``k``.
    """

    netlist: PhysicalNetlist
    cycles: tuple[CycleActivity, ...]
    total_by_net: dict[int, int]
    total_by_clock: dict[str, int]
    total_by_boundary: dict[Boundary, int]
    active_total: int
    reset_total: int
    unknown_intervals: int
    observed_cycles: int
    reset_cycles: int
    window: int | None
    peak: CycleActivity | None
    scope: ActivityScope = ActivityScope.CLOCKED

    @property
    def total_toggles(self) -> int:
        """All counted toggles (active workload plus reset phase)."""
        return self.active_total + self.reset_total

    @property
    def peak_cycle(self) -> int | None:
        """Sampling cycle with the most toggles (``None`` if the run never moved)."""
        return None if self.peak is None else self.peak.cycle

    def active_cycles(self) -> tuple[CycleActivity, ...]:
        """Cycle records outside the reset phase."""
        return tuple(cycle for cycle in self.cycles if cycle.phase == "active")

    def reset_cycle_records(self) -> tuple[CycleActivity, ...]:
        """Cycle records that belong to the reset phase."""
        return tuple(cycle for cycle in self.cycles if cycle.phase == "reset")

    def unknown_bits_total(self) -> int:
        """In-scope physical bits skipped because of an undetermined value."""
        return sum(cycle.unknown_bits for cycle in self.cycles)

    def toggles_for(
        self, wire: WireVector | str, bit: int | None = None
    ) -> int:
        """Cumulative toggles on the physical nets backing ``wire``.

        With ``bit`` given, only that physical bit is returned; otherwise the whole
        vector is summed across its (already de-aliased) physical nets.
        """
        name = wire.name if isinstance(wire, WireVector) else wire
        if bit is not None:
            net = self.netlist.net_for(name, bit)
            return self.total_by_net.get(net.id, 0)
        wire_vector = self.netlist.block.get_wirevector_by_name(name, strict=True)
        net_ids = self.netlist.net_ids_by_wire[name]
        unique_nets = {
            net_ids[index]
            for index in range(wire_vector.bitwidth)
        }
        return sum(self.total_by_net.get(net_id, 0) for net_id in unique_nets)

    def net_totals(
        self, *, include_static: bool = False
    ) -> list[tuple[PhysicalNet, int]]:
        """Physical nets with their run-wide toggle counts, busiest first."""
        totals = [
            (net, self.total_by_net.get(net.id, 0))
            for net in self.netlist
        ]
        if not include_static:
            totals = [(net, count) for net, count in totals if count]
        totals.sort(key=lambda item: (-item[1], item[0].name))
        return totals

    def by_clock(self) -> dict[str, int]:
        """Cumulative toggles per clock domain (including the no-clock cone)."""
        return dict(self.total_by_clock)

    def by_boundary(self) -> dict[Boundary, int]:
        """Cumulative toggles per combinational boundary."""
        return dict(self.total_by_boundary)

    def cycle_totals(self) -> list[tuple[int, int]]:
        """``(cycle, total toggles)`` pairs for the retained window."""
        return [(cycle.cycle, cycle.toggles) for cycle in self.cycles]

    def hottest_nets(self, limit: int = 10) -> list[tuple[PhysicalNet, int]]:
        """The physical nets contributing most to the peak cycle."""
        if self.peak is None:
            return []
        ranked = sorted(
            self.peak.by_net.items(),
            key=lambda item: (-item[1], self.netlist.physical_nets[item[0]].name),
        )
        return [
            (self.netlist.physical_nets[net_id], count)
            for net_id, count in ranked[:limit]
        ]

    def compare(self, other: "ActivityReport") -> dict[str, dict[int, int]]:
        """Compare two same-window reports by matching physical nets on shared aliases.

        This is the hook for checking the original design against generated/post-synth
        RTL simulated on the same cycles. Nets are matched when their folded member
        sets intersect (e.g. a renamed post-synth wire that still carries an original
        named bit), rather than by a single printed name.
        """
        own_index = self._alias_index()
        other_index = other._alias_index()
        matched: dict[int, int] = {}
        for member, net_id in own_index.items():
            if member in other_index:
                matched[net_id] = other_index[member]
        return {
            "self": {
                net_id: self.total_by_net.get(net_id, 0) for net_id in matched
            },
            "other": {
                net_id: other.total_by_net.get(other_id, 0)
                for net_id, other_id in matched.items()
            },
            "mapping": matched,
        }

    def _alias_index(self) -> dict[tuple[str, int], int]:
        index = {}
        for net in self.netlist:
            for member in net.members:
                index[member] = net.id
        return index

    def format_report(self, top: int = 10) -> str:
        """Render a compact, human-readable summary."""
        lines = [
            "Switching activity report",
            f"  observed cycles: {self.observed_cycles}"
            f" (reset cycles: {self.reset_cycles})",
            f"  active toggles: {self.active_total}",
            f"  reset toggles: {self.reset_total}",
            f"  unknown intervals skipped: {self.unknown_intervals} "
            f"({self.unknown_bits_total()} undetermined bits)",
        ]
        if self.window is not None:
            lines.append(
                f"  detailed window: last {len(self.cycles)} of "
                f"{max(self.observed_cycles - 1, 0)} transitions"
            )
        if self.peak is not None:
            lines.append(
                f"  peak cycle: {self.peak.cycle} ({self.peak.toggles} toggles)"
            )
        if self.total_by_clock:
            clocks = ", ".join(
                f"{clock}={count}"
                for clock, count in sorted(self.total_by_clock.items())
            )
            lines.append(f"  by clock: {clocks}")
        boundaries = ", ".join(
            f"{boundary.value}={count}"
            for boundary, count in sorted(
                self.total_by_boundary.items(), key=lambda item: item[0].value
            )
        )
        if boundaries:
            lines.append(f"  by boundary: {boundaries}")
        lines.append("  hottest physical nets:")
        for net, count in self.net_totals()[:top]:
            lines.append(
                f"    {net.name:<24} {count:>5}  [{net.boundary.value}/{net.clock}]"
            )
        return "\n".join(lines)


def analyze_trace(
    trace,
    *,
    reset_cycles: int = 0,
    window: int | None = None,
    include_constants: bool = False,
    scope: ActivityScope = ActivityScope.CLOCKED,
    block: Block | None = None,
) -> ActivityReport:
    """Compute an :class:`ActivityReport` directly from a simulation trace.

    The trace is interpreted as one stable sample per clock cycle. Only adjacent
    cycles sharing that same window are compared, so a clocked observation is never
    matched against an unclocked or reset-phase value.
    """
    netlist = PhysicalNetlist(working_block(block))
    profiler = ActivityProfiler(
        netlist,
        reset_cycles=reset_cycles,
        window=window,
        include_constants=include_constants,
        scope=scope,
    )
    return profiler.record_trace(trace)


def profile_simulation(
    sim,
    nsteps: int,
    *,
    reset_cycles: int = 0,
    window: int | None = None,
    include_constants: bool = False,
    scope: ActivityScope = ActivityScope.CLOCKED,
) -> ActivityReport:
    """Run ``sim`` for ``nsteps`` and return its switching-activity report."""
    netlist = PhysicalNetlist(sim.block)
    profiler = ActivityProfiler(
        netlist,
        reset_cycles=reset_cycles,
        window=window,
        include_constants=include_constants,
        scope=scope,
    )
    return profiler.record_simulation(sim, nsteps)

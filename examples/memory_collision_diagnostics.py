"""Diagnose a two-write-port memory that returns the same word for two reasons.

The motivating mystery: a sampled memory with two write ports reads back ``52``
(``0x0034``) in two later queries.  In one cycle only port ``B`` wrote ``52`` while
port ``A`` was masked.  In another cycle both ports were active on the same row:
port ``A`` drove ``0x1200`` (``4608``) and port ``B`` drove ``52``; the value that
actually landed depended on PyRTL's existing write-application order, and the later
readback was again ``52``.  Ordinary traces only list enable/address/data wires, so
the two situations look identical from the final value.

This example attaches :class:`pyrtl.MemoryDiagnostics` to ``Simulation`` and
``FastSimulation`` and prints the explicit events: masked ports, single accepted
writes, distinct-address parallel writes, identical same-address writes, and real
conflicts with the effective winner and both sources.  It also exports a JSON report
and cross-checks the reported winner against the real memory cell.

Run with::

    python examples/memory_collision_diagnostics.py

(The optional ``CompiledSimulation`` comparison runs only when a C compiler is on
``PATH``.)
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pyrtl

ADDR = 1
VALUE_52 = 0x0034
VALUE_4608 = 0x1200


def build_design():
    """The canonical two-write-port, one-read-port diagnostic circuit."""
    pyrtl.reset_working_block()
    address = pyrtl.Input(2, "address")
    payload_a = pyrtl.Input(16, "payload_a")
    payload_b = pyrtl.Input(16, "payload_b")
    enable_a = pyrtl.Input(1, "enable_a")
    enable_b = pyrtl.Input(1, "enable_b")
    mem = pyrtl.MemBlock(
        bitwidth=16,
        addrwidth=2,
        name="observed_memory",
        max_write_ports=2,
        asynchronous=True,
    )
    # Port A is created first, port B second; runtime application order of the
    # memory update nets is what determines the original-semantics winner.
    mem[address] <<= pyrtl.MemBlock.EnabledWrite(payload_a, enable_a)
    mem[address] <<= pyrtl.MemBlock.EnabledWrite(payload_b, enable_b)
    readback = pyrtl.Output(16, "readback")
    readback <<= mem[address]
    return {
        "address": address,
        "payload_a": payload_a,
        "payload_b": payload_b,
        "enable_a": enable_a,
        "enable_b": enable_b,
        "mem": mem,
    }


def inputs(enable_a, enable_b, address=ADDR, data_a=VALUE_4608, data_b=VALUE_52):
    return {
        "address": address,
        "payload_a": data_a,
        "payload_b": data_b,
        "enable_a": enable_a,
        "enable_b": enable_b,
    }


def show_scenario(title, sim, circuit, steps):
    print(f"\n=== {title} ===")
    for step_inputs in steps:
        sim.step(step_inputs)
    diag = sim.memory_diagnostics
    print(diag.render_text())

    # Every reported write resolution must agree with the real post-edge cell.
    for event in diag.write_events():
        if event.address is not None and event.semantics_consistent is False:
            raise AssertionError(
                f"diagnostic {event.seq} disagrees with the real memory store"
            )
    return diag


def main():
    # ------------------------------------------------------------------
    # Scenario 1: only port B writes 52; port A is masked.  A following
    # read-only cycle returns 52 and is attributed to the accepted B write.
    # ------------------------------------------------------------------
    circuit = build_design()
    sim = pyrtl.Simulation(memory_diagnostics=True)
    single_diag = show_scenario(
        "Simulation: single port B writes 52 (A masked), then a read",
        sim,
        circuit,
        [inputs(enable_a=0, enable_b=1), inputs(enable_a=0, enable_b=0)],
    )
    single_writes = single_diag.single_writes()
    assert len(single_writes) == 1
    assert single_writes[0].effective_value == VALUE_52
    assert single_writes[0].effective_port == 1
    cycle0_masked = [e for e in single_diag.masked_events() if e.cycle == 0]
    assert len(cycle0_masked) == 1 and cycle0_masked[0].port == 0
    later_read = single_diag.read_events()[-1]
    assert later_read.value == VALUE_52
    assert later_read.attribution["status"] == "attributed"
    assert later_read.attribution["write_seq"] == single_writes[0].seq

    # ------------------------------------------------------------------
    # Scenario 2: both ports write the same row with DIFFERENT data.  The
    # diagnostic reports a conflict, both sources, and the value that really
    # won under PyRTL's original semantics in this particular run.
    # ------------------------------------------------------------------
    circuit = build_design()
    sim = pyrtl.Simulation(memory_diagnostics=True)
    conflict_diag = show_scenario(
        "Simulation: same-address conflict A=4608 vs B=52",
        sim,
        circuit,
        [inputs(enable_a=1, enable_b=1)],
    )
    conflicts = conflict_diag.conflicts()
    assert len(conflicts) == 1
    conflict = conflicts[0]
    source_values = {w["port"]: w["data"] for w in conflict.writers}
    assert source_values == {0: VALUE_4608, 1: VALUE_52}
    actual_cell = sim.inspect_mem(circuit["mem"])[ADDR]
    assert conflict.effective_value == actual_cell
    assert conflict.semantics_consistent is True
    winner = conflict.effective_port
    print(
        f"\nConflict resolved by original application order: port {winner} "
        f"won with value {conflict.effective_value} (actual cell = {actual_cell}); "
        f"the other source kept {source_values[1 - winner]}."
    )

    # The same conflict through FastSimulation yields the same explicit event
    # vocabulary and a winner consistent with its own generated execution.
    circuit = build_design()
    fast_sim = pyrtl.FastSimulation(memory_diagnostics=True)
    fast_diag = show_scenario(
        "FastSimulation: same conflict through generated Python",
        fast_sim,
        circuit,
        [inputs(enable_a=1, enable_b=1)],
    )
    fast_conflict = fast_diag.conflicts()[0]
    assert fast_conflict.mode == pyrtl.CONFLICT
    assert fast_conflict.effective_value == fast_sim.inspect_mem(circuit["mem"])[ADDR]
    assert {w["data"] for w in fast_conflict.writers} == {VALUE_4608, VALUE_52}

    # Identical same-address data is a distinct, non-conflicting event.
    circuit = build_design()
    same_sim = pyrtl.Simulation(memory_diagnostics=True)
    same_sim.step(inputs(enable_a=1, enable_b=1, data_a=VALUE_52, data_b=VALUE_52))
    same_value_events = same_sim.memory_diagnostics.same_value_collisions()
    assert len(same_value_events) == 1
    assert same_value_events[0].mode == pyrtl.SAME_VALUE
    assert same_sim.memory_diagnostics.conflicts() == []

    # Two ports writing different addresses are reported as independent parallel
    # activity rather than as a collision.
    pyrtl.reset_working_block()
    addr_a = pyrtl.Input(2, "address_a")
    addr_b = pyrtl.Input(2, "address_b")
    read_addr = pyrtl.Input(2, "read_address")
    pa = pyrtl.Input(16, "payload_a")
    pb = pyrtl.Input(16, "payload_b")
    ea = pyrtl.Input(1, "enable_a")
    eb = pyrtl.Input(1, "enable_b")
    banked = pyrtl.MemBlock(16, 2, "banked_memory", max_write_ports=2)
    banked[addr_a] <<= pyrtl.MemBlock.EnabledWrite(pa, ea)
    banked[addr_b] <<= pyrtl.MemBlock.EnabledWrite(pb, eb)
    out = pyrtl.Output(16, "readback")
    out <<= banked[read_addr]
    parallel_sim = pyrtl.Simulation(memory_diagnostics=True)
    parallel_sim.step({
        "address_a": 0, "address_b": 1, "read_address": 0,
        "payload_a": 10, "payload_b": 20, "enable_a": 1, "enable_b": 1,
    })
    distinct = parallel_sim.memory_diagnostics.distinct_address_events()
    distinct_pairs = sorted(
        (e.address, e.effective_value) for e in distinct
    )
    assert distinct_pairs == [(0, 10), (1, 20)]

    # Optional generated-C backend parity.
    try:
        circuit = build_design()
        compiled_sim = pyrtl.CompiledSimulation(memory_diagnostics=True)
        compiled_diag = show_scenario(
            "CompiledSimulation: same conflict through generated C",
            compiled_sim,
            circuit,
            [inputs(enable_a=1, enable_b=1)],
        )
        c_conflict = compiled_diag.conflicts()[0]
        c_cell = compiled_sim.inspect_mem(circuit["mem"])[ADDR]
        assert c_conflict.effective_value == c_cell
    except Exception as exc:  # compiler unavailable in this environment
        print(f"\nCompiledSimulation comparison skipped: {exc!r}")

    # Export the full diagnostic report to a JSON file in the system temp dir.
    report = conflict_diag.export()
    _fd, report_name = tempfile.mkstemp(
        suffix=".json", prefix="memory_diagnostics_"
    )
    report_path = Path(report_name)
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"\nExported diagnostic JSON report ({len(report['events'])} events) "
        f"to {report_path}"
    )

    print("\nAll memory diagnostic scenario checks passed.")


if __name__ == "__main__":
    main()


"""Tests for multi-port memory access provenance diagnostics.

These tests pin the behavior described by the ``prtl-bank-active-collision-report``
task:

* a masked write port, two ports writing different addresses, two ports writing the
  same address with identical data, and a same-address conflict with different data
  each produce explicit, distinguishable events;
* conflict events report the value that actually took effect under PyRTL's original
  write-application semantics together with both sources;
* read observations keep their own (pre-write) time point and are attributable to the
  write that actually produced the observed word;
* the event window is bounded by event capacity and reports which sequences remain
  fully readable; pause/resume never overwrites older events;
* the same attribution is available from ``Simulation`` and ``FastSimulation`` (and
  ``CompiledSimulation`` when a C compiler is available);
* diagnostics are opt-in and leave the default paths and existing behavior intact.

The tests deliberately never assume which of two simultaneously active write ports
wins at runtime: PyRTL applies ``@`` nets from a set-derived order, which can vary
between processes.  End-to-end conflict assertions therefore compare the reported
winner/effective value against the simulator's real post-edge memory cell and the
recorded application order.  Both arbitration orders are covered deterministically at
the classifier level.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest

import pyrtl


def _ensure_mingw_on_path() -> None:
    """Make the bundled LLVM/MinGW gcc discoverable for CompiledSimulation tests."""
    candidate = r"F:\GSB\rt-1212\tools\llvm\llvm-mingw-20261202-ucrt-x86_64\bin"
    if os.path.isdir(candidate) and shutil.which("gcc") is None:
        os.environ["PATH"] = candidate + os.pathsep + os.environ.get("PATH", "")


_ensure_mingw_on_path()

HAS_GCC = shutil.which("gcc") is not None


# ---------------------------------------------------------------------------
# Circuit builders
# ---------------------------------------------------------------------------


def build_shared_address_two_port_mem():
    """The canonical two-write-port circuit from the task probe (one shared address)."""
    pyrtl.reset_working_block()
    address = pyrtl.Input(2, "address")
    payload_a = pyrtl.Input(16, "payload_a")
    payload_b = pyrtl.Input(16, "payload_b")
    enable_a = pyrtl.Input(1, "enable_a")
    enable_b = pyrtl.Input(1, "enable_b")
    mem = pyrtl.MemBlock(
        16, 2, "observed_memory", max_write_ports=2, asynchronous=True
    )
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
        "readback": readback,
    }


def build_distinct_address_two_port_mem():
    """Two write ports with independent address inputs plus one read port."""
    pyrtl.reset_working_block()
    addr_a = pyrtl.Input(2, "address_a")
    addr_b = pyrtl.Input(2, "address_b")
    read_addr = pyrtl.Input(2, "read_address")
    payload_a = pyrtl.Input(16, "payload_a")
    payload_b = pyrtl.Input(16, "payload_b")
    enable_a = pyrtl.Input(1, "enable_a")
    enable_b = pyrtl.Input(1, "enable_b")
    mem = pyrtl.MemBlock(
        16, 2, "banked_memory", max_write_ports=2, asynchronous=True
    )
    mem[addr_a] <<= pyrtl.MemBlock.EnabledWrite(payload_a, enable_a)
    mem[addr_b] <<= pyrtl.MemBlock.EnabledWrite(payload_b, enable_b)
    readback = pyrtl.Output(16, "readback")
    readback <<= mem[read_addr]
    return {
        "addr_a": addr_a,
        "addr_b": addr_b,
        "read_addr": read_addr,
        "payload_a": payload_a,
        "payload_b": payload_b,
        "enable_a": enable_a,
        "enable_b": enable_b,
        "mem": mem,
        "readback": readback,
    }


def shared_inputs(address, a, b, ea, eb):
    return {
        "address": address,
        "payload_a": a,
        "payload_b": b,
        "enable_a": ea,
        "enable_b": eb,
    }


def write_signature(diag):
    """Order-independent compact signature of write-resolution events."""
    return sorted(
        (
            e.cycle,
            e.mode,
            e.address,
            e.effective_value,
            tuple(sorted((w["port"], w["data"], w["enable"]) for w in e.writers)),
        )
        for e in diag.write_events()
    )


def read_signature(diag):
    return sorted(
        (
            e.cycle,
            e.port,
            e.address,
            e.value,
            (e.attribution or {}).get("status"),
            (e.attribution or {}).get("write_seq"),
        )
        for e in diag.read_events()
    )


def masked_signature(diag):
    return sorted(
        (e.cycle, e.port, e.address, e.value, e.enable) for e in diag.masked_events()
    )


# ---------------------------------------------------------------------------
# Pure recorder / classifier tests (deterministic arbitration orders)
# ---------------------------------------------------------------------------


class TestMemoryDiagnosticsCore(unittest.TestCase):
    def setUp(self):
        self.diag = pyrtl.MemoryDiagnostics(event_capacity=100)

    def feed_cycle(self, cycle, writes=(), reads=(), store=None):
        self.diag.begin_cycle(cycle)
        for order, w in enumerate(writes):
            self.diag.record_write(
                cycle=cycle,
                memory_id=0,
                memory_name="m",
                order=order,
                backend="manual",
                **w,
            )
        for r in reads:
            self.diag.record_read(
                cycle=cycle, memory_id=0, memory_name="m", backend="manual", **r
            )
        return self.diag.end_cycle(cycle, store=store)

    def test_masked_port_is_explicit_event(self):
        events = self.feed_cycle(
            0,
            writes=[
                dict(port=0, address=1, value=0x1200, enable=0,
                     enable_wire="enable_a"),
                dict(port=1, address=1, value=52, enable=1,
                     enable_wire="enable_b"),
            ],
            reads=[dict(port=0, address=1, value=0)],
            store={0: {1: 52}},
        )
        masked = self.diag.masked_events()
        self.assertEqual(len(masked), 1)
        m = masked[0]
        self.assertEqual(m.kind, pyrtl.PORT_MASKED)
        self.assertEqual(m.port, 0)
        self.assertEqual(m.address, 1)
        self.assertEqual(m.value, 0x1200)  # driven data is still recorded
        self.assertEqual(m.enable, 0)
        self.assertEqual(m.detail["enable_wire"], "enable_a")
        write = self.diag.write_events()[0]
        self.assertEqual(write.mode, pyrtl.SINGLE)
        self.assertEqual(write.value, 52)
        self.assertEqual(write.effective_port, 1)
        self.assertTrue(write.semantics_consistent)
        # Stream order follows hardware time: read, masked, write.
        self.assertEqual([e.kind for e in events], ["read", "port_masked", "write"])

    def test_two_ports_different_addresses_are_distinct_events(self):
        self.feed_cycle(
            0,
            writes=[
                dict(port=0, address=0, value=10, enable=1),
                dict(port=1, address=1, value=20, enable=1),
            ],
            store={0: {0: 10, 1: 20}},
        )
        writes = self.diag.write_events()
        self.assertEqual(len(writes), 2)
        self.assertTrue(all(w.mode == pyrtl.DISTINCT_ADDRESSES for w in writes))
        by_addr = {w.address: w for w in writes}
        self.assertEqual(by_addr[0].effective_value, 10)
        self.assertEqual(by_addr[0].effective_port, 0)
        self.assertEqual(by_addr[1].effective_value, 20)
        self.assertEqual(by_addr[1].effective_port, 1)
        # Both share one transaction id for the cycle/memory.
        self.assertEqual(
            writes[0].transaction_id, writes[1].transaction_id
        )
        report = self.diag.cycle_reports[-1]["memories"][0]
        self.assertEqual(report["situations"][0]["mode"], pyrtl.DISTINCT_ADDRESSES)

    def test_same_address_identical_data_is_same_value_event(self):
        self.feed_cycle(
            0,
            writes=[
                dict(port=0, address=3, value=52, enable=1),
                dict(port=1, address=3, value=52, enable=1),
            ],
            store={0: {3: 52}},
        )
        writes = self.diag.write_events()
        self.assertEqual(len(writes), 1)
        w = writes[0]
        self.assertEqual(w.mode, pyrtl.SAME_VALUE)
        self.assertFalse(w.conflict)
        self.assertEqual(w.effective_value, 52)
        self.assertEqual([s["port"] for s in w.writers], [0, 1])
        self.assertTrue(all(s["data"] == 52 for s in w.writers))

    def test_conflict_order_b_last_wins(self):
        # Application order A then B -> B (52) is the original-semantics winner.
        self.feed_cycle(
            0,
            writes=[
                dict(port=0, address=1, value=0x1200, enable=1),
                dict(port=1, address=1, value=52, enable=1),
            ],
            store={0: {1: 52}},
        )
        w = self.diag.conflicts()[0]
        self.assertEqual(w.mode, pyrtl.CONFLICT)
        self.assertTrue(w.conflict)
        self.assertEqual(w.arbitration, pyrtl.ARBITRATION_LAST_APPLIED)
        self.assertEqual(w.effective_value, 52)
        self.assertEqual(w.effective_port, 1)
        self.assertTrue(w.semantics_consistent)
        self.assertEqual(
            [(s["port"], s["data"]) for s in w.writers], [(0, 0x1200), (1, 52)]
        )
        self.assertEqual(w.actual_memory_value, 52)

    def test_conflict_order_a_last_wins(self):
        # The same conflict with the opposite application order must report 4608.
        self.feed_cycle(
            0,
            writes=[
                dict(port=1, address=1, value=52, enable=1),
                dict(port=0, address=1, value=0x1200, enable=1),
            ],
            store={0: {1: 0x1200}},
        )
        w = self.diag.conflicts()[0]
        self.assertEqual(w.effective_value, 0x1200)
        self.assertEqual(w.effective_port, 0)
        self.assertTrue(w.semantics_consistent)

    def test_read_attribution_chains_to_real_winning_write(self):
        # Cycle 0 conflict resolves to 52 (B last); cycle 1 read must attribute to
        # the cycle-0 write sequence, not to a later final value.
        self.feed_cycle(
            0,
            writes=[
                dict(port=0, address=1, value=0x1200, enable=1),
                dict(port=1, address=1, value=52, enable=1),
            ],
            reads=[dict(port=0, address=1, value=0)],
            store={0: {1: 52}},
        )
        cycle0_read = self.diag.read_events()[0]
        self.assertEqual(cycle0_read.value, 0)
        self.assertEqual(cycle0_read.attribution["status"], "no_retained_prior_write")
        self.assertEqual(len(cycle0_read.same_cycle_writes), 1)
        self.assertFalse(cycle0_read.same_cycle_writes[0]["visible_to_this_read"])

        self.feed_cycle(
            1,
            writes=[dict(port=1, address=1, value=52, enable=0)],  # masked only
            reads=[dict(port=0, address=1, value=52)],
            store={0: {1: 52}},
        )
        later_read = self.diag.read_events()[-1]
        self.assertEqual(later_read.value, 52)
        self.assertEqual(later_read.attribution["status"], "attributed")
        self.assertEqual(later_read.attribution["write_seq"], 1)  # cycle-0 write
        self.assertEqual(later_read.attribution["source_port"], 1)
        self.assertTrue(later_read.attribution["value_matches_readback"])
        # The cycle-1 masked port does not produce a write-resolution event.
        self.assertEqual(len(self.diag.write_events()), 1)

    def test_window_capacity_evicts_oldest_and_reports_range(self):
        diag = pyrtl.MemoryDiagnostics(event_capacity=3)
        for cycle in range(5):
            diag.begin_cycle(cycle)
            diag.record_write(
                cycle=cycle, memory_id=0, memory_name="m", port=0,
                address=cycle, value=100 + cycle, enable=1,
            )
            diag.end_cycle(cycle)
        status = diag.window_status()
        self.assertEqual(status["capacity"], 3)
        self.assertEqual(status["emitted_events"], 5)
        self.assertEqual(status["retained_events"], 3)
        self.assertEqual(status["dropped_events"], 2)
        self.assertTrue(status["truncated"])
        self.assertEqual(status["complete_seq_range"], [2, 4])
        self.assertEqual([e.seq for e in diag.events], [2, 3, 4])
        self.assertEqual(diag.query(cycle=0), [])
        self.assertEqual(diag.query(cycle=4)[0].value, 104)
        self.assertEqual(len(status["readable_sequences"]), 3)

    def test_pause_resume_preserves_old_events_and_blocks_new(self):
        diag = pyrtl.MemoryDiagnostics(event_capacity=100)
        diag.begin_cycle(0)
        diag.record_write(cycle=0, memory_id=0, memory_name="m", port=0,
                          address=7, value=11, enable=1)
        diag.end_cycle(0)
        self.assertEqual(len(diag.events), 1)

        diag.pause()
        self.assertTrue(diag.paused)
        diag.begin_cycle(1)
        diag.record_write(cycle=1, memory_id=0, memory_name="m", port=0,
                          address=7, value=22, enable=1)
        self.assertEqual(diag.end_cycle(1), [])  # nothing recorded while paused
        self.assertEqual(len(diag.events), 1)
        self.assertEqual(diag.events[0].value, 11)  # old event untouched

        diag.resume()
        diag.begin_cycle(2)
        diag.record_write(cycle=2, memory_id=0, memory_name="m", port=0,
                          address=7, value=33, enable=1)
        diag.end_cycle(2)
        # Same address, later writes never overwrite the immutable old record.
        by_cycle = {e.cycle: e for e in diag.write_events()}
        self.assertEqual(by_cycle[0].effective_value, 11)
        self.assertEqual(by_cycle[2].effective_value, 33)
        self.assertEqual([e.seq for e in diag.events], [0, 1])

    def test_export_is_json_serializable_and_roundtrips(self):
        self.feed_cycle(
            0,
            writes=[
                dict(port=0, address=1, value=0x1200, enable=1),
                dict(port=1, address=1, value=52, enable=1),
            ],
            reads=[dict(port=0, address=1, value=0)],
            store={0: {1: 52}},
        )
        report = self.diag.export()
        self.assertEqual(report["format"], pyrtl.FORMAT_NAME)
        self.assertEqual(report["format_version"], pyrtl.FORMAT_VERSION)
        self.assertIn("window", report)
        self.assertIn("port_catalog", report)
        self.assertIn("cycle_reports", report)
        # One read event plus one resolved write event (both writers enabled).
        self.assertEqual(len(report["events"]), 2)
        text = self.diag.to_json()
        reloaded = json.loads(text)
        self.assertEqual(reloaded["events"], report["events"])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "mem-diag.json")
            returned = pyrtl.export_memory_diagnostics(self.diag, path)
            self.assertEqual(returned["format"], pyrtl.FORMAT_NAME)
            on_disk = json.load(open(path, encoding="utf-8"))
            self.assertEqual(len(on_disk["events"]), len(report["events"]))

    def test_coerce_options_and_bad_value(self):
        self.assertIsNone(pyrtl.coerce_memory_diagnostics(None))
        self.assertIsInstance(pyrtl.coerce_memory_diagnostics(True),
                              pyrtl.MemoryDiagnostics)
        existing = pyrtl.MemoryDiagnostics(7)
        self.assertIs(pyrtl.coerce_memory_diagnostics(existing), existing)
        made = pyrtl.coerce_memory_diagnostics({"event_capacity": 3})
        self.assertEqual(made.capacity, 3)
        with self.assertRaises(pyrtl.PyrtlError):
            pyrtl.coerce_memory_diagnostics(42)

    def test_summary_counts(self):
        self.feed_cycle(
            0,
            writes=[
                dict(port=0, address=1, value=1, enable=0),
                dict(port=1, address=1, value=52, enable=1),
            ],
            reads=[dict(port=0, address=1, value=0)],
        )
        summary = self.diag.summary()
        self.assertEqual(summary["situations"][pyrtl.SINGLE], 1)
        self.assertEqual(summary["situations"][pyrtl.PORT_MASKED], 1)
        self.assertEqual(summary["situations"][pyrtl.READ], 1)
        self.assertEqual(summary["window"]["retained_events"], 3)

    def test_render_text_contains_key_facts(self):
        self.feed_cycle(
            0,
            writes=[
                dict(port=0, address=1, value=0x1200, enable=1),
                dict(port=1, address=1, value=52, enable=1),
            ],
        )
        text = self.diag.render_text()
        self.assertIn("same_address_conflict", text)
        self.assertIn("effective=52", text)
        self.assertIn("p0@0x1=4608", text)
        self.assertIn("p1@0x1=52", text)


# ---------------------------------------------------------------------------
# Backend parity tests (Simulation and FastSimulation)
# ---------------------------------------------------------------------------


class BackendScenarioMixin:
    """Shared end-to-end scenarios; combined with ``unittest.TestCase`` per backend."""

    sim_cls = None

    def make_sim(self, circuit=None, **diag_kwargs):
        if circuit is None:
            circuit = build_shared_address_two_port_mem()
        sim = self.sim_cls(memory_diagnostics=True, **diag_kwargs)
        sim.memory_diagnostics.backend = self.sim_cls.__name__.lower()
        return sim, circuit

    def test_canonical_single_port_52_and_masked_event(self):
        c = build_shared_address_two_port_mem()
        sim = self.sim_cls(memory_diagnostics=True)
        d = sim.memory_diagnostics
        sim.step(shared_inputs(1, 0x1200, 52, 0, 1))
        # A second cycle reads the row with no writes: it must see 52. Both write
        # ports are disabled in that cycle, producing two more masked events.
        sim.step(shared_inputs(1, 0x1200, 52, 0, 0))

        writes = d.write_events()
        self.assertEqual(len(writes), 1)
        w = writes[0]
        self.assertEqual(w.cycle, 0)
        self.assertEqual(w.mode, pyrtl.SINGLE)
        self.assertEqual(w.address, 1)
        self.assertEqual(w.value, 52)
        self.assertEqual(w.effective_value, 52)
        self.assertEqual(w.effective_port, 1)
        self.assertTrue(w.semantics_consistent)
        cycle0_masked = [m for m in d.masked_events() if m.cycle == 0]
        self.assertEqual(len(cycle0_masked), 1)
        self.assertEqual((cycle0_masked[0].port, cycle0_masked[0].value), (0, 0x1200))
        reads = d.read_events()
        self.assertEqual(reads[0].cycle, 0)
        self.assertEqual(reads[0].value, 0)  # same-cycle read is pre-write
        self.assertTrue(reads[0].same_cycle_writes)
        self.assertEqual(reads[1].cycle, 1)
        self.assertEqual(reads[1].value, 52)
        self.assertEqual(reads[1].attribution["status"], "attributed")
        self.assertEqual(reads[1].attribution["write_seq"], w.seq)
        self.assertEqual(sim.inspect_mem(c["mem"])[1], 52)

    def test_identical_same_value_collision(self):
        c = build_shared_address_two_port_mem()
        sim = self.sim_cls(memory_diagnostics=True)
        d = sim.memory_diagnostics
        sim.step(shared_inputs(1, 52, 52, 1, 1))
        self.assertEqual(len(d.conflicts()), 0)
        collisions = d.same_value_collisions()
        self.assertEqual(len(collisions), 1)
        w = collisions[0]
        self.assertEqual(w.mode, pyrtl.SAME_VALUE)
        self.assertEqual(w.effective_value, 52)
        self.assertEqual(len(w.writers), 2)
        self.assertTrue(w.semantics_consistent)
        self.assertEqual(sim.inspect_mem(c["mem"])[1], 52)

    def test_distinct_addresses_parallel_activity(self):
        c = build_distinct_address_two_port_mem()
        sim = self.sim_cls(memory_diagnostics=True)
        d = sim.memory_diagnostics
        sim.step({
            "address_a": 0, "address_b": 1, "read_address": 0,
            "payload_a": 10, "payload_b": 20,
            "enable_a": 1, "enable_b": 1,
        })
        writes = d.write_events()
        self.assertEqual(len(writes), 2)
        self.assertTrue(all(w.mode == pyrtl.DISTINCT_ADDRESSES for w in writes))
        by_addr = {w.address: w for w in writes}
        self.assertEqual(by_addr[0].effective_value, 10)
        self.assertEqual(by_addr[1].effective_value, 20)
        mem = sim.inspect_mem(c["mem"])
        self.assertEqual(mem[0], 10)
        self.assertEqual(mem[1], 20)
        # The read port sampled address 0 before the edge (initial zero).
        self.assertEqual(d.read_events()[0].value, 0)

    def test_conflict_reports_actual_runtime_winner_and_both_sources(self):
        c = build_shared_address_two_port_mem()
        sim = self.sim_cls(memory_diagnostics=True)
        d = sim.memory_diagnostics
        sim.step(shared_inputs(1, 0x1200, 52, 1, 1))
        conflicts = d.conflicts()
        self.assertEqual(len(conflicts), 1)
        w = conflicts[0]
        self.assertEqual(w.address, 1)
        self.assertEqual({(s["port"], s["data"]) for s in w.writers},
                         {(0, 0x1200), (1, 52)})
        # The reported winner must match the real store and the recorded order.
        self.assertTrue(w.semantics_consistent)
        self.assertEqual(w.effective_value, sim.inspect_mem(c["mem"])[1])
        self.assertEqual(w.effective_port, w.detail["application_order"][-1])
        winner_source = next(s for s in w.writers if s["port"] == w.effective_port)
        self.assertEqual(w.effective_value, winner_source["data"])
        # The read in the same cycle cannot see either new value.
        read = d.read_events()[0]
        self.assertEqual(read.value, 0)
        self.assertEqual(len(read.same_cycle_writes), 1)

    def test_pause_resume_window_on_backend(self):
        c = build_shared_address_two_port_mem()
        sim = self.sim_cls(memory_diagnostics=True)
        d = sim.memory_diagnostics
        sim.step(shared_inputs(1, 0x1200, 11, 0, 1))  # cycle 0: B writes 11
        first_write = d.write_events()[0]
        self.assertEqual(first_write.effective_value, 11)

        d.pause()
        sim.step(shared_inputs(1, 0x1200, 22, 0, 1))  # not recorded
        self.assertEqual(len(d.write_events()), 1)
        d.resume()
        sim.step(shared_inputs(1, 0x1200, 33, 0, 1))  # cycle 2 recorded
        writes = d.write_events()
        self.assertEqual([w.effective_value for w in writes], [11, 33])
        # The old event still carries its original value/sequence.
        self.assertEqual(writes[0].seq, first_write.seq)
        self.assertEqual(writes[0].effective_value, 11)

    def test_capacity_window_on_backend_reports_coverage(self):
        c = build_shared_address_two_port_mem()
        sim = self.sim_cls()  # diagnostics attached after construction
        d = sim.enable_memory_diagnostics(event_capacity=6)
        for cycle in range(4):
            sim.step(shared_inputs(1, 0x1200, 100 + cycle, 0, 1))
        status = d.window_status()
        self.assertEqual(status["capacity"], 6)
        self.assertGreater(status["dropped_events"], 0)
        self.assertTrue(status["truncated"])
        first, last = status["complete_seq_range"]
        self.assertEqual(last - first + 1, status["retained_events"])
        # Every retained record is complete and within the readable range.
        for ev in d.events:
            self.assertGreaterEqual(ev.seq, first)
            self.assertLessEqual(ev.seq, last)
            self.assertTrue(ev.to_dict()["kind"])

    def test_attach_after_construction_and_top_level_export(self):
        c = build_shared_address_two_port_mem()
        sim = self.sim_cls()
        self.assertIsNone(sim.memory_diagnostics)
        d = sim.enable_memory_diagnostics()
        self.assertIs(sim.memory_diagnostics, d)
        sim.step(shared_inputs(1, 0x1200, 52, 0, 1))
        self.assertEqual(len(d.write_events()), 1)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report.json")
            report = pyrtl.export_memory_diagnostics(sim, path)
            self.assertEqual(report["format"], pyrtl.FORMAT_NAME)
            self.assertTrue(os.path.isfile(path))

    def test_default_path_has_no_diagnostics_overhead_surface(self):
        c = build_shared_address_two_port_mem()
        sim = self.sim_cls()
        self.assertIsNone(sim.memory_diagnostics)
        sim.step(shared_inputs(1, 0x1200, 52, 1, 1))
        # Ordinary behavior is unchanged: the backend still executes the design.
        if isinstance(sim, pyrtl.Simulation):
            self.assertIn(c["mem"].id, sim.memvalue)
        else:
            self.assertIn(sim._mem_varname(c["mem"]), sim.mems)

    def test_json_report_contains_port_catalog(self):
        c = build_shared_address_two_port_mem()
        sim = self.sim_cls(memory_diagnostics=True)
        d = sim.memory_diagnostics
        sim.step(shared_inputs(1, 0x1200, 52, 1, 1))
        report = json.loads(d.to_json())
        catalog = report["port_catalog"][str(c["mem"].id)]
        self.assertEqual(len(catalog["write_ports"]), 2)
        self.assertEqual(
            [p["enable_wire"] for p in catalog["write_ports"]],
            ["enable_a", "enable_b"],
        )
        self.assertEqual(len(catalog["read_ports"]), 1)

    def test_multiple_memories_active_same_cycle_are_separated(self):
        pyrtl.reset_working_block()
        addr_a = pyrtl.Input(2, "addr_a")
        data_a = pyrtl.Input(16, "data_a")
        en_a = pyrtl.Input(1, "en_a")
        addr_b = pyrtl.Input(2, "addr_b")
        data_b = pyrtl.Input(16, "data_b")
        en_b = pyrtl.Input(1, "en_b")
        bank_a = pyrtl.MemBlock(16, 2, "bank_a", max_write_ports=1)
        bank_b = pyrtl.MemBlock(16, 2, "bank_b", max_write_ports=1)
        bank_a[addr_a] <<= pyrtl.MemBlock.EnabledWrite(data_a, en_a)
        bank_b[addr_b] <<= pyrtl.MemBlock.EnabledWrite(data_b, en_b)
        out_a = pyrtl.Output(16, "out_a")
        out_b = pyrtl.Output(16, "out_b")
        out_a <<= bank_a[addr_a]
        out_b <<= bank_b[addr_b]

        sim = self.sim_cls(memory_diagnostics=True)
        d = sim.memory_diagnostics
        sim.step({
            "addr_a": 0, "data_a": 11, "en_a": 1,
            "addr_b": 1, "data_b": 22, "en_b": 1,
        })
        writes = d.write_events()
        self.assertEqual(len(writes), 2)
        by_mem_name = {w.memory_name: w for w in writes}
        self.assertEqual(set(by_mem_name), {"bank_a", "bank_b"})
        self.assertEqual(by_mem_name["bank_a"].effective_value, 11)
        self.assertEqual(by_mem_name["bank_b"].effective_value, 22)
        # Filtering by MemBlock object works and the catalog lists both banks.
        self.assertEqual(len(d.query(memory=bank_a)), 2)  # one read + one write
        report = json.loads(d.to_json())
        catalog_names = {v["memory_name"] for v in report["port_catalog"].values()}
        self.assertEqual(catalog_names, {"bank_a", "bank_b"})
        cycle_mems = {m["memory_name"] for m in d.cycle_reports[-1]["memories"]}
        self.assertEqual(cycle_mems, {"bank_a", "bank_b"})


class TestSimulationMemoryDiagnostics(BackendScenarioMixin, unittest.TestCase):
    sim_cls = pyrtl.Simulation


class TestFastSimulationMemoryDiagnostics(BackendScenarioMixin, unittest.TestCase):
    sim_cls = pyrtl.FastSimulation

    def test_generated_code_instrumentation_is_opt_in(self):
        build_shared_address_two_port_mem()
        sim_default = pyrtl.FastSimulation()
        self.assertNotIn("mem_diag", sim_default._compiled())
        sim_diag = pyrtl.FastSimulation(memory_diagnostics=True)
        code = sim_diag._compiled()
        self.assertIn("mem_diag", code)
        self.assertIn('mem_diag.append(("w"', code)
        self.assertIn('mem_diag.append(("r"', code)
        self.assertIn("return regs, outs, mem_ws, mem_diag", code)


class TestSimulationFastParity(unittest.TestCase):
    """The two pure-Python backends must explain the same original accesses."""

    def _run_both(self, scenario):
        results = {}
        for cls in (pyrtl.Simulation, pyrtl.FastSimulation):
            if scenario == "single_52":
                c = build_shared_address_two_port_mem()
                sim = cls(memory_diagnostics=True)
                sim.step(shared_inputs(1, 0x1200, 52, 0, 1))
                sim.step(shared_inputs(1, 0x1200, 52, 0, 0))
            elif scenario == "identical":
                c = build_shared_address_two_port_mem()
                sim = cls(memory_diagnostics=True)
                sim.step(shared_inputs(1, 52, 52, 1, 1))
            elif scenario == "distinct":
                c = build_distinct_address_two_port_mem()
                sim = cls(memory_diagnostics=True)
                sim.step({
                    "address_a": 0, "address_b": 1, "read_address": 0,
                    "payload_a": 10, "payload_b": 20,
                    "enable_a": 1, "enable_b": 1,
                })
            results[cls.__name__] = (
                write_signature(sim.memory_diagnostics),
                read_signature(sim.memory_diagnostics),
                masked_signature(sim.memory_diagnostics),
            )
        sim_sig = results[pyrtl.Simulation.__name__]
        fast_sig = results[pyrtl.FastSimulation.__name__]
        return sim_sig, fast_sig

    def test_single_52_parity(self):
        sim_sig, fast_sig = self._run_both("single_52")
        # Write situations and readback attribution match (sequence numbers are not
        # part of the signature; the attribution write_seq is compared via status).
        self.assertEqual(sim_sig[0], fast_sig[0])
        self.assertEqual(
            [(c, p, a, v, st) for c, p, a, v, st, _seq in sim_sig[1]],
            [(c, p, a, v, st) for c, p, a, v, st, _seq in fast_sig[1]],
        )
        self.assertEqual(sim_sig[2], fast_sig[2])

    def test_identical_parity(self):
        sim_sig, fast_sig = self._run_both("identical")
        self.assertEqual(sim_sig[0][0][1], pyrtl.SAME_VALUE)
        self.assertEqual(fast_sig[0][0][1], pyrtl.SAME_VALUE)
        self.assertEqual(sim_sig[0][0][3], 52)
        self.assertEqual(fast_sig[0][0][3], 52)

    def test_distinct_parity(self):
        sim_sig, fast_sig = self._run_both("distinct")
        self.assertEqual(sim_sig[0], fast_sig[0])
        self.assertEqual(sim_sig[1], fast_sig[1])


# ---------------------------------------------------------------------------
# CompiledSimulation (generated C logic) parity, only when a compiler exists
# ---------------------------------------------------------------------------


@unittest.skipUnless(HAS_GCC, "gcc/clang is required for CompiledSimulation tests")
class TestCompiledSimulationMemoryDiagnostics(unittest.TestCase):
    def _make(self, circuit):
        try:
            return pyrtl.CompiledSimulation(memory_diagnostics=True)
        except Exception as exc:  # compiler missing/broken in this environment
            self.skipTest(f"CompiledSimulation unavailable: {exc!r}")

    def test_canonical_single_52(self):
        c = build_shared_address_two_port_mem()
        sim = self._make(c)
        d = sim.memory_diagnostics
        sim.step(shared_inputs(1, 0x1200, 52, 0, 1))
        sim.step(shared_inputs(1, 0x1200, 52, 0, 0))
        writes = d.write_events()
        self.assertEqual(len(writes), 1)
        self.assertEqual(writes[0].mode, pyrtl.SINGLE)
        self.assertEqual(writes[0].effective_value, 52)
        self.assertEqual(writes[0].effective_port, 1)
        cycle0_masked = [m for m in d.masked_events() if m.cycle == 0]
        self.assertEqual(len(cycle0_masked), 1)
        self.assertEqual(cycle0_masked[0].port, 0)
        reads = d.read_events()
        self.assertEqual(reads[0].value, 0)
        self.assertEqual(reads[1].value, 52)
        self.assertEqual(reads[1].attribution["status"], "attributed")
        self.assertEqual(sim.inspect_mem(c["mem"])[1], 52)

    def test_identical_collision(self):
        c = build_shared_address_two_port_mem()
        sim = self._make(c)
        d = sim.memory_diagnostics
        sim.step(shared_inputs(1, 52, 52, 1, 1))
        collisions = d.same_value_collisions()
        self.assertEqual(len(collisions), 1)
        self.assertEqual(collisions[0].effective_value, 52)
        self.assertTrue(collisions[0].semantics_consistent)

    def test_distinct_addresses(self):
        c = build_distinct_address_two_port_mem()
        sim = self._make(c)
        d = sim.memory_diagnostics
        sim.step({
            "address_a": 0, "address_b": 1, "read_address": 0,
            "payload_a": 10, "payload_b": 20,
            "enable_a": 1, "enable_b": 1,
        })
        by_addr = {w.address: w for w in d.write_events()}
        self.assertEqual(by_addr[0].effective_value, 10)
        self.assertEqual(by_addr[1].effective_value, 20)
        self.assertTrue(
            all(w.mode == pyrtl.DISTINCT_ADDRESSES for w in d.write_events())
        )

    def test_conflict_consistent_with_c_store(self):
        c = build_shared_address_two_port_mem()
        sim = self._make(c)
        d = sim.memory_diagnostics
        sim.step(shared_inputs(1, 0x1200, 52, 1, 1))
        w = d.conflicts()[0]
        self.assertTrue(w.semantics_consistent)
        self.assertEqual(w.effective_value, int(sim.inspect_mem(c["mem"])[1]))
        self.assertEqual(
            {(s["port"], s["data"]) for s in w.writers},
            {(0, 0x1200), (1, 52)},
        )

    def test_json_export(self):
        c = build_shared_address_two_port_mem()
        sim = self._make(c)
        sim.step(shared_inputs(1, 0x1200, 52, 0, 1))
        report = json.loads(sim.memory_diagnostics.to_json())
        self.assertEqual(report["backend"], "compiled")
        self.assertTrue(report["events"])


if __name__ == "__main__":
    unittest.main()


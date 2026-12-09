import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pyrtl

OUTPUT_NAMES = (
    "addr_out",
    "data_out",
    "record_out",
    "label_out",
    "committed",
)
MEMORY_NAMES = ("data_mem", "record_mem", "label_mem")
PRE_VALUES = (1, 1, 1)
POST_VALUES = (1, 0)
ALL_VALUES = PRE_VALUES + POST_VALUES
MEMORY_SIZE = 4


def run_icarus_check(directory, rtl_path, tb_path):
    iverilog = shutil.which("iverilog")
    vvp = shutil.which("vvp")
    compiled_path = directory / "checkpoint_sim.vvp"
    compile_result = subprocess.run(
        [
            iverilog,
            "-g2012",
            "-o",
            str(compiled_path),
            str(rtl_path),
            str(tb_path),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if compile_result.returncode == 0 and compiled_path.exists():
        run_result = subprocess.run(
            [vvp, str(compiled_path)],
            check=False,
            capture_output=True,
            text=True,
            cwd=directory,
            timeout=60,
        )
        if run_result.returncode == 0 and "RTL_CHECK_DONE" in run_result.stdout:
            return run_result

    suite_root = Path(iverilog).parent.parent
    ivl = suite_root / "lib" / "ivl" / "ivl.exe"
    target = suite_root / "lib" / "ivl" / "vvp.tgt"
    system_vpi = suite_root / "lib" / "ivl" / "system.vpi"
    config_path = directory / "ivl-abs.conf"
    config_path.write_text(
        "functor:cprop\n"
        "functor:nodangle\n"
        f"flag:DLL={target.as_posix()}\n",
        encoding="utf-8",
    )
    compile_fallback = subprocess.run(
        [str(ivl), "-C", str(config_path), str(rtl_path), str(tb_path)],
        check=False,
        capture_output=True,
        text=True,
        cwd=directory,
        timeout=60,
    )
    if compile_fallback.returncode != 0:
        return compile_fallback

    return subprocess.run(
        [vvp, "-M", "-", "-m", str(system_vpi), str(directory / "a.out")],
        check=False,
        capture_output=True,
        text=True,
        cwd=directory,
        timeout=60,
    )


def build_controller():
    pyrtl.reset_working_block()
    pyrtl.wire._reset_wire_indexers()
    pyrtl.memory._reset_memory_indexer()

    addr = pyrtl.Register(name="addr", bitwidth=2, reset_value=0)
    go = pyrtl.Input(name="go", bitwidth=1)
    data_mem = pyrtl.MemBlock(
        name="data_mem", addrwidth=2, bitwidth=8
    )
    record_mem = pyrtl.MemBlock(
        name="record_mem", addrwidth=2, bitwidth=8, max_write_ports=2
    )
    label_mem = pyrtl.MemBlock(name="label_mem", addrwidth=2, bitwidth=4)

    addr_out = pyrtl.Output(name="addr_out", bitwidth=2)
    data_out = pyrtl.Output(name="data_out", bitwidth=8)
    record_out = pyrtl.Output(name="record_out", bitwidth=8)
    label_out = pyrtl.Output(name="label_out", bitwidth=4)
    committed = pyrtl.Output(name="committed", bitwidth=1)

    wrapped_addr = (addr + pyrtl.Const(1, bitwidth=2)).truncate(2)
    first_data = (addr.zero_extended(8) + pyrtl.Const(10, bitwidth=8)).truncate(8)
    second_data = (addr.zero_extended(8) + pyrtl.Const(20, bitwidth=8)).truncate(8)
    label_data = addr.zero_extended(4)
    next_addr = pyrtl.select(
        go,
        (addr + pyrtl.Const(1, bitwidth=2)).truncate(2),
        addr,
    )

    addr_out <<= addr
    data_out <<= data_mem[addr]
    record_out <<= record_mem[addr]
    label_out <<= label_mem[addr]
    committed <<= go

    record_mem[addr] <<= pyrtl.MemBlock.EnabledWrite(first_data, enable=go)
    record_mem[wrapped_addr] <<= pyrtl.MemBlock.EnabledWrite(
        second_data, enable=go
    )
    label_mem[addr] <<= pyrtl.MemBlock.EnabledWrite(label_data, enable=go)
    addr.next <<= next_addr

    return SimpleNamespace(
        addr=addr,
        go=go,
        data_mem=data_mem,
        record_mem=record_mem,
        label_mem=label_mem,
        addr_out=addr_out,
        data_out=data_out,
        record_out=record_out,
        label_out=label_out,
        committed=committed,
    )


def make_tracer(wires):
    return pyrtl.SimulationTrace(
        [
            wires.addr,
            wires.go,
            wires.addr_out,
            wires.data_out,
            wires.record_out,
            wires.label_out,
            wires.committed,
        ]
    )


def memory_row(sim, wires):
    return tuple(
        sim.inspect_mem(getattr(wires, name)).get(address, sim.default_value)
        for name in MEMORY_NAMES
        for address in range(MEMORY_SIZE)
    )


def run_cycles(sim, values, wires=None, record_memory=False):
    rows = []
    memories = []
    for value in values:
        sim.step({"go": int(value)})
        rows.append(tuple(sim.inspect(name) for name in OUTPUT_NAMES))
        if record_memory:
            memories.append(memory_row(sim, wires))
    return rows, memories


def run_scenario():
    wires = build_controller()
    initial_memory = {wires.data_mem: {0: 11}}
    full = pyrtl.Simulation(
        memory_value_map=initial_memory,
        tracer=make_tracer(wires),
    )

    pre_rows, pre_memories = run_cycles(full, PRE_VALUES, wires, True)
    pause_display = int(full.value[wires.addr])
    pause_next_edge = int(full.regvalue[wires.addr])
    snapshot = full.snapshot()
    snapshot_copy = snapshot.memory_value_map()

    post_rows, post_memories = run_cycles(full, POST_VALUES, wires, True)

    return SimpleNamespace(
        wires=wires,
        full=full,
        snapshot=snapshot,
        snapshot_copy=snapshot_copy,
        pause_display=pause_display,
        pause_next_edge=pause_next_edge,
        pre_rows=pre_rows,
        post_rows=post_rows,
        full_rows=pre_rows + post_rows,
        pre_memories=pre_memories,
        post_memories=post_memories,
        full_memories=pre_memories + post_memories,
        initial_memory=initial_memory,
    )


def memory_display_expressions(prefix):
    return ", ".join(
        f"{prefix}_dut.{name}[{address}]"
        for name in MEMORY_NAMES
        for address in range(MEMORY_SIZE)
    )


def verilog_display(indent, message, arguments):
    return f'{indent}$display("{message}", {arguments});'


def build_rtl_testbench(scenario):
    wires = scenario.wires
    snapshot = scenario.snapshot
    lines = [
        "`timescale 1ns/1ps",
        "module checkpoint_tb;",
        "    reg clk;",
        "    reg full_go;",
        "    reg resume_go;",
        f"    reg [0:0] full_seq [0:{len(ALL_VALUES) - 1}];",
        f"    reg [0:0] resume_seq [0:{len(POST_VALUES) - 1}];",
        "    integer cycle;",
        "    integer i;",
        "    wire [1:0] full_addr_out;",
        "    wire [7:0] full_data_out;",
        "    wire [7:0] full_record_out;",
        "    wire [3:0] full_label_out;",
        "    wire full_committed;",
        "    wire [1:0] resume_addr_out;",
        "    wire [7:0] resume_data_out;",
        "    wire [7:0] resume_record_out;",
        "    wire [3:0] resume_label_out;",
        "    wire resume_committed;",
        "",
        "    checkpoint_controller full_dut (",
        "        .clk(clk), .go(full_go),",
        "        .addr_out(full_addr_out), .data_out(full_data_out),",
        "        .record_out(full_record_out), .label_out(full_label_out),",
        "        .committed(full_committed)",
        "    );",
        "",
        "    checkpoint_controller resume_dut (",
        "        .clk(clk), .go(resume_go),",
        "        .addr_out(resume_addr_out), .data_out(resume_data_out),",
        "        .record_out(resume_record_out), .label_out(resume_label_out),",
        "        .committed(resume_committed)",
        "    );",
        "",
        "    always #5 clk = ~clk;",
        "",
        "    initial begin",
        "        clk = 1'b0;",
    ]

    for index, value in enumerate(ALL_VALUES):
        lines.append(f"        full_seq[{index}] = 1'b{value};")
    for index, value in enumerate(POST_VALUES):
        lines.append(f"        resume_seq[{index}] = 1'b{value};")

    lines.append("        full_dut.addr = 2'd0;")
    for name in MEMORY_NAMES:
        lines.append(f"        for (i = 0; i < {MEMORY_SIZE}; i = i + 1)")
        lines.append(f"            full_dut.{name}[i] = 8'd0;")
    for mem, values in scenario.initial_memory.items():
        for address, value in values.items():
            width = mem.bitwidth
            lines.append(
                f"        full_dut.{mem.name}[{address}] = {width}'d{value};"
            )

    lines.append(
        "        resume_dut.addr = "
        f"2'd{snapshot.register_values[wires.addr]};"
    )
    for name in MEMORY_NAMES:
        lines.append(f"        for (i = 0; i < {MEMORY_SIZE}; i = i + 1)")
        lines.append(f"            resume_dut.{name}[i] = 8'd0;")
    for mem, values in snapshot.memory_values.items():
        for address, value in values.items():
            width = mem.bitwidth
            lines.append(
                f"        resume_dut.{mem.name}[{address}] = {width}'d{value};"
            )

    full_output_names = (
        "full_addr_out",
        "full_data_out",
        "full_record_out",
        "full_label_out",
        "full_committed",
    )
    resume_outputs = tuple(f"resume_{name}" for name in OUTPUT_NAMES)
    full_mem_exprs = memory_display_expressions("full")
    resume_mem_exprs = memory_display_expressions("resume")
    value_spec = " ".join(["%0d"] * len(OUTPUT_NAMES))
    memory_spec = " ".join(["%0d"] * (len(MEMORY_NAMES) * MEMORY_SIZE))
    full_output_args = ", ".join(full_output_names)
    resume_output_args = ", ".join(resume_outputs)

    row0_lines = [
        verilog_display(
            "        ", f"FULLROW 0 {value_spec}", full_output_args
        ),
        verilog_display(
            "        ", f"RESROW 0 {value_spec}", resume_output_args
        ),
    ]
    full_mem_loop_line = verilog_display(
        "            ",
        f"MEMROW full %0d {memory_spec}",
        f"cycle - 1, {full_mem_exprs}",
    )
    resume_mem_loop_line = verilog_display(
        "                ",
        f"MEMROW resume %0d {memory_spec}",
        f"cycle - 1, {resume_mem_exprs}",
    )
    full_row_loop_line = verilog_display(
        "            ",
        f"FULLROW %0d {value_spec}",
        f"cycle, {full_output_args}",
    )
    resume_row_loop_line = verilog_display(
        "                ",
        f"RESROW %0d {value_spec}",
        f"cycle, {resume_output_args}",
    )
    full_mem_final_line = verilog_display(
        "        ",
        f"MEMROW full %0d {memory_spec}",
        f"4, {full_mem_exprs}",
    )
    resume_mem_final_line = verilog_display(
        "        ",
        f"MEMROW resume %0d {memory_spec}",
        f"1, {resume_mem_exprs}",
    )

    lines.extend(
        [
            "        full_go = full_seq[0];",
            "        resume_go = resume_seq[0];",
            "        #4;",
            *row0_lines,
            "        for (cycle = 1; cycle <= 4; cycle = cycle + 1) begin",
            "            @(negedge clk);",
            full_mem_loop_line,
            "            if (cycle <= 2) begin",
            resume_mem_loop_line,
            "            end",
            "            full_go = full_seq[cycle];",
            "            if (cycle == 1) begin",
            "                resume_go = resume_seq[1];",
            "            end",
            "            #4;",
            full_row_loop_line,
            "            if (cycle == 1) begin",
            resume_row_loop_line,
            "            end",
            "        end",
            "        @(negedge clk);",
            full_mem_final_line,
            resume_mem_final_line,
            '        $display("RTL_CHECK_DONE");',
            "        #10 $finish;",
            "    end",
            "endmodule",
            "",
        ]
    )
    return "\n".join(lines)


class CheckpointResumeTests(unittest.TestCase):
    def test_snapshot_uses_next_clock_register_version(self):
        scenario = run_scenario()
        wires = scenario.wires
        snapshot = scenario.snapshot

        self.assertEqual(scenario.pause_display, 2)
        self.assertEqual(scenario.pause_next_edge, 3)
        self.assertEqual(snapshot.display_register_values[wires.addr], 2)
        self.assertEqual(snapshot.register_values[wires.addr], 3)
        self.assertEqual(snapshot.cycle_count, 3)
        self.assertEqual(snapshot.memory_values[wires.record_mem][2], 12)
        self.assertEqual(set(snapshot.memory_values[wires.data_mem]), {0})
        self.assertEqual(
            set(snapshot.memory_values[wires.label_mem]), {0, 1, 2}
        )
        self.assertNotIn(3, snapshot.memory_values[wires.label_mem])

        self.assertEqual(
            dict(snapshot.memory_values[wires.record_mem]),
            {0: 10, 1: 11, 2: 12, 3: 22},
        )

        _post_rows, _post_memories = run_cycles(
            scenario.full, POST_VALUES, wires
        )
        self.assertEqual(snapshot.register_values[wires.addr], 3)
        self.assertEqual(
            dict(snapshot.memory_values[wires.record_mem]),
            {0: 10, 1: 11, 2: 12, 3: 22},
        )

    def test_stepwise_resume_matches_uninterrupted_run(self):
        scenario = run_scenario()
        wires = scenario.wires
        resumed = scenario.snapshot.restore(tracer=make_tracer(wires))

        rows, memories = run_cycles(resumed, POST_VALUES, wires, True)

        self.assertEqual(rows, scenario.post_rows)
        self.assertEqual(memories, scenario.post_memories)
        self.assertEqual(rows[0][0], 3)
        self.assertEqual(rows[0][1], 0)
        self.assertEqual(rows[0][2], 22)
        self.assertEqual(rows[1][0], 0)
        self.assertEqual(rows[1][1], 11)
        self.assertEqual(rows[1][4], 0)

    def test_full_step_multiple_resume_has_same_visible_order(self):
        scenario = run_scenario()
        wires = scenario.wires
        resumed = pyrtl.Simulation.from_snapshot(
            scenario.snapshot, tracer=make_tracer(wires)
        )
        self.assertEqual(len(resumed.tracer), 0)
        resumed.step_multiple({"go": list(POST_VALUES)})

        self.assertEqual(resumed.tracer.trace["addr_out"][-2:], [3, 0])
        self.assertEqual(resumed.tracer.trace["data_out"][-2:], [0, 11])
        self.assertEqual(
            resumed.tracer.trace["committed"][-2:], [1, 0]
        )
        for memory in (
            wires.data_mem,
            wires.record_mem,
            wires.label_mem,
        ):
            self.assertEqual(
                resumed.inspect_mem(memory),
                scenario.full.inspect_mem(memory),
            )

    def test_repeated_restores_are_isolated(self):
        scenario = run_scenario()
        wires = scenario.wires
        expected_snapshot_memory = scenario.snapshot_copy

        first = scenario.snapshot.restore(tracer=None)
        first_rows, first_memories = run_cycles(first, POST_VALUES, wires, True)

        self.assertEqual(first_rows, scenario.post_rows)
        self.assertEqual(first_memories, scenario.post_memories)
        self.assertEqual(scenario.snapshot.memory_value_map(), expected_snapshot_memory)

        second = scenario.snapshot.restore(tracer=None)
        second_rows, second_memories = run_cycles(second, POST_VALUES, wires, True)

        self.assertEqual(second_rows, scenario.post_rows)
        self.assertEqual(second_memories, scenario.post_memories)
        self.assertIsNot(
            second.inspect_mem(wires.record_mem),
            scenario.snapshot.memory_values[wires.record_mem],
        )

    def test_displayed_register_handoff_is_the_off_by_one_behavior(self):
        scenario = run_scenario()
        wires = scenario.wires
        naive = pyrtl.Simulation(
            register_value_map={
                wires.addr: scenario.snapshot.display_register_values[wires.addr]
            },
            memory_value_map=scenario.snapshot.memory_value_map(),
            tracer=None,
        )

        naive_rows, _ = run_cycles(naive, POST_VALUES[:1], wires)
        self.assertEqual(naive_rows[0][0], 2)
        self.assertNotEqual(naive_rows[0], scenario.post_rows[0])

    def test_fast_simulation_can_restore_same_snapshot(self):
        scenario = run_scenario()
        wires = scenario.wires
        fast = scenario.snapshot.restore(pyrtl.FastSimulation, tracer=None)

        rows, memories = run_cycles(fast, POST_VALUES, wires, True)

        self.assertEqual(rows, scenario.post_rows)
        self.assertEqual(memories, scenario.post_memories)

    def test_fast_simulation_can_capture_edge_ready_snapshot(self):
        scenario = run_scenario()
        wires = scenario.wires
        fast = pyrtl.FastSimulation(
            memory_value_map=scenario.initial_memory,
            tracer=None,
        )

        pre_rows, pre_memories = run_cycles(fast, PRE_VALUES, wires, True)
        snapshot = fast.snapshot()

        self.assertEqual(pre_rows, scenario.pre_rows)
        self.assertEqual(pre_memories, scenario.pre_memories)
        self.assertEqual(snapshot.display_register_values[wires.addr], 2)
        self.assertEqual(snapshot.register_values[wires.addr], 3)

        resumed = snapshot.restore(tracer=None)
        rows, memories = run_cycles(resumed, POST_VALUES, wires, True)

        self.assertEqual(rows, scenario.post_rows)
        self.assertEqual(memories, scenario.post_memories)


@unittest.skipIf(
    shutil.which("iverilog") is None or shutil.which("vvp") is None,
    "Icarus Verilog is required for the RTL ordering check",
)
class RtlCheckpointOrderTests(unittest.TestCase):
    def test_generated_rtl_full_and_resume_visible_order(self):
        scenario = run_scenario()
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            rtl_path = directory / "checkpoint_controller.v"
            tb_path = directory / "checkpoint_tb.v"

            with rtl_path.open("w", encoding="utf-8") as destination:
                pyrtl.output_to_verilog(
                    destination,
                    add_reset=False,
                    module_name="checkpoint_controller",
                    block=scenario.full.block,
                )
            tb_path.write_text(build_rtl_testbench(scenario), encoding="utf-8")

            simulation_result = run_icarus_check(
                directory, rtl_path, tb_path
            )
            self.assertEqual(
                simulation_result.returncode,
                0,
                simulation_result.stdout + simulation_result.stderr,
            )

        stdout = simulation_result.stdout
        full_rows = {}
        resume_rows = {}
        full_memories = {}
        resume_memories = {}
        for line in stdout.splitlines():
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "FULLROW":
                cycle = int(parts[1])
                full_rows[cycle] = tuple(map(int, parts[2:7]))
            elif parts[0] == "RESROW":
                cycle = int(parts[1])
                resume_rows[cycle] = tuple(map(int, parts[2:7]))
            elif parts[0] == "MEMROW" and parts[1] == "full":
                cycle = int(parts[2])
                full_memories[cycle] = tuple(map(int, parts[3:15]))
            elif parts[0] == "MEMROW" and parts[1] == "resume":
                cycle = int(parts[2])
                resume_memories[cycle] = tuple(map(int, parts[3:15]))

        self.assertIn("RTL_CHECK_DONE", stdout)
        self.assertEqual(
            [full_rows[cycle] for cycle in range(len(ALL_VALUES))],
            scenario.full_rows,
        )
        self.assertEqual(
            [resume_rows[cycle] for cycle in range(len(POST_VALUES))],
            scenario.post_rows,
        )
        self.assertEqual(
            [full_memories[cycle] for cycle in range(len(ALL_VALUES))],
            scenario.full_memories,
        )
        self.assertEqual(
            [resume_memories[cycle] for cycle in range(len(POST_VALUES))],
            scenario.post_memories,
        )


if __name__ == "__main__":
    unittest.main()

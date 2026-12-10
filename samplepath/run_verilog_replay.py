"""Replay the generated Verilog with yosys' built-in simulator.

Flow:
  1. regenerate samplepath/samplepath.v from the Migen source,
  2. emit the stimulus wrapper from the shared scenarios,
  3. run ``yosys ... proc; sim -zinit -clock sys_clk`` to produce a VCD,
  4. parse the VCD and compare each scenario against the golden model,
     including every named checkpoint.

No external C++ toolchain is needed, which keeps the replay working inside
sandboxes where native compiler drivers cannot spawn their sub-programs.
"""

import os
import subprocess
import sys

from .gen_verilog import build as build_verilog
from .gen_verilog_tb import emit as emit_tb, build_layout, RESET_CYCLES
from .scenarios import build_scenarios, golden_model
from .vcd_trace import parse_vcd

HERE = os.path.dirname(os.path.abspath(__file__))

GOLDEN_TO_PORT = {
    "out_valid": "out_valid",
    "out_data": "out_data",
    "out_tag": "out_tag",
    "alarm": "alarm",
    "alarm_count": "alarm_count",
    "s1_valid": "stage1_valid",
    "s1_data": "stage1_data",
    "s1_tag": "stage1_tag",
}


def _sample_at_edges(identifiers, timeline):
    """Return per-rising-edge signal values keyed by VCD signal name."""
    clk = next(ident for ident, meta in identifiers.items()
               if meta["name"] == "sys_clk")
    edge_states = []
    prev_clk = 0
    for _, state in timeline:
        clk_value = state.get(clk, prev_clk)
        if clk_value == 1 and prev_clk == 0:
            edge_states.append(dict(state))
        prev_clk = clk_value
    return edge_states


def main():
    build_verilog()
    tb_path = os.path.join(HERE, "samplepath_tb.v")
    with open(tb_path, "w", newline="\n") as f:
        f.write(emit_tb())

    words, layout = build_layout()
    total = len(words)
    vcd_path = os.path.join(HERE, "replay.vcd")
    sim_cycles = total + 2

    rtl = os.path.join(HERE, "samplepath.v")
    script = (
        "read_verilog {rtl}; "
        "read_verilog {tb}; "
        "hierarchy -top samplepath_tb; "
        "proc; "
        "sim -a -zinit -clock sys_clk -n {n} -vcd {vcd}"
    ).format(rtl=rtl, tb=tb_path, n=sim_cycles, vcd=vcd_path)

    env = dict(os.environ)
    tmp = os.path.join(HERE, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env["TMP"] = env["TEMP"] = env["TMPDIR"] = tmp
    print("+ yosys sim (%d clock cycles)" % sim_cycles)
    subprocess.run(["yosys", "-q", "-p", script], env=env, check=True)

    identifiers, timeline = parse_vcd(vcd_path)
    edges = _sample_at_edges(identifiers, timeline)

    def read(edge_index, port):
        ident = next(ident for ident, meta in identifiers.items()
                     if meta["name"] == port)
        # Walk back to the most recent assignment of this identifier.
        for state in reversed(edges[:edge_index + 1]):
            if ident in state:
                return state[ident]
        return 0

    failures = []
    checkpoint_results = []
    scenarios = build_scenarios()
    for scenario, info in zip(scenarios, layout):
        name, vectors, checkpoints = scenario[0], scenario[1], scenario[2]
        trace = golden_model(vectors)
        # Data vector N is applied at edge data_start+N; its registered
        # response is observable at the following edge.
        first_response_edge = info["data_start"] + 1
        for local_cycle, want in enumerate(trace):
            edge_index = first_response_edge + local_cycle
            if edge_index >= len(edges):
                failures.append("%s: edge %d beyond VCD"
                                % (name, edge_index))
                continue
            for golden_sig, port in GOLDEN_TO_PORT.items():
                got = read(edge_index, port)
                expected = want[golden_sig]
                if got != expected:
                    failures.append(
                        "%s[%d] %s: got %s want %d"
                        % (name, local_cycle, port, got, expected))
        for cp_cycle, cp_sig, cp_value in checkpoints:
            edge_index = first_response_edge + cp_cycle
            got = read(edge_index, GOLDEN_TO_PORT[cp_sig])
            ok = got == cp_value
            checkpoint_results.append(
                (name, cp_sig, cp_cycle, got, cp_value, ok))
            if not ok:
                failures.append(
                    "CHECKPOINT %s.%s@%d: got %s want %d"
                    % (name, cp_sig, cp_cycle, got, cp_value))

    for name, sig, cycle, got, want, ok in checkpoint_results:
        status = "OK" if ok else "FAIL"
        print("CHECKPOINT %-4s %s.%s@%d = %s (want %d)"
              % (status, name, sig, cycle, got, want))

    if failures:
        print("\n".join(failures))
        print("VERILOG REPLAY FAILED: %d mismatch(es)" % len(failures))
        return 1
    print("VERILOG REPLAY PASSED: %d scenarios, %d checkpoints"
          % (len(scenarios), len(checkpoint_results)))
    return 0


if __name__ == "__main__":
    sys.exit(main())

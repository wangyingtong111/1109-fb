"""Bit-accurate RTL verification for pyxhdl.float_order.

Run with the OSS CAD Suite binaries on PATH (or let the script use the
bundled batch toolchain path on this machine).  It generates Verilog from the
PyXHDL entities, synthesizes with Yosys/slang, simulates with Icarus and
compares every displayed packet against an independent bitmap reference.
"""

import argparse
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / 'tests'
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(TESTS))

import pyxhdl as X  # noqa: E402
from test_utils import generate_code  # noqa: E402
from pyxhdl.float_order import (  # noqa: E402
    FloatOrderPicker,
    FloatOrderModePicker,
    FloatOrderHeld,
    FloatPickFilter,
)

CAD_BIN = Path(
    os.environ.get(
        'GSB_CAD_BIN',
        r'F:\GSB\batches\lowlevel-formal-20261209\tools\cad\oss-cad-suite\bin',
    )
)

SAMPLE_RE = re.compile(
    r'^SAMPLE\s+([0-9a-fA-F]+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+'
    r'([01])\s+([01])\s+([01])\s*$'
)


def tool_path(name):
    found = shutil.which(name)
    if found:
        return found
    candidate = CAD_BIN / (name + ('.EXE' if os.name == 'nt' else ''))
    return str(candidate) if candidate.exists() else name


def run_command(argv, cwd, env, timeout=90):
    process = subprocess.run(
        [str(arg) for arg in argv],
        cwd=str(cwd),
        env=env,
        text=True,
        encoding='utf-8',
        errors='replace',
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
    )
    if process.returncode != 0:
        raise RuntimeError(
            f"Command failed ({process.returncode}): {' '.join(map(str, argv))}\n"
            f"{process.stdout[-6000:]}"
        )
    return process.stdout


def tool_environment():
    env = os.environ.copy()
    if CAD_BIN.exists():
        env['PATH'] = str(CAD_BIN) + os.pathsep + env.get('PATH', '')
    env.setdefault('PYTHONUTF8', '1')
    return env


def classify(value, width):
    exp_width = 5 if width == 16 else 8
    mant_width = width - 1 - exp_width
    exp_mask = ((1 << exp_width) - 1) << mant_width
    mant_mask = (1 << mant_width) - 1

    exponent = value & exp_mask
    mantissa = value & mant_mask
    all_exp = exp_mask
    if exponent == all_exp:
        return 4 if mantissa else 3
    if exponent == 0:
        return 1 if mantissa == 0 else 2
    return 0


def order_key(value, width):
    lower_mask = (1 << (width - 1)) - 1
    magnitude = value & lower_mask
    if (value >> (width - 1)) & 1:
        return (~magnitude) & lower_mask
    return (1 << (width - 1)) | magnitude


def reference_packet(a, b, width, keep=False, zero_rule='signed', mode_keep=None):
    """Independent model matching the generated hardware packet encoding."""

    if mode_keep is not None:
        keep = bool(mode_keep)

    a_kind = classify(a, width)
    b_kind = classify(b, width)
    a_nan = a_kind == 4
    b_nan = b_kind == 4
    any_nan = a_nan or b_nan
    both_nan = a_nan and b_nan

    ka = order_key(a, width)
    kb = order_key(b, width)
    a_greater = ka > kb
    b_greater = ka < kb
    equal = ka == kb
    tie_select_a = equal

    if zero_rule == 'ieee_equal':
        a_zero = a_kind == 1
        b_zero = b_kind == 1
        zero_pair = a_zero and b_zero
        a_greater = a_greater and not zero_pair
        b_greater = b_greater and not zero_pair
        equal = equal or zero_pair
        a_positive_zero = a_zero and ((a >> (width - 1)) & 1 == 0)
        b_positive_zero = b_zero and ((b >> (width - 1)) & 1 == 0)
        zero_tie_a = a_positive_zero or not b_positive_zero
        tie_select_a = equal and (not zero_pair or zero_tie_a)

    if a_greater:
        ordered_pick, ordered_source_b = a, 0
    elif b_greater:
        ordered_pick, ordered_source_b = b, 1
    else:
        ordered_pick = a if tie_select_a else b
        ordered_source_b = 0 if tie_select_a else 1

    only_a_nan = a_nan and not b_nan
    only_b_nan = b_nan and not a_nan

    if both_nan:
        filtered_pick, filtered_source_b, filtered_valid = 0, 0, False
    elif only_a_nan:
        filtered_pick, filtered_source_b, filtered_valid = b, 1, True
    elif only_b_nan:
        filtered_pick, filtered_source_b, filtered_valid = a, 0, True
    else:
        filtered_pick = ordered_pick
        filtered_source_b = ordered_source_b
        filtered_valid = True

    keep_select_a = a_nan and (not b_nan or a >= b)
    keep_pick = a if keep_select_a else b
    keep_source_b = 0 if keep_select_a else 1

    if keep:
        if any_nan:
            pick = keep_pick
            source_b = keep_source_b
            valid = False
            exception = True
        else:
            pick = ordered_pick
            source_b = ordered_source_b
            valid = True
            exception = False
    else:
        pick = filtered_pick
        source_b = filtered_source_b
        valid = filtered_valid
        exception = False

    if exception:
        pick_kind = 4
    elif valid:
        pick_kind = b_kind if source_b else a_kind
    else:
        pick_kind = 1

    if any_nan:
        status = 3
    elif a_greater:
        status = 0
    elif b_greater:
        status = 1
    else:
        status = 2

    return (pick, status, a_kind, b_kind, pick_kind,
            int(valid), int(exception), source_b)


def curated_pairs(width):
    if width == 16:
        codes = [
            0x0000, 0x8000, 0x0001, 0x03FF, 0x0400, 0x3800, 0x3C00,
            0x7BFF, 0x7C00, 0xFC00, 0x7C01, 0x7E00, 0x7E01, 0x7FFF,
            0xFFC0,
        ]
        required = [
            (0x0000, 0x8000), (0x8000, 0x0000),
            (0x3C00, 0x7E00), (0x7E00, 0x3C00),
            (0x7E00, 0x7E01), (0x3800, 0x3C00),
            (0x0001, 0x0000), (0x0000, 0x0001),
            (0x03FF, 0x0400), (0xFC00, 0x7C00),
        ]
    else:
        codes = [
            0x00000000, 0x80000000, 0x00000001, 0x007FFFFF, 0x00800000,
            0x3F000000, 0x3F800000, 0x7F7FFFFF, 0x7F800000, 0xFF800000,
            0x7F800001, 0x7FC00000, 0x7FFFFFFF, 0xFFC00000,
        ]
        required = [
            (0x00000000, 0x80000000), (0x80000000, 0x00000000),
            (0x3F800000, 0x7FC00000), (0x7FC00000, 0x3F800000),
            (0x7FC00000, 0x7F800001), (0x3F000000, 0x3F800000),
            (0x00000001, 0x00000000), (0x00000000, 0x00000001),
            (0x007FFFFF, 0x00800000), (0xFF800000, 0x7F800000),
        ]

    pairs = list(required)
    for left in codes:
        for right in codes:
            pairs.append((left, right))

    rng = random.Random(76171 + width)
    pairs.extend((rng.getrandbits(width), rng.getrandbits(width))
                 for _ in range(1200))
    return pairs


def write_combinational_bench(path, width, rows, runtime_mode=False):
    mode_decl = 'reg KEEP = 0;\n' if runtime_mode else ''
    mode_port = ', .KEEP(KEEP)' if runtime_mode else ''
    if runtime_mode:
        task_args = (f'input [{width - 1}:0] a, input [{width - 1}:0] b, '
                     'input keep')
        dut_name = 'FloatOrderModePicker'
    else:
        task_args = f'input [{width - 1}:0] a, b'
        dut_name = 'FloatOrderPicker'
    mode_assign = 'KEEP = keep;\n      ' if runtime_mode else ''

    calls = []
    for row in rows:
        if runtime_mode:
            left, right, keep = row
            calls.append(f'    row({width}\'h{left:0{width // 4}x}, '
                         f'{width}\'h{right:0{width // 4}x}, 1\'b{int(keep)});')
        else:
            left, right = row
            calls.append(f'    row({width}\'h{left:0{width // 4}x}, '
                         f'{width}\'h{right:0{width // 4}x});')
    calls_text = '\n'.join(calls)

    bench = f"""`timescale 1ns / 1ps
module bench;
  reg [{width - 1}:0] A = 0;
  reg [{width - 1}:0] B = 0;
  {mode_decl}
  wire [{width - 1}:0] PICK;
  wire [2:0] STATUS, A_KIND, B_KIND, PICK_KIND;
  wire VALID, EXCEPTION, SOURCE_B;

  {dut_name} dut(
    .A(A), .B(B), .PICK(PICK), .STATUS(STATUS), .A_KIND(A_KIND),
    .B_KIND(B_KIND), .PICK_KIND(PICK_KIND), .VALID(VALID),
    .EXCEPTION(EXCEPTION), .SOURCE_B(SOURCE_B){mode_port});

  task row({task_args});
    begin
      {mode_assign}A = a;
      B = b;
      #2;
      $display("SAMPLE %h %0d %0d %0d %0d %b %b %b",
               PICK, STATUS, A_KIND, B_KIND, PICK_KIND,
               VALID, EXCEPTION, SOURCE_B);
    end
  endtask

  initial begin
{calls_text}
    $finish;
  end
endmodule
"""
    path.write_text(bench, encoding='utf-8')


def synth_design(workdir, design_name, top, env):
    recipe = (
        f"read_slang --top {top} {design_name}; "
        "opt; select -assert-none t:$dlatch t:$adlatch; "
        f"write_verilog -noattr {design_name.replace('.sv', '_flat.v')}; stat"
    )
    log = run_command(
        [tool_path('yosys'), '-Q', '-T', '-m', 'slang', '-p', recipe],
        workdir, env, timeout=120,
    )
    (workdir / 'yosys.log').write_text(log, encoding='utf-8')
    cells = {name: int(count) for count, name in
             re.findall(r'^\s*(\d+)\s+\$([A-Za-z_]+)', log, re.M)}
    forbidden = [name for name in ('mul', 'div', 'mem', 'dff', 'dlatch', 'adlatch')
                 if name in cells]
    if forbidden:
        raise RuntimeError(f"Unexpected heavy/state cells in {design_name}: {forbidden}")
    return cells


def simulate_combinational(case_dir, width, rows, expected_rows, env, runtime_mode=False):
    bench_path = case_dir / 'bench.sv'
    write_combinational_bench(bench_path, width, rows, runtime_mode)
    flat = case_dir / ('design_flat.v')
    compile_log = run_command(
        [tool_path('iverilog'), '-g2012', '-s', 'bench', '-o', 'trace.vvp',
         str(flat), str(bench_path)],
        case_dir, env, timeout=120,
    )
    (case_dir / 'iverilog.log').write_text(compile_log, encoding='utf-8')
    sim_log = run_command([tool_path('vvp'), 'trace.vvp'], case_dir, env, timeout=120)
    (case_dir / 'vvp.log').write_text(sim_log, encoding='utf-8')

    actual = []
    for line in sim_log.splitlines():
        match = SAMPLE_RE.match(line.strip())
        if match:
            actual.append(tuple(
                int(match.group(1), 16) if index == 0 else int(value)
                for index, value in enumerate(match.groups())
            ))

    if len(actual) != len(expected_rows):
        raise AssertionError(
            f"{case_dir.name}: got {len(actual)} samples, expected {len(expected_rows)}\n"
            f"{sim_log[-4000:]}"
        )

    for index, (got, expected) in enumerate(zip(actual, expected_rows)):
        if got != expected:
            raise AssertionError(
                f"{case_dir.name}: vector {index} mismatch\n"
                f"  inputs={rows[index]}\n"
                f"  expected={expected[0]:0{width // 4}x} {expected[1:]}\n"
                f"  actual  ={got[0]:0{width // 4}x} {got[1:]}"
            )
    return len(actual)


def generate_picker_case(case_dir, width, keep, zero_rule, env):
    case_dir.mkdir(parents=True, exist_ok=True)
    inputs = {
        'A': X.mkwire(X.Float(width)),
        'B': X.mkwire(X.Float(width)),
        'PICK': X.mkreg(X.Float(width)),
        'STATUS': X.mkreg(X.Bits(3)),
        'A_KIND': X.mkreg(X.Bits(3)),
        'B_KIND': X.mkreg(X.Bits(3)),
        'PICK_KIND': X.mkreg(X.Bits(3)),
        'VALID': X.mkreg(X.BIT),
        'EXCEPTION': X.mkreg(X.BIT),
        'SOURCE_B': X.mkreg(X.BIT),
        'keep_exceptions': keep,
        'zero_rule': zero_rule,
    }
    code = '\n'.join(generate_code(FloatOrderPicker, inputs, 'verilog')) + '\n'
    design = case_dir / 'design.sv'
    design.write_text(code, encoding='utf-8')
    cells = synth_design(case_dir, 'design.sv', 'FloatOrderPicker', env)

    pairs = curated_pairs(width)
    expected = [reference_packet(a, b, width, keep=keep, zero_rule=zero_rule)
                for a, b in pairs]
    count = simulate_combinational(case_dir, width, pairs, expected, env)
    return count, cells


def generate_mode_case(case_dir, width, env):
    case_dir.mkdir(parents=True, exist_ok=True)
    inputs = {
        'KEEP': X.mkwire(X.BIT),
        'A': X.mkwire(X.Float(width)),
        'B': X.mkwire(X.Float(width)),
        'PICK': X.mkreg(X.Float(width)),
        'STATUS': X.mkreg(X.Bits(3)),
        'A_KIND': X.mkreg(X.Bits(3)),
        'B_KIND': X.mkreg(X.Bits(3)),
        'PICK_KIND': X.mkreg(X.Bits(3)),
        'VALID': X.mkreg(X.BIT),
        'EXCEPTION': X.mkreg(X.BIT),
        'SOURCE_B': X.mkreg(X.BIT),
        'zero_rule': 'signed',
    }
    code = '\n'.join(generate_code(FloatOrderModePicker, inputs, 'verilog')) + '\n'
    (case_dir / 'design.sv').write_text(code, encoding='utf-8')
    cells = synth_design(case_dir, 'design.sv', 'FloatOrderModePicker', env)

    pairs = curated_pairs(width)
    rows = []
    expected = []
    rng = random.Random(76171 + width + 1000)
    for index, (a, b) in enumerate(pairs):
        keep = index % 2 if index < 100 else rng.randrange(2)
        rows.append((a, b, keep))
        expected.append(reference_packet(a, b, width, mode_keep=keep))
    count = simulate_combinational(case_dir, width, rows, expected, env,
                                    runtime_mode=True)
    return count, cells


HELD_BENCH = r'''`timescale 1ns / 1ps
module bench;
  reg CLK = 0;
  reg RESET = 1;
  reg ACCEPT = 0;
  reg READY = 0;
  reg KEEP = 1;
  reg [15:0] A = 16'h7e00;
  reg [15:0] B = 16'h3c00;
  wire [15:0] PICK;
  wire [2:0] STATUS, A_KIND, B_KIND, PICK_KIND;
  wire VALID, EXCEPTION, SOURCE_B, OUT_VALID;

  always #5 CLK = ~CLK;

  FloatOrderHeld dut(
    .CLK(CLK), .RESET(RESET), .ACCEPT(ACCEPT), .READY(READY), .KEEP(KEEP),
    .A(A), .B(B), .PICK(PICK), .STATUS(STATUS), .A_KIND(A_KIND),
    .B_KIND(B_KIND), .PICK_KIND(PICK_KIND), .VALID(VALID),
    .EXCEPTION(EXCEPTION), .SOURCE_B(SOURCE_B), .OUT_VALID(OUT_VALID));

  initial begin
    @(posedge CLK);
    @(posedge CLK);
    #1 RESET = 0;
    @(negedge CLK);
    ACCEPT = 1;
    @(posedge CLK);
    @(negedge CLK);
    ACCEPT = 0;
    $display("HOLD1 %h %0d %0d %0d %0d %b %b %b %b",
             PICK, STATUS, A_KIND, B_KIND, PICK_KIND,
             VALID, EXCEPTION, SOURCE_B, OUT_VALID);

    KEEP = 0;
    A = 16'h0000;
    B = 16'h8000;
    #2;
    $display("HOLD2 %h %0d %0d %0d %0d %b %b %b %b",
             PICK, STATUS, A_KIND, B_KIND, PICK_KIND,
             VALID, EXCEPTION, SOURCE_B, OUT_VALID);

    @(posedge CLK);
    #2;
    $display("HOLD3 %h %0d %0d %0d %0d %b %b %b %b",
             PICK, STATUS, A_KIND, B_KIND, PICK_KIND,
             VALID, EXCEPTION, SOURCE_B, OUT_VALID);

    READY = 1;
    @(posedge CLK);
    #2;
    $display("CONSUMED %b %h", OUT_VALID, PICK);

    READY = 0;
    @(negedge CLK);
    ACCEPT = 1;
    @(posedge CLK);
    @(negedge CLK);
    ACCEPT = 0;
    $display("NEW %h %0d %0d %0d %0d %b %b %b %b",
             PICK, STATUS, A_KIND, B_KIND, PICK_KIND,
             VALID, EXCEPTION, SOURCE_B, OUT_VALID);
    $finish;
  end
endmodule
'''


def verify_held(case_dir, env):
    case_dir.mkdir(parents=True, exist_ok=True)
    inputs = {
        'CLK': X.mkwire(X.BIT),
        'RESET': X.mkwire(X.BIT),
        'ACCEPT': X.mkwire(X.BIT),
        'READY': X.mkwire(X.BIT),
        'KEEP': X.mkwire(X.BIT),
        'A': X.mkwire(X.Float(16)),
        'B': X.mkwire(X.Float(16)),
        'PICK': X.mkreg(X.Float(16)),
        'STATUS': X.mkreg(X.Bits(3)),
        'A_KIND': X.mkreg(X.Bits(3)),
        'B_KIND': X.mkreg(X.Bits(3)),
        'PICK_KIND': X.mkreg(X.Bits(3)),
        'VALID': X.mkreg(X.BIT),
        'EXCEPTION': X.mkreg(X.BIT),
        'SOURCE_B': X.mkreg(X.BIT),
        'OUT_VALID': X.mkreg(X.BIT),
        'zero_rule': 'signed',
    }
    code = '\n'.join(generate_code(FloatOrderHeld, inputs, 'verilog')) + '\n'
    design = case_dir / 'design.sv'
    design.write_text(code, encoding='utf-8')
    cells = synth_design(case_dir, 'design.sv', 'FloatOrderHeld', env)
    bench = case_dir / 'bench.sv'
    bench.write_text(HELD_BENCH, encoding='utf-8')
    run_command([tool_path('iverilog'), '-g2012', '-s', 'bench',
                 '-o', 'held.vvp', 'design_flat.v', 'bench.sv'],
                case_dir, env, timeout=120)
    log = run_command([tool_path('vvp'), 'held.vvp'], case_dir, env, timeout=120)
    (case_dir / 'vvp.log').write_text(log, encoding='utf-8')
    lines = {line.split()[0]: line for line in log.splitlines()
             if line.startswith(('HOLD1 ', 'HOLD2 ', 'HOLD3 ', 'CONSUMED ', 'NEW '))}

    old = reference_packet(0x7E00, 0x3C00, 16, keep=True)
    old_text = ' '.join([f'{old[0]:04x}', *map(str, old[1:]), '1'])
    for label in ('HOLD1', 'HOLD2', 'HOLD3'):
        if label not in lines or lines[label].removeprefix(label + ' ').strip() != old_text:
            raise AssertionError(f'Held packet changed for {label}:\n{log[-4000:]}')

    consumed = re.search(r'^CONSUMED\s+([01])\s+([0-9a-fA-F]{4})$',
                         log, re.M)
    if not consumed or consumed.group(1) != '0' or consumed.group(2).lower() != '7e00':
        raise AssertionError(f'Consumer handshake failed:\n{log[-4000:]}')

    new = reference_packet(0x0000, 0x8000, 16, keep=False)
    new_text = ' '.join([f'{new[0]:04x}', *map(str, new[1:]), '1'])
    if 'NEW' not in lines or lines['NEW'].removeprefix('NEW ').strip() != new_text:
        raise AssertionError(f'New captured packet mismatch:\n{log[-4000:]}')
    return cells, lines


def verify_compat_probe(case_dir, env):
    """Run the original float-order probe vectors on the minimal port entity."""

    case_dir.mkdir(parents=True, exist_ok=True)
    vectors = [
        (0x0000, 0x8000), (0x8000, 0x0000),
        (0x3C00, 0x7E00), (0x7E00, 0x3C00),
        (0x7E00, 0x7E01), (0x3800, 0x3C00),
    ]
    inputs = {
        'A': X.mkwire(X.Float(16)),
        'B': X.mkwire(X.Float(16)),
        'PICK': X.mkreg(X.Float(16)),
        'DEFINED': X.mkreg(X.BIT),
        'zero_rule': 'signed',
    }
    code = '\n'.join(generate_code(FloatPickFilter, inputs, 'verilog')) + '\n'
    (case_dir / 'design.sv').write_text(code, encoding='utf-8')
    cells = synth_design(case_dir, 'design.sv', 'FloatPickFilter', env)

    calls = '\n'.join(
        f"    row(16'h{left:04x}, 16'h{right:04x});"
        for left, right in vectors
    )
    bench = f"""`timescale 1ns / 1ps
module bench;
  reg [15:0] A = 0;
  reg [15:0] B = 0;
  wire [15:0] PICK;
  wire DEFINED;

  FloatPickFilter dut(.A(A), .B(B), .PICK(PICK), .DEFINED(DEFINED));

  task row(input [15:0] a, input [15:0] b);
    begin
      A = a;
      B = b;
      #2;
      $display("SAMPLE %h %b", PICK, DEFINED);
    end
  endtask

  initial begin
{calls}
    $finish;
  end
endmodule
"""
    (case_dir / 'bench.sv').write_text(bench, encoding='utf-8')
    run_command([tool_path('iverilog'), '-g2012', '-s', 'bench',
                 '-o', 'trace.vvp', 'design_flat.v', 'bench.sv'],
                case_dir, env, timeout=120)
    log = run_command([tool_path('vvp'), 'trace.vvp'], case_dir, env, timeout=120)
    (case_dir / 'vvp.log').write_text(log, encoding='utf-8')

    actual = []
    for line in log.splitlines():
        match = re.match(r'^SAMPLE\s+([0-9a-fA-F]{4})\s+([01])\s*$',
                         line.strip())
        if match:
            actual.append((int(match.group(1), 16), int(match.group(2))))

    expected = [
        (reference_packet(left, right, 16, keep=False, zero_rule='signed')[0],
         reference_packet(left, right, 16, keep=False, zero_rule='signed')[5])
        for left, right in vectors
    ]
    if actual != expected:
        raise AssertionError(f"Compatibility probe mismatch:\n{log[-4000:]}")
    return len(vectors), cells


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--workdir', default=str(ROOT / '.float_order_check'))
    parser.add_argument('--keep-work', action='store_true')
    args = parser.parse_args()

    workdir = Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    env = tool_environment()
    summary = {}

    cases = [
        ('picker16_filter', 16, False, 'signed', generate_picker_case),
        ('picker16_keep', 16, True, 'signed', generate_picker_case),
        ('picker16_ieee_zero', 16, False, 'ieee_equal', generate_picker_case),
        ('picker16_keep_ieee_zero', 16, True, 'ieee_equal', generate_picker_case),
        ('picker32_filter', 32, False, 'signed', generate_picker_case),
        ('picker32_keep', 32, True, 'signed', generate_picker_case),
        ('picker32_ieee_zero', 32, False, 'ieee_equal', generate_picker_case),
        ('picker32_keep_ieee_zero', 32, True, 'ieee_equal', generate_picker_case),
    ]

    for name, width, keep, zero_rule, function in cases:
        count, cells = function(workdir / name, width, keep, zero_rule, env)
        summary[name] = {'vectors': count, 'cells': cells}
        print(f"PASS {name}: {count} vectors; cells={cells}")

    count, cells = generate_mode_case(workdir / 'mode16', 16, env)
    summary['mode16_runtime'] = {'vectors': count, 'cells': cells}
    print(f"PASS mode16_runtime: {count} vectors; cells={cells}")

    cells, held_lines = verify_held(workdir / 'held16', env)
    summary['held16'] = {'cells': cells, 'observations': sorted(held_lines)}
    print(f"PASS held16_retention: {len(held_lines)} observed packets; cells={cells}")

    count, cells = verify_compat_probe(workdir / 'compat16', env)
    summary['compat16_filter'] = {'vectors': count, 'cells': cells}
    print(f"PASS compat16_filter: {count} historical probe vectors; cells={cells}")

    print('\nFLOAT_ORDER_VERIFICATION_OK')
    print(summary)
    if not args.keep_work:
        print(f'Artifacts retained at {workdir} (pass --workdir to choose another)')


if __name__ == '__main__':
    main()

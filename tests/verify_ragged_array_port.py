import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import pyxhdl as X
import test_utils as tu


CAD_BIN = Path(
    os.environ.get(
        "GSB_CAD_BIN",
        r"F:\GSB\batches\lowlevel-formal-20261209\tools\cad\oss-cad-suite\bin",
    )
)

STATUSES = {
    "OK": 0,
    "BAD_ROW": 1,
    "BAD_COLUMN": 2,
    "EMPTY_ROW": 3,
    "BAD_LAYOUT": 4,
}


def load_implementation():
    path = ROOT / "examples" / "utils" / "ragged_array_port.py"
    spec = importlib.util.spec_from_file_location("ragged_array_port", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["ragged_array_port"] = module
    spec.loader.exec_module(module)
    return module


IMPL = load_implementation()


def base_config(name, rows, cols, data_width, row_width, col_width, length_width,
                layout_width=1, tag_width=4, depth=4):
    return {
        "name": name,
        "ROWS": rows,
        "COLS": cols,
        "DATA_WIDTH": data_width,
        "ROW_WIDTH": row_width,
        "COL_WIDTH": col_width,
        "LEN_WIDTH": length_width,
        "LAYOUT_WIDTH": layout_width,
        "TAG_WIDTH": tag_width,
        "STATUS_WIDTH": 3,
        "QUEUE_DEPTH": depth,
        "COUNT_WIDTH": (depth + 1).bit_length(),
        "PTR_WIDTH": max(1, depth.bit_length() - 1 if depth & (depth - 1) == 0
                         else (depth - 1).bit_length()),
        "INVALID_DATA": 0,
    }


SMALL = base_config("small-2x3", 2, 3, 8, 2, 2, 3, layout_width=3, tag_width=8, depth=4)
WIDE = base_config("wide-4x8", 4, 8, 16, 3, 4, 4, layout_width=3, tag_width=8, depth=8)


def comb_fields(config):
    return {
        "TABLE": X.mkwire(X.mkarray(X.Uint(config["DATA_WIDTH"]), config["ROWS"], config["COLS"])),
        "ROW": X.mkwire(X.Uint(config["ROW_WIDTH"])),
        "COL": X.mkwire(X.Uint(config["COL_WIDTH"])),
        "ROW_LEN": X.mkwire(X.mkarray(X.Uint(config["LEN_WIDTH"]), config["ROWS"])),
        "LAYOUT_ID": X.mkwire(X.Uint(config["LAYOUT_WIDTH"])),
        "ITEM": X.mkreg(X.Uint(config["DATA_WIDTH"])),
        "VALID": X.mkreg(X.BIT),
        "STATUS": X.mkreg(X.Uint(config["STATUS_WIDTH"])),
        "DEC_ROW": X.mkreg(X.Uint(config["ROW_WIDTH"])),
        "DEC_COL": X.mkreg(X.Uint(config["COL_WIDTH"])),
        "DEC_LEN": X.mkreg(X.Uint(config["LEN_WIDTH"])),
        "DEC_LAYOUT": X.mkreg(X.Uint(config["LAYOUT_WIDTH"])),
        **config,
    }


def port_fields(config):
    return {
        "CLK": X.mkwire(X.BIT),
        "RST_N": X.mkwire(X.BIT),
        "REQ_VALID": X.mkwire(X.BIT),
        "REQ_READY": X.mkreg(X.BIT),
        "ROW": X.mkwire(X.Uint(config["ROW_WIDTH"])),
        "COL": X.mkwire(X.Uint(config["COL_WIDTH"])),
        "ROW_LEN": X.mkwire(X.mkarray(X.Uint(config["LEN_WIDTH"]), config["ROWS"])),
        "TABLE": X.mkwire(X.mkarray(X.Uint(config["DATA_WIDTH"]), config["ROWS"], config["COLS"])),
        "LAYOUT_ID": X.mkwire(X.Uint(config["LAYOUT_WIDTH"])),
        "TAG": X.mkwire(X.Uint(config["TAG_WIDTH"])),
        "RSP_VALID": X.mkreg(X.BIT),
        "RSP_READY": X.mkwire(X.BIT),
        "ITEM": X.mkreg(X.Uint(config["DATA_WIDTH"])),
        "VALID": X.mkreg(X.BIT),
        "STATUS": X.mkreg(X.Uint(config["STATUS_WIDTH"])),
        "RSP_ROW": X.mkreg(X.Uint(config["ROW_WIDTH"])),
        "RSP_COL": X.mkreg(X.Uint(config["COL_WIDTH"])),
        "RSP_LEN": X.mkreg(X.Uint(config["LEN_WIDTH"])),
        "RSP_LAYOUT": X.mkreg(X.Uint(config["LAYOUT_WIDTH"])),
        "RSP_TAG": X.mkreg(X.Uint(config["TAG_WIDTH"])),
        **config,
    }


def table_value(config, row, col):
    if config["DATA_WIDTH"] == 8:
        return 0xA0 + row * 0x10 + col
    return 0xA000 + row * 0x100 + col


def burst_transactions(config, count=12):
    transactions = []
    for index in range(count):
        row = index % config["ROWS"]
        col = index % config["COLS"]
        layout = (index % 3) % config["LAYOUT_WIDTH"] if config["LAYOUT_WIDTH"] > 1 else 1
        transactions.append((
            row, col, layout, 100 + index,
            table_value(config, row, col), 1, STATUSES["OK"], config["COLS"],
        ))
    return transactions


def check_burst_log(log, expected):
    import re

    pattern = re.compile(
        r"BURST_RSP tag=(\d+) item=([0-9a-fA-F]+) valid=([01]) status=(\d+) "
        r"row=(\d+) col=(\d+) len=(\d+) layout=(\d+)"
    )
    observed = []
    for match in pattern.finditer(log):
        tag, item, valid, status, row, col, length, layout = match.groups()
        observed.append((
            int(tag), int(item, 16), int(valid), int(status),
            int(row), int(col), int(length), int(layout),
        ))
    if len(observed) != len(expected):
        raise AssertionError(f"burst count mismatch: observed {len(observed)}, expected {len(expected)}")
    for index, (actual, wanted) in enumerate(zip(observed, expected)):
        row, col, layout, tag, item, valid, status, length = wanted
        wanted_tuple = (tag, item, valid, status, row, col, length, layout)
        if actual != wanted_tuple:
            raise AssertionError(
                f"burst transaction {index} mismatch:\n"
                f"  observed={actual}\n  expected={wanted_tuple}"
            )


def emit_entity(entity, fields, build_dir, stem):
    hdl = "\n".join(tu.generate_code(entity, fields, "verilog")) + "\n"
    design = build_dir / f"{stem}_design.sv"
    top = build_dir / f"{stem}_top.sv"
    design.write_text(hdl, encoding="utf-8")
    marker = f"^module\\s+{entity.__name__}\\b"
    import re

    match = re.search(marker, hdl, re.M)
    if match is None:
        raise RuntimeError(f"module {entity.__name__} not found in generated RTL")
    top.write_text(hdl[match.start():], encoding="utf-8")
    return entity.__name__, design, top


def run_command(argv, cwd, env, timeout=40):
    executable = shutil.which(argv[0], path=env["PATH"]) or argv[0]
    proc = subprocess.run(
        [str(executable), *map(str, argv[1:])],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return proc.returncode, proc.stdout + proc.stderr


def tool_environment():
    env = os.environ.copy()
    paths = [str(CAD_BIN), str(CAD_BIN.parent / "lib")]
    env["PATH"] = os.pathsep.join(paths + [env.get("PATH", "")])
    env["PYTHONUTF8"] = "1"
    return env


def compile_simulate(top_file, bench_file, build_dir, top_name, env, synth_design=None):
    iverilog = CAD_BIN / "iverilog.exe"
    vvp = CAD_BIN / "vvp.exe"
    if not iverilog.exists():
        iverilog = Path(shutil.which("iverilog") or "iverilog")
        vvp = Path(shutil.which("vvp") or "vvp")

    if synth_design is not None:
        yosys = CAD_BIN / "yosys.exe"
        recipe = (
            f"read_slang --top {top_name} {synth_design.name}; opt; "
            "select -assert-none t:$dlatch t:$adlatch; "
            f"write_verilog -noattr {top_name}_flat.v; stat"
        )
        rc, log = run_command([yosys, "-Q", "-T", "-m", "slang", "-p", recipe],
                              build_dir, env, timeout=60)
        (build_dir / "yosys.log").write_text(log, encoding="utf-8")
        if rc != 0:
            raise AssertionError(f"Yosys synthesis failed:\n{log[-4000:]}")

    rc, log = run_command(
        [iverilog, "-g2012", "-Wall", "-s", "bench", "-o", "trace.vvp",
         top_file.name, bench_file.name],
        build_dir, env, timeout=40,
    )
    (build_dir / "iverilog.log").write_text(log, encoding="utf-8")
    if rc != 0:
        raise AssertionError(f"Icarus compilation failed:\n{log[-4000:]}")

    rc, log = run_command([vvp, "trace.vvp"], build_dir, env, timeout=40)
    (build_dir / "vvp.log").write_text(log, encoding="utf-8")
    if rc != 0 or "VERIFICATION_PASSED" not in log:
        raise AssertionError(f"Simulation failed rc={rc}:\n{log[-8000:]}")
    return log


def comb_bench(config):
    c = config
    width_hex = (c["DATA_WIDTH"] + 3) // 4
    table_inits = []
    for row in range(c["ROWS"]):
        for col in range(c["COLS"]):
            value = table_value(c, row, col)
            table_inits.append(
                f"    TABLE[{row}][{col}] = {c['DATA_WIDTH']}'h{value:0{width_hex}x};"
            )
    lines = [
        "module bench;",
        f"  logic [{c['DATA_WIDTH']-1}:0] TABLE [0:{c['ROWS']-1}][0:{c['COLS']-1}];",
        f"  logic [{c['ROW_WIDTH']-1}:0] ROW;",
        f"  logic [{c['COL_WIDTH']-1}:0] COL;",
        f"  logic [{c['LEN_WIDTH']-1}:0] ROW_LEN [0:{c['ROWS']-1}];",
        f"  logic [{c['LAYOUT_WIDTH']-1}:0] LAYOUT_ID;",
        f"  wire [{c['DATA_WIDTH']-1}:0] ITEM;",
        "  wire VALID;",
        f"  wire [{c['STATUS_WIDTH']-1}:0] STATUS;",
        f"  wire [{c['ROW_WIDTH']-1}:0] DEC_ROW;",
        f"  wire [{c['COL_WIDTH']-1}:0] DEC_COL;",
        f"  wire [{c['LEN_WIDTH']-1}:0] DEC_LEN;",
        f"  wire [{c['LAYOUT_WIDTH']-1}:0] DEC_LAYOUT;",
        f"  {IMPL.RaggedArrayLookup.__name__} dut (",
        "    .TABLE(TABLE), .ROW(ROW), .COL(COL), .ROW_LEN(ROW_LEN),",
        "    .LAYOUT_ID(LAYOUT_ID), .ITEM(ITEM), .VALID(VALID), .STATUS(STATUS),",
        "    .DEC_ROW(DEC_ROW), .DEC_COL(DEC_COL), .DEC_LEN(DEC_LEN),",
        "    .DEC_LAYOUT(DEC_LAYOUT));",
        "",
        "  integer failures = 0;",
        "  task automatic check(",
        f"    input [{c['DATA_WIDTH']-1}:0] exp_item,",
        "    input exp_valid,",
        f"    input [{c['STATUS_WIDTH']-1}:0] exp_status,",
        f"    input [{c['LEN_WIDTH']-1}:0] exp_len);",
        "  begin",
        "    #1;",
        "    if (ITEM !== exp_item || VALID !== exp_valid || STATUS !== exp_status || DEC_LEN !== exp_len ||",
        "        DEC_ROW !== ROW || DEC_COL !== COL || DEC_LAYOUT !== LAYOUT_ID) begin",
        "      failures = failures + 1;",
        "      $display(\"COMB_FAIL row=%0d col=%0d item=%h valid=%b status=%0d len=%0d | exp item=%h valid=%b status=%0d len=%0d\",",
        "               ROW, COL, ITEM, VALID, STATUS, DEC_LEN, exp_item, exp_valid, exp_status, exp_len);",
        "    end",
        "  end",
        "  endtask",
        "",
        "  initial begin",
        *table_inits,
        f"    LAYOUT_ID = {c['LAYOUT_WIDTH']}'d1;",
    ]
    for row in range(c["ROWS"]):
        lines.append(f"    ROW_LEN[{row}] = {c['COLS']};" )
    lines += [
        "    ROW = 0; COL = 1; check(" + f"{c['DATA_WIDTH']}'h{table_value(c,0,1):0{width_hex}x}, 1'b1, {STATUSES['OK']}, {c['COLS']});",
        f"    ROW = 0; COL = {c['COLS']}; check({c['DATA_WIDTH']}'h0, 1'b0, {STATUSES['BAD_COLUMN']}, {c['COLS']});",
        f"    ROW = {c['ROWS']-1}; COL = {c['COLS']-1}; check({c['DATA_WIDTH']}'h{table_value(c,c['ROWS']-1,c['COLS']-1):0{width_hex}x}, 1'b1, {STATUSES['OK']}, {c['COLS']});",
        f"    ROW = {c['ROWS']-1}; COL = {c['COLS']}; check({c['DATA_WIDTH']}'h0, 1'b0, {STATUSES['BAD_COLUMN']}, {c['COLS']});",
        f"    ROW = {c['ROWS']-1}; COL = 1; check({c['DATA_WIDTH']}'h{table_value(c,c['ROWS']-1,1):0{width_hex}x}, 1'b1, {STATUSES['OK']}, {c['COLS']});",
    ]
    if c["name"].startswith("small"):
        lines += [
        "    ROW_LEN[0] = 2; ROW = 0; COL = 2; check(8'h00, 1'b0, 2, 2);",
        "    ROW_LEN[0] = 3; ROW = 0; COL = 2; check(8'ha2, 1'b1, 0, 3);",
        "    ROW_LEN[1] = 0; ROW = 1; COL = 0; check(8'h00, 1'b0, 3, 0);",
        "    ROW_LEN[1] = 1; ROW = 1; COL = 0; check(8'hb0, 1'b1, 0, 1);",
        "    ROW = 2; COL = 0; check(8'h00, 1'b0, 1, 0);",
        "    ROW = 3; COL = 3; check(8'h00, 1'b0, 1, 0);",
        "    ROW_LEN[0] = 4; ROW = 0; COL = 0; check(8'h00, 1'b0, 4, 4);",
        ]
    else:
        lines += [
        "    ROW_LEN[2] = 4; ROW = 2; COL = 3; check(16'ha203, 1'b1, 0, 4);",
        "    ROW = 2; COL = 4; check(16'h0000, 1'b0, 2, 4);",
        "    ROW_LEN[2] = 8; ROW = 2; COL = 7; check(16'ha207, 1'b1, 0, 8);",
        "    ROW = 2; COL = 8; check(16'h0000, 1'b0, 2, 8);",
        "    ROW_LEN[3] = 0; ROW = 3; COL = 0; check(16'h0000, 1'b0, 3, 0);",
        "    ROW = 4; COL = 0; check(16'h0000, 1'b0, 1, 0);",
        ]
    lines += [
        "    if (failures == 0) $display(\"VERIFICATION_PASSED comb %0s\");",
        "    else begin $display(\"COMB_FAILURES=%0d\", failures); $fatal(1); end",
        "    $finish;",
        "  end",
        "endmodule",
    ]
    return "\n".join(lines) + "\n"


def port_bench(config):
    c = config
    w = c["DATA_WIDTH"]
    hx = (w + 3) // 4
    dep = c["QUEUE_DEPTH"]
    inits = []
    for row in range(c["ROWS"]):
        for col in range(c["COLS"]):
            value = table_value(c, row, col)
            inits.append(f"    TABLE[{row}][{col}] = {w}'h{value:0{hx}x};")
    defaults = {row: c["COLS"] for row in range(c["ROWS"])}
    if c["name"].startswith("small"):
        scenario = [
            (0, 1, 1, 1, 0xA1, 1, 0, 3),
            (0, 3, 1, 2, 0x00, 0, 2, 3),
            (1, 2, 1, 3, 0xB2, 1, 0, 3),
            (1, 3, 1, 4, 0x00, 0, 2, 3),
            (1, 1, 1, 5, 0xB1, 1, 0, 3),
        ]
        setup_lines = []
        dynamic_steps = [
            (["    ROW_LEN[0] = 2;"], (0, 2, 1, 20, 0x00, 0, 2, 2)),
            (["    ROW_LEN[0] = 3;"], (0, 2, 1, 21, 0xA2, 1, 0, 3)),
            (["    ROW_LEN[1] = 0;"], (1, 0, 1, 22, 0x00, 0, 3, 0)),
            (["    ROW_LEN[1] = 1;"], (1, 0, 1, 23, 0xB0, 1, 0, 1)),
        ]
        back_setup_lines = [
            "    ROW_LEN[0] = 2;",
            "    ROW_LEN[1] = 0;",
        ]
        backpressure = [
            (0, 2, 2, 10, 0x00, 0, 2, 2),
            (0, 1, 3, 11, 0xA1, 1, 0, 2),
            (1, 0, 2, 12, 0x00, 0, 3, 0),
            (0, 0, 3, 13, 0xA0, 1, 0, 2),
        ]
    else:
        scenario = [
            (2, 3, 1, 1, 0xA203, 1, 0, 4),
            (2, 4, 1, 2, 0x0000, 0, 2, 4),
            (3, 0, 2, 5, 0xA300, 1, 0, 8),
        ]
        setup_lines = [
            "    ROW_LEN[2] = 4;",
            "    ROW_LEN[3] = 8;",
        ]
        dynamic_steps = [
            (["    ROW_LEN[2] = 8;"], (2, 7, 2, 20, 0xA207, 1, 0, 8)),
            (["    ROW_LEN[2] = 4;"], (2, 4, 2, 21, 0x0000, 0, 2, 4)),
            (["    ROW_LEN[3] = 0;"], (3, 0, 2, 22, 0x0000, 0, 3, 0)),
            (["    ROW_LEN[3] = 1;"], (3, 0, 2, 23, 0xA300, 1, 0, 1)),
        ]
        back_setup_lines = [
            "    ROW_LEN[2] = 4;",
            "    ROW_LEN[3] = 0;",
        ]
        backpressure = [
            (2, 4, 3, 10, 0x0000, 0, 2, 4),
            (2, 3, 3, 11, 0xA203, 1, 0, 4),
            (3, 0, 4, 12, 0x0000, 0, 3, 0),
            (2, 2, 4, 13, 0xA202, 1, 0, 4),
        ]
    lines = [
        "module bench;",
        "  logic CLK = 0, RST_N = 0;",
        "  logic REQ_VALID = 0, REQ_READY;",
        f"  logic [{c['ROW_WIDTH']-1}:0] ROW = 0;",
        f"  logic [{c['COL_WIDTH']-1}:0] COL = 0;",
        f"  logic [{c['LEN_WIDTH']-1}:0] ROW_LEN [0:{c['ROWS']-1}];",
        f"  logic [{w-1}:0] TABLE [0:{c['ROWS']-1}][0:{c['COLS']-1}];",
        f"  logic [{c['LAYOUT_WIDTH']-1}:0] LAYOUT_ID = 0;",
        f"  logic [{c['TAG_WIDTH']-1}:0] TAG = 0;",
        "  wire RSP_VALID;",
        "  logic RSP_READY = 1;",
        f"  wire [{w-1}:0] ITEM;",
        "  wire VALID;",
        f"  wire [{c['STATUS_WIDTH']-1}:0] STATUS;",
        f"  wire [{c['ROW_WIDTH']-1}:0] RSP_ROW;",
        f"  wire [{c['COL_WIDTH']-1}:0] RSP_COL;",
        f"  wire [{c['LEN_WIDTH']-1}:0] RSP_LEN;",
        f"  wire [{c['LAYOUT_WIDTH']-1}:0] RSP_LAYOUT;",
        f"  wire [{c['TAG_WIDTH']-1}:0] RSP_TAG;",
        "  always #5 CLK = ~CLK;",
        f"  {IMPL.RaggedCalibrationReadPort.__name__} dut (",
        "    .CLK(CLK), .RST_N(RST_N), .REQ_VALID(REQ_VALID), .REQ_READY(REQ_READY),",
        "    .ROW(ROW), .COL(COL), .ROW_LEN(ROW_LEN), .TABLE(TABLE),",
        "    .LAYOUT_ID(LAYOUT_ID), .TAG(TAG), .RSP_VALID(RSP_VALID), .RSP_READY(RSP_READY),",
        "    .ITEM(ITEM), .VALID(VALID), .STATUS(STATUS), .RSP_ROW(RSP_ROW),",
        "    .RSP_COL(RSP_COL), .RSP_LEN(RSP_LEN), .RSP_LAYOUT(RSP_LAYOUT), .RSP_TAG(RSP_TAG));",
        "",
        "  integer failures = 0;",
        "  integer checked = 0;",
        "  logic burst_mode = 0;",
        "  integer burst_count = 0;",
        "  always @(posedge CLK) begin",
        "    if (burst_mode === 1'b1 && RSP_VALID === 1'b1 && RSP_READY === 1'b1) begin",
        "      $display(\"BURST_RSP tag=%0d item=%h valid=%b status=%0d row=%0d col=%0d len=%0d layout=%0d\",",
        "               RSP_TAG, ITEM, VALID, STATUS, RSP_ROW, RSP_COL, RSP_LEN, RSP_LAYOUT);",
        "      burst_count = burst_count + 1;",
        "    end",
        "  end",
        "  task automatic drive_request(",
        f"    input [{c['ROW_WIDTH']-1}:0] req_row,",
        f"    input [{c['COL_WIDTH']-1}:0] req_col,",
        f"    input [{c['LAYOUT_WIDTH']-1}:0] req_layout,",
        f"    input [{c['TAG_WIDTH']-1}:0] req_tag);",
        "  begin",
        "    @(negedge CLK);",
        "    ROW = req_row; COL = req_col; LAYOUT_ID = req_layout; TAG = req_tag;",
        "    REQ_VALID = 1;",
        "    @(posedge CLK);",
        "    while (REQ_READY !== 1'b1) @(posedge CLK);",
        "    @(negedge CLK); REQ_VALID = 0;",
        "  end",
        "  endtask",
        "",
        "  task automatic check_response(",
        f"    input [{w-1}:0] exp_item,",
        "    input exp_valid,",
        f"    input [{c['STATUS_WIDTH']-1}:0] exp_status,",
        f"    input [{c['ROW_WIDTH']-1}:0] exp_row,",
        f"    input [{c['COL_WIDTH']-1}:0] exp_col,",
        f"    input [{c['LEN_WIDTH']-1}:0] exp_len,",
        f"    input [{c['LAYOUT_WIDTH']-1}:0] exp_layout,",
        f"    input [{c['TAG_WIDTH']-1}:0] exp_tag);",
        "  begin",
        "    wait (RSP_VALID === 1'b1);",
        "    #1;",
        "    checked = checked + 1;",
        "    if (ITEM !== exp_item || VALID !== exp_valid || STATUS !== exp_status ||",
        "        RSP_ROW !== exp_row || RSP_COL !== exp_col || RSP_LEN !== exp_len ||",
        "        RSP_LAYOUT !== exp_layout || RSP_TAG !== exp_tag) begin",
        "      failures = failures + 1;",
        "      $display(\"PORT_FAIL checked=%0d got item=%h valid=%b status=%0d row=%0d col=%0d len=%0d layout=%0d tag=%0d\",",
        "               checked, ITEM, VALID, STATUS, RSP_ROW, RSP_COL, RSP_LEN, RSP_LAYOUT, RSP_TAG);",
        "      $display(\"PORT_EXP item=%h valid=%b status=%0d row=%0d col=%0d len=%0d layout=%0d tag=%0d\",",
        "               exp_item, exp_valid, exp_status, exp_row, exp_col, exp_len, exp_layout, exp_tag);",
        "    end",
        "  end",
        "  endtask",
        "",
    ]
    # Build consume task with the same response arguments and a ready pulse.
    arg_decls = [
        (f"[{w-1}:0]", "exp_item"), ("", "exp_valid"),
        (f"[{c['STATUS_WIDTH']-1}:0]", "exp_status"),
        (f"[{c['ROW_WIDTH']-1}:0]", "exp_row"),
        (f"[{c['COL_WIDTH']-1}:0]", "exp_col"),
        (f"[{c['LEN_WIDTH']-1}:0]", "exp_len"),
        (f"[{c['LAYOUT_WIDTH']-1}:0]", "exp_layout"),
        (f"[{c['TAG_WIDTH']-1}:0]", "exp_tag"),
    ]
    lines.append("  task automatic consume_checked(")
    for i, (typ, name) in enumerate(arg_decls):
        prefix = f"    input {typ} " if typ else "    input "
        comma = "," if i < len(arg_decls) - 1 else ");"
        lines.append(f"{prefix}{name}{comma}")
    lines += [
        "  begin",
        "    check_response(exp_item, exp_valid, exp_status, exp_row, exp_col, exp_len, exp_layout, exp_tag);",
        "    @(negedge CLK); RSP_READY = 1;",
        "    @(posedge CLK); #1;",
        "    @(negedge CLK); RSP_READY = 0;",
        "  end",
        "  endtask",
        "",
        "  initial begin",
        *inits,
    ]
    for row, length in defaults.items():
        lines.append(f"    ROW_LEN[{row}] = {length};")

    def response_call(item):
      row, col, layout, tag, exp_item, exp_valid, exp_status, exp_len = item
      return (
        f"check_response({w}'h{exp_item:0{hx}x}, 1'b{exp_valid}, {exp_status}, "
        f"{row}, {col}, {exp_len}, {layout}, {tag});"
      )

    lines += [
        "    repeat (3) @(posedge CLK);",
        "    RST_N = 1;",
        "    repeat (2) @(posedge CLK);",
        "    RSP_READY = 1;",
    ]
    lines.extend(setup_lines)
    for item in scenario:
        row, col, layout, tag, exp_item, exp_valid, exp_status, exp_len = item
        lines.append(f"    drive_request({row}, {col}, {layout}, {tag});")
        lines.append("    " + response_call(item))
        lines.append("    @(posedge CLK); #1;")

    for setup, item in dynamic_steps:
        lines.extend(setup)
        row, col, layout, tag, exp_item, exp_valid, exp_status, exp_len = item
        lines.append(f"    drive_request({row}, {col}, {layout}, {tag});")
        lines.append("    " + response_call(item))
        lines.append("    @(posedge CLK); #1;")

    lines += [
        "    RSP_READY = 0;",
    ]
    lines.extend(back_setup_lines)
    for item in backpressure:
        row, col, layout, tag, exp_item, exp_valid, exp_status, exp_len = item
        lines.append(f"    drive_request({row}, {col}, {layout}, {tag});")
    lines += [
        "    @(posedge CLK); #1;",
        "    ROW = 0; COL = 0; LAYOUT_ID = 0; TAG = 0;",
    ]
    table_sentinel = 0x5A if w == 8 else 0x5A5A
    for row in range(c["ROWS"]):
        for col in range(c["COLS"]):
            lines.append(
                f"    TABLE[{row}][{col}] = {w}'h{table_sentinel:0{hx}x};"
            )
    for row in range(c["ROWS"]):
        lines.append(f"    ROW_LEN[{row}] = {c['COLS'] + 1};")

    lines += [
        "    consume_checked(" + ", ".join(
            [f"{w}'h{item[4]:0{hx}x}", f"1'b{item[5]}", str(item[6]), str(item[0]),
             str(item[1]), str(item[7]), str(item[2]), str(item[3])]
        ) + ");"
        for item in backpressure
    ]
    lines.extend(inits)
    for row in range(c["ROWS"]):
        lines.append(f"    ROW_LEN[{row}] = {c['COLS']};")
    lines += [
        "    RSP_READY = 1;",
        "    repeat (2) @(posedge CLK);",
        "    // Full-speed burst: all responses must be observed in order.",
    ]
    burst = []
    for i in range(12):
        row = i % c["ROWS"]
        col = i % c["COLS"]
        length = c["COLS"]
        value = table_value(c, row, col)
        tag = 100 + i
        layout = (i % 3) % c["LAYOUT_WIDTH"] if c["LAYOUT_WIDTH"] > 1 else 1
        burst.append((row, col, layout, tag, value, 1, 0, length))
    lines.append("    burst_mode = 1;")
    lines.append("    @(negedge CLK);")
    for index, item in enumerate(burst):
        if index:
            lines.append("    @(negedge CLK);")
        row, col, layout, tag, value, valid, status, length = item
        lines.append(
            f"    ROW = {row}; COL = {col}; LAYOUT_ID = {layout}; TAG = {tag}; "
            "REQ_VALID = 1;"
        )
    lines.append("    @(negedge CLK); REQ_VALID = 0;")
    lines.append("    wait (burst_count == 12);")
    lines.append("    burst_mode = 0;")
    lines.append("    @(posedge CLK); #1;")
    controlled_checked = len(scenario) + len(dynamic_steps) + len(backpressure)
    lines += [
        "    repeat (2) @(posedge CLK);",
        f"    if (failures == 0 && checked == {controlled_checked} && burst_count == 12) "
        "$display(\"VERIFICATION_PASSED port controlled checked=%0d burst=%0d\", checked, burst_count);",
        "    else begin $display(\"PORT_FAILURES failures=%0d checked=%0d burst=%0d\", failures, checked, burst_count); $fatal(1); end",
        "    $finish;",
        "  end",
        "endmodule",
    ]
    return "\n".join(lines) + "\n"


def verify_config(config, keep_dir=None):
    build = Path(keep_dir) if keep_dir else Path(tempfile.mkdtemp(prefix=f"ragged-{config['name']}-"))
    build.mkdir(parents=True, exist_ok=True)
    env = tool_environment()
    module = IMPL

    comb_fields_dict = comb_fields(config)
    comb_top, comb_design, comb_top_file = emit_entity(
        module.RaggedArrayLookup, comb_fields_dict, build, f"comb-{config['name']}"
    )
    comb_bench_file = build / f"comb-bench-{config['name']}.sv"
    comb_bench_file.write_text(comb_bench(config), encoding="utf-8")
    comb_log = compile_simulate(comb_top_file, comb_bench_file, build, comb_top, env, comb_design)

    port_fields_dict = port_fields(config)
    port_top, port_design, port_top_file = emit_entity(
        module.RaggedCalibrationReadPort, port_fields_dict, build, f"port-{config['name']}"
    )
    port_bench_file = build / f"port-bench-{config['name']}.sv"
    port_bench_file.write_text(port_bench(config), encoding="utf-8")
    port_log = compile_simulate(port_top_file, port_bench_file, build, port_top, env, port_design)
    check_burst_log(port_log, burst_transactions(config))
    return build, comb_log + "\n" + port_log


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep-dir")
    parser.add_argument("--configs", default="small,wide")
    args = parser.parse_args(argv)
    configs = {"small": SMALL, "wide": WIDE}
    selected = [configs[name.strip()] for name in args.configs.split(",") if name.strip()]
    for config in selected:
        build, log = verify_config(config, args.keep_dir)
        print(f"[ok] {config['name']} artifacts: {build}")
        for line in log.splitlines():
            if "VERIFICATION_PASSED" in line or "FAIL" in line:
                print(line)
    print("ALL_RAGGED_ARRAY_CHECKS_PASSED")


if __name__ == "__main__":
    main()

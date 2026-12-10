from pathlib import Path

import ivl_runner
import rect_block_transpose as dut

HERE = Path(__file__).resolve().parent


SCENARIOS = [
    (2, 3, [10, 20, 30, 40, 50, 60]),
    (3, 2, [100, 101, 102, 103, 104, 105]),
    (1, 5, [7, 0, 9, 0, 11]),
    (5, 1, [1, 0, 2, 3, 0]),
    (8, 8, [(r * 8 + c) % 17 for r in range(8) for c in range(8)]),
    (2, 3, [5, 5, 7, 7, 5, 9]),
    (3, 2, [0, 0, 0, 0, 0, 0]),
    (2, 4, [1, 2, 3]),
    (4, 2, [10, 20, 30, 40, 50]),
    (1, 1, [0]),
    (1, 1, [123]),
    (3, 3, [200 + ((r * 3 + c) % 5) for r in range(3) for c in range(3)]),
]


def make_tb(scenarios=None, ready_mode="pattern", measure_timing=False,
            pause_cycles=30):
    if scenarios is None:
        scenarios = SCENARIOS
    expected = []
    input_samples = []
    offsets = []
    offset = 0
    descriptors = []
    for block_id, (rows, cols, received) in enumerate(scenarios):
        offsets.append(offset)
        descriptors.append((rows, cols, len(received)))
        input_samples.extend(received)
        items = dut.expected_column_block(rows, cols, received)
        for item in items:
            expected.append((item.data, item.row, item.col, 1 if item.present else 0, block_id + 1))
        offset += len(received)

    lines = [
        "`timescale 1ns/1ps",
        "module tb_rect_block_transpose;",
        "  reg CLK = 1'b0;",
        "  always #5 CLK = ~CLK;",
        "",
        "  reg RST;",
        "  reg [31:0] in_data;",
        "  reg in_valid;",
        "  reg [3:0] in_rows;",
        "  reg [3:0] in_cols;",
        "  reg in_last;",
        "  wire in_ready;",
        "",
        "  wire [31:0] out_data;",
        "  wire out_valid;",
        "  reg out_ready = 1'b1;",
        "  wire [3:0] out_row;",
        "  wire [3:0] out_col;",
        "  wire out_present;",
        "  wire out_last;",
        "  wire [7:0] out_block_seq;",
        "",
        "  RectBlockTransposer dut (",
        "    .CLK(CLK), .RST(RST),",
        "    .in_data(in_data), .in_valid(in_valid), .in_ready(in_ready),",
        "    .in_rows(in_rows), .in_cols(in_cols), .in_last(in_last),",
        "    .out_data(out_data), .out_valid(out_valid), .out_ready(out_ready),",
        "    .out_row(out_row), .out_col(out_col), .out_present(out_present),",
        "    .out_last(out_last), .out_block_seq(out_block_seq)",
        "  );",
        "",
        f"  localparam NUM_BLOCKS = {len(scenarios)};",
        f"  localparam TOTAL_INPUT = {len(input_samples)};",
        f"  localparam EXPECTED_ITEMS = {len(expected)};",
        "",
        "  reg [31:0] input_samples [0:TOTAL_INPUT-1];",
        "  reg [3:0] block_rows [0:NUM_BLOCKS-1];",
        "  reg [3:0] block_cols [0:NUM_BLOCKS-1];",
        "  integer block_count [0:NUM_BLOCKS-1];",
        "  integer block_offset [0:NUM_BLOCKS-1];",
        "",
        "  reg [31:0] exp_data [0:EXPECTED_ITEMS-1];",
        "  reg [3:0] exp_row [0:EXPECTED_ITEMS-1];",
        "  reg [3:0] exp_col [0:EXPECTED_ITEMS-1];",
        "  reg exp_present [0:EXPECTED_ITEMS-1];",
        "  reg [7:0] exp_seq [0:EXPECTED_ITEMS-1];",
        "",
        "  integer check_index;",
        "  integer error_count;",
        "  integer cycle_count;",
        "  integer block_index;",
        "  integer beat_index;",
        "",
        "  always @(posedge CLK) begin",
        "    if (RST) cycle_count <= 0;",
        "    else cycle_count <= cycle_count + 1;",
        "  end",
        "",
        "  // __READY_DRIVER__",
        "  // __TIMING__",
        "",
        "  always @(posedge CLK) begin",
        "    if (RST) begin",
        "      check_index <= 0;",
        "    end else if (out_valid && out_ready) begin",
        "      if (check_index >= EXPECTED_ITEMS) begin",
        "        $display(\"ERROR extra output index=%0d data=%0d r=%0d c=%0d\",",
        "          check_index, out_data, out_row, out_col);",
        "        error_count = error_count + 1;",
        "      end else if (out_data !== exp_data[check_index] ||",
        "               out_row !== exp_row[check_index] ||",
        "               out_col !== exp_col[check_index] ||",
        "               out_present !== exp_present[check_index] ||",
        "               out_block_seq !== exp_seq[check_index]) begin",
        "        $display(\"MISMATCH idx=%0d got data=%0d r=%0d c=%0d present=%0d last=%0d seq=%0d | exp data=%0d r=%0d c=%0d present=%0d seq=%0d\",",
        "          check_index, out_data, out_row, out_col, out_present, out_last, out_block_seq,",
        "          exp_data[check_index], exp_row[check_index], exp_col[check_index],",
        "          exp_present[check_index], exp_seq[check_index]);",
        "        error_count = error_count + 1;",
        "      end",
        "      check_index <= check_index + 1;",
        "    end",
        "  end",
        "",
        "  task automatic send_beat;",
        "    input [31:0] data;",
        "    input [3:0] rows;",
        "    input [3:0] cols;",
        "    input last;",
        "    begin",
        "      @(negedge CLK);",
        "      in_data = data;",
        "      in_rows = rows;",
        "      in_cols = cols;",
        "      in_last = last;",
        "      in_valid = 1'b1;",
        "      @(posedge CLK);",
        "      while (in_ready !== 1'b1) @(posedge CLK);",
        "    end",
        "  endtask",
        "",
        "  initial begin",
        "    RST = 1'b1;",
        "    in_data = 32'd0;",
        "    in_valid = 1'b0;",
        "    in_rows = 4'd0;",
        "    in_cols = 4'd0;",
        "    in_last = 1'b0;",
        "    check_index = 0;",
        "    error_count = 0;",
        "    cycle_count = 0;",
        "",
    ]

    for index, value in enumerate(input_samples):
        lines.append(f"    input_samples[{index}] = 32'd{value & 0xFFFFFFFF};")
    for index, (rows, cols, count) in enumerate(descriptors):
        lines.extend([
            f"    block_rows[{index}] = 4'd{rows};",
            f"    block_cols[{index}] = 4'd{cols};",
            f"    block_count[{index}] = {count};",
            f"    block_offset[{index}] = {offsets[index]};",
        ])
    for index, (data, row, col, present, seq) in enumerate(expected):
        lines.extend([
            f"    exp_data[{index}] = 32'd{data};",
            f"    exp_row[{index}] = 4'd{row};",
            f"    exp_col[{index}] = 4'd{col};",
            f"    exp_present[{index}] = 1'b{present};",
            f"    exp_seq[{index}] = 8'd{seq};",
        ])

    lines.extend([
        "    repeat (12) @(posedge CLK);",
        "    @(negedge CLK);",
        "    RST = 1'b0;",
        "    repeat (2) @(posedge CLK);",
        "",
        "    for (block_index = 0; block_index < NUM_BLOCKS; block_index = block_index + 1) begin",
        "      for (beat_index = 0; beat_index < block_count[block_index]; beat_index = beat_index + 1) begin",
        "        send_beat(input_samples[block_offset[block_index] + beat_index],",
        "                  block_rows[block_index], block_cols[block_index],",
        "                  (beat_index == block_count[block_index] - 1));",
        "      end",
        "    end",
        "    @(negedge CLK);",
        "    in_valid = 1'b0;",
        "    in_last = 1'b0;",
        "",
        "    wait (check_index == EXPECTED_ITEMS);",
        "    repeat (40) @(posedge CLK);",
        "    if (error_count == 0) begin",
        f"      $display(\"RECT_BLOCK_TRANSPOSE_RESULT PASS blocks={len(scenarios)} input_samples={len(input_samples)} output_items={len(expected)}\");",
        "    end else begin",
        "      $display(\"RECT_BLOCK_TRANSPOSE_RESULT FAIL errors=%0d checked=%0d expected=%0d\",",
        "        error_count, check_index, EXPECTED_ITEMS);",
        "    end",
        "    $finish;",
        "  end",
        "",
        "  initial begin",
        "    #2000000;",
        "    $display(\"RECT_BLOCK_TRANSPOSE_RESULT TIMEOUT checked=%0d expected=%0d errors=%0d\",",
        "      check_index, EXPECTED_ITEMS, error_count);",
        "    $finish;",
        "  end",
        "endmodule",
        "",
    ])
    if ready_mode == "pattern":
        ready_code = "\n".join([
            "  always @(posedge CLK) begin",
            "    if (RST) out_ready <= 1'b0;",
            "    else if (cycle_count < 40) out_ready <= 1'b0;",
            "    else out_ready <= (cycle_count % 8 != 7);",
            "  end",
        ])
    elif ready_mode == "pause":
        ready_code = "\n".join([
            "  always @(posedge CLK) begin",
            "    if (RST) out_ready <= 1'b0;",
            f"    else if (cycle_count < {int(pause_cycles)}) out_ready <= 1'b0;",
            "    else out_ready <= 1'b1;",
            "  end",
        ])
    elif ready_mode == "ready":
        ready_code = ""
    else:
        raise ValueError("unknown ready_mode: %r" % ready_mode)

    if measure_timing:
        timing_code = "\n".join([
            "  real input_end_time;",
            "  real output_end_time;",
            "  always @(posedge CLK) begin",
            "    if (!RST && in_valid && in_ready && in_last)",
            "      input_end_time = $realtime;",
            "    if (!RST && out_valid && out_ready && out_last)",
            "      output_end_time = $realtime;",
            "  end",
            "  initial begin",
            "    wait (check_index == EXPECTED_ITEMS);",
            "    repeat (10) @(posedge CLK);",
            "    $display(\"RECT_BLOCK_TIMING input_end_ns=%0.3f output_end_ns=%0.3f delta_ns=%0.3f delta_cycles=%0.3f\",",
            "      input_end_time, output_end_time,",
            "      output_end_time - input_end_time,",
            "      (output_end_time - input_end_time) / 10.0);",
            "  end",
        ])
    else:
        timing_code = ""

    text = "\n".join(lines)
    text = text.replace("  // __READY_DRIVER__", ready_code)
    text = text.replace("  // __TIMING__", timing_code)
    return text


def run_rtl(scenarios=None, ready_mode="pattern", measure_timing=False,
            block_capacity=2, max_rows=8, max_cols=8, pause_cycles=30,
            keep_files=False):
    import tempfile

    if scenarios is None:
        scenarios = SCENARIOS

    module = dut.mkRectBlockTransposer(
        max_rows=max_rows, max_cols=max_cols, block_capacity=block_capacity)
    dut_verilog = module.to_verilog()
    tb_verilog = make_tb(
        scenarios, ready_mode=ready_mode,
        measure_timing=measure_timing, pause_cycles=pause_cycles)

    temp_dir = Path(tempfile.mkdtemp(prefix="rect_block_sim_"))
    combined = temp_dir / "rect_tb_combined.v"
    binary = temp_dir / "rect_tb.vvp"
    combined.write_text(dut_verilog + "\n" + tb_verilog, encoding="utf-8")
    try:
        ivl_runner.compile_verilog(combined, binary, "tb_rect_block_transpose")
        result = ivl_runner.run_vvp(binary)
    finally:
        if keep_files:
            print("simulation files:", temp_dir)
        else:
            for path in temp_dir.iterdir():
                try:
                    path.unlink()
                except OSError:
                    pass
            try:
                temp_dir.rmdir()
            except OSError:
                pass
    return result


if __name__ == "__main__":
    output = run_rtl()
    print(output)
    if "RECT_BLOCK_TRANSPOSE_RESULT PASS" not in output:
        raise SystemExit(1)

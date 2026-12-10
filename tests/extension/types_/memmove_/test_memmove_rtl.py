from __future__ import absolute_import
from __future__ import print_function
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import veriloggen  # noqa: E402
from veriloggen.types.memmove import mkMemmoveDefinition  # noqa: E402


def _build(addrwidth=6, fifo_depth=8):
    veriloggen.reset()
    module = mkMemmoveDefinition('uut', addrwidth=addrwidth,
                                 fifo_depth=fifo_depth)
    return module.to_verilog()


def test_module_exposes_all_command_and_status_ports():
    code = _build()
    for port in ('start', 'pause', 'src_addr', 'dst_addr', 'length',
                 'mem_size', 'busy', 'done', 'error', 'progress',
                 'raddr', 'ren', 'rdata', 'waddr', 'wen', 'wdata'):
        assert port in code


def test_all_sequential_logic_is_clocked_no_latches():
    code = _build()
    # every always block must be edge sensitive; pure combinational logic is
    # expressed through continuous assignments, so no inferred latch is possible
    assert 'always @*' not in code
    assert 'always @(*)' not in code
    always_blocks = code.count('always @(posedge CLK)')
    assert always_blocks == 3


def test_fifo_storage_stays_at_fixed_eight_entries():
    for addrwidth in (6, 7, 10):
        code = _build(addrwidth=addrwidth)
        assert 'fifo_mem [0:8-1]' in code
        # only one storage array of depth 8 is ever instantiated
        assert code.count('fifo_mem [0:8-1]') == 1


def test_doubling_addressable_range_grows_only_counters_not_buffer():
    small = _build(addrwidth=6)
    large = _build(addrwidth=7)
    assert small.count('fifo_mem') == large.count('fifo_mem')
    # counters widen by one bit, the elastic buffer does not
    assert 'reg [7-1:0] r_left' in small
    assert 'reg [8-1:0] r_left' in large


def test_generated_verilog_parses_cleanly():
    pyverilog_path = (
        r'F:\GSB\operations\lowlevel-formal-20261209-uid76102\native-deps')
    if os.path.isdir(pyverilog_path):
        sys.path.insert(0, pyverilog_path)
    try:
        from pyverilog.vparser.parser import VerilogParser
    except ImportError:
        return
    ast = VerilogParser().parse(_build(), debug=0)
    assert ast.description.definitions[0].name == 'uut'

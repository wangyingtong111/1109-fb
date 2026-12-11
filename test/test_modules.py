import io
from typing import Sequence
import unittest

from gateforge.compiler import CompileModule, CompileModuleToString
from gateforge.core import ParseException, RenderOptions
from gateforge.dsl import always_ff, namespace, reg, wire
from test.utils import WarningTracker


prologue = """`default_nettype none

`define STRINGIFY(x) `"x`"
`define ASSERT(__condition) \\
    if (!(__condition)) begin \\
        $fatal(1, "Assertion failed: %s", `STRINGIFY(__condition)); \\
    end\n
"""

class TestBase(unittest.TestCase):

    def CheckResult(self, moduleFunc, expected: str,
                    expectedWarnings: int | str | Sequence[str] = 0,
                    moduleName = None):
        output = io.StringIO()
        result = CompileModule(moduleFunc, output,
                               renderOptions=RenderOptions(),
                               moduleName=moduleName)

        self.assertEqual(output.getvalue(), prologue + expected)

        wt = WarningTracker(self, result=result)
        wt.Check(expectedWarnings)


class Test(TestBase):

    def test_single_in_out(self):

        def TestModule():
            _in = reg("in").input.port
            _out = wire("out").output.port

            _out <<= _in

        self.CheckResult(TestModule, """
module TestModule(
    input reg in,
    output wire out);

assign out = in;
endmodule
""".lstrip())


    def test_dynamic_slice_index_wiring(self):

        def TestModule():
            _in = reg("in", 8).input.port
            idx = reg("idx", 3).input.port
            _out = wire("out", 8).output.port

            _out[idx] <<= _in[idx]

        # A variable bit-select on the LHS of a continuous assignment is not legal Verilog for
        # toolchains such as Icarus Verilog/Yosys. It is expanded into one constant-index
        # continuous assignment per reachable position, leaving every unselected position
        # high-impedant. The RHS dynamic bit-select stays intact.
        self.CheckResult(TestModule, """
module TestModule(
    input reg[2:0] idx,
    input reg[7:0] in,
    output wire[7:0] out);

assign out[0] = (idx == 'h0) ? in[idx] : 1'bz;
assign out[1] = (idx == 'h1) ? in[idx] : 1'bz;
assign out[2] = (idx == 'h2) ? in[idx] : 1'bz;
assign out[3] = (idx == 'h3) ? in[idx] : 1'bz;
assign out[4] = (idx == 'h4) ? in[idx] : 1'bz;
assign out[5] = (idx == 'h5) ? in[idx] : 1'bz;
assign out[6] = (idx == 'h6) ? in[idx] : 1'bz;
assign out[7] = (idx == 'h7) ? in[idx] : 1'bz;
endmodule
""".lstrip())


    def test_dynamic_slice_out_of_range_selector(self):

        def TestModule():
            _in = reg("in", 4).input.port
            # Selector is wider than the target, so values 4..15 are out of range and must not
            # enable any driver. Only the four declared positions are enumerated.
            idx = reg("idx", 4).input.port
            _out = wire("out", 4).output.port

            _out[idx] <<= _in[idx]

        self.CheckResult(TestModule, """
module TestModule(
    input reg[3:0] idx,
    input reg[3:0] in,
    output wire[3:0] out);

assign out[0] = (idx == 'h0) ? in[idx] : 1'bz;
assign out[1] = (idx == 'h1) ? in[idx] : 1'bz;
assign out[2] = (idx == 'h2) ? in[idx] : 1'bz;
assign out[3] = (idx == 'h3) ? in[idx] : 1'bz;
endmodule
""".lstrip())


    def test_dynamic_slice_little_endian(self):

        def TestModule():
            _in = wire("in", [3, 7]).input.port
            idx = reg("idx", 3).input.port
            _out = wire("out", [3, 7]).output.port

            _out[idx] <<= _in[idx]

        # Positions follow the little-endian declared order, highest index first.
        self.CheckResult(TestModule, """
module TestModule(
    input reg[2:0] idx,
    input wire[3:7] in,
    output wire[3:7] out);

assign out[7] = (idx == 'h7) ? in[idx] : 1'bz;
assign out[6] = (idx == 'h6) ? in[idx] : 1'bz;
assign out[5] = (idx == 'h5) ? in[idx] : 1'bz;
assign out[4] = (idx == 'h4) ? in[idx] : 1'bz;
assign out[3] = (idx == 'h3) ? in[idx] : 1'bz;
endmodule
""".lstrip())


    def test_dynamic_slice_array(self):

        def TestModule():
            _in = reg("in", 4).input.port
            idx = reg("idx", 2).input.port
            arr = wire("arr", 4).array(4)

            arr[idx] <<= _in

        # Whole array elements are driven, so the undriven value is a full-width high-impedance.
        self.CheckResult(TestModule, """
module TestModule(
    input reg[1:0] idx,
    input reg[3:0] in);
wire[3:0] arr[3:0];

assign arr[0] = (idx == 'h0) ? in : 4'bzzzz;
assign arr[1] = (idx == 'h1) ? in : 4'bzzzz;
assign arr[2] = (idx == 'h2) ? in : 4'bzzzz;
assign arr[3] = (idx == 'h3) ? in : 4'bzzzz;
endmodule
""".lstrip())

    def test_dynamic_slice_multidim_constant_outer(self):

        def TestModule():
            _in = reg("in").input.port
            idx = reg("idx", 2).input.port
            _out = wire("out", [3, 0], [3, 0]).output.port

            _out[2][idx] <<= _in

        # The constant outer index is preserved, only the dynamic inner select is expanded.
        self.CheckResult(TestModule, """
module TestModule(
    input reg[1:0] idx,
    input reg in,
    output wire[3:0][3:0] out);

assign out[2][0] = (idx == 'h0) ? in : 1'bz;
assign out[2][1] = (idx == 'h1) ? in : 1'bz;
assign out[2][2] = (idx == 'h2) ? in : 1'bz;
assign out[2][3] = (idx == 'h3) ? in : 1'bz;
endmodule
""".lstrip())


    def test_dynamic_slice_two_directions_coexist(self):

        def TestModule():
            selA = reg("selA", 2).input.port
            selB = reg("selB", 2).input.port
            src = reg("src", 4).input.port
            inMux = wire("inMux").output.port
            dst = wire("dst", 4).output.port

            # Input-facing dynamic select (RHS) stays a native variable bit-select.
            inMux <<= src[selA]
            # Output-facing dynamic select (LHS) is expanded; independent selector domain.
            dst[selB] <<= 1

        self.CheckResult(TestModule, """
module TestModule(
    output wire[3:0] dst,
    output wire inMux,
    input reg[1:0] selA,
    input reg[1:0] selB,
    input reg[3:0] src);

assign inMux = src[selA];
assign dst[0] = (selB == 'h0) ? 'h1 : 1'bz;
assign dst[1] = (selB == 'h1) ? 'h1 : 1'bz;
assign dst[2] = (selB == 'h2) ? 'h1 : 1'bz;
assign dst[3] = (selB == 'h3) ? 'h1 : 1'bz;
endmodule
""".lstrip())


    def test_dynamic_slice_procedural_unchanged(self):

        def TestModule():
            clk = wire("clk").input.port
            idx = reg("idx", 3).input.port
            d = reg("d").input.port
            out = reg("out", 8).output.port

            with always_ff(clk.posedge):
                # Variable bit-select is legal inside a procedural block, left untouched.
                out[idx] <<= d

        self.CheckResult(TestModule, """
module TestModule(
    input wire clk,
    input reg d,
    input reg[2:0] idx,
    output reg[7:0] out);

always_ff @(posedge clk) begin
    out[idx] <= d;
end
endmodule
""".lstrip())


    def test_dynamic_slice_packed_multibit_element(self):

        def TestModule():
            din = reg("din", 4).input.port
            idx = reg("idx", 2).input.port
            # Multi-dimensional packed array: a dynamic outer index selects a whole 4-bit packed
            # element, so each unselected element gets a full-width high-impedance value.
            _out = wire("out", [3, 0], [3, 0]).output.port

            _out[idx] <<= din

        self.CheckResult(TestModule, """
module TestModule(
    input reg[3:0] din,
    input reg[1:0] idx,
    output wire[3:0][3:0] out);

assign out[0] = (idx == 'h0) ? din : 4'bzzzz;
assign out[1] = (idx == 'h1) ? din : 4'bzzzz;
assign out[2] = (idx == 'h2) ? din : 4'bzzzz;
assign out[3] = (idx == 'h3) ? din : 4'bzzzz;
endmodule
""".lstrip())


    def test_dynamic_slice_constant_inner_suffix(self):
        def TestModule():
            idx = reg("idx", 2).input.port
            d = reg("d").input.port
            arr = wire("arr", 4).array(4)

            # Dynamic outer element, constant inner bit. The finally driven element is a single
            # bit, so the high-impedance value must be one bit wide regardless of the dynamic
            # select own width.
            arr[idx][2] <<= d

        self.CheckResult(TestModule, """
module TestModule(
    input reg d,
    input reg[1:0] idx);
wire[3:0] arr[3:0];

assign arr[0][2] = (idx == 'h0) ? d : 1'bz;
assign arr[1][2] = (idx == 'h1) ? d : 1'bz;
assign arr[2][2] = (idx == 'h2) ? d : 1'bz;
assign arr[3][2] = (idx == 'h3) ? d : 1'bz;
endmodule
""".lstrip())


    def test_dynamic_slice_concat_target_rejected(self):

        def TestModule():
            idx = reg("idx", 2).input.port
            w1 = wire("w1", 4)
            w2 = wire("w2", 4)

            (w1 % w2)[idx] <<= 1

        with self.assertRaises(ParseException):
            CompileModuleToString(TestModule)


    def test_namespace_ports(self):

        def TestModule():
            wIn = wire("in")
            wOut = wire("out")
            with namespace("NS"):
                w = wire("w")

            wOut <<= wIn & w

            with namespace("TestNs"):
                _in = reg("in").input.port
                with namespace("Internal"):
                    _out = wire("out").output.port

            _out <<= _in

        self.CheckResult(TestModule, """
module TestModule(
    input reg TestNs_in,
    output wire TestNs_Internal_out);
wire in;
wire out;
wire NS_w;

assign out = in & NS_w;
assign TestNs_Internal_out = TestNs_in;
endmodule
""".lstrip())


    def test_chained_proxy(self):

        def TestModule():
            _in = reg("in").input.port.input.input
            _out = wire("out").output.port.output.output

            _out <<= _in

        self.CheckResult(TestModule, """
module TestModule(
    input reg in,
    output wire out);

assign out = in;
endmodule
""".lstrip())


    def test_duplicate_port_name(self):

        def TestModule():
            _in = wire("a").input.port
            _out = reg("a").output.port

            _out <<= _in

        with self.assertRaises(ParseException):
            CompileModuleToString(TestModule)


    def test_input_port_as_output(self):

        def TestModule():
            _in = wire("a").input.port

            _in.output <<= 1

        with self.assertRaises(ParseException):
            CompileModuleToString(TestModule)


    def test_port_from_port(self):

        def TestModule():
            _out = wire("a").output.port

            w = wire("w")
            w <<= _out.input.port

        with self.assertRaises(ParseException):
            print(CompileModuleToString(TestModule))


    def test_port_wire_name_collision(self):

        def TestModule():
            _in = reg("in").input.port
            _out = wire("out").output.port
            r = reg("in")
            w = wire("out")

            _out <<= _in
            w <<= r

        self.CheckResult(TestModule, """
module TestModule(
    input reg in,
    output wire out);
reg in_1;
wire out_0;

assign out = in;
assign out_0 = in_1;
endmodule
""".lstrip())


    def test_module_name(self):

        def TestModule():
            _in = reg("in").input.port
            _out = wire("out").output.port

            _out <<= _in

        self.CheckResult(TestModule, """
module RenamedModule(
    input reg in,
    output wire out);

assign out = in;
endmodule
""".lstrip(), moduleName="RenamedModule")


    def test_different_size_comparison(self):

        def TestModule():
            w1 = wire("w1").output.port
            r2 = reg("r2").input.port
            r3 = reg("r3").input.port
            w4 = wire("w4").output.port
            w5 = wire("w5", 8).input.port
            w1 <<= r2 == r3
            w4 <<= r2 == w5

        self.CheckResult(TestModule, """
module TestModule(
    input reg r2,
    input reg r3,
    output wire w1,
    output wire w4,
    input wire[7:0] w5);

assign w1 = r2 == r3;
assign w4 = r2 == w5;
endmodule
""".lstrip(), 1)


if __name__ == "__main__":
    unittest.main()

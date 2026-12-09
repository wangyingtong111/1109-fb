from pathlib import Path
import re
import shutil
import subprocess
import unittest

from gateforge.compiler import CompileModuleToString
from gateforge.dsl import _else, _if, always, reg, wire


def DualLaneModule():
    clk = wire("clk").input.port
    en0 = wire("en0").input.port
    en1 = wire("en1").input.port
    reset0 = wire("reset0").input.port
    reset1 = wire("reset1").input.port
    take0 = wire("take0").input.port
    take1 = wire("take1").input.port
    d0 = wire("d0", 8).input.port
    d1 = wire("d1", 8).input.port
    q0 = reg("q0", 8).output.port
    q1 = reg("q1", 8).output.port
    v0 = reg("v0").output.port
    v1 = reg("v1").output.port

    with always(clk.posedge, enable=reset0 | en0):
        with _if(reset0):
            q0 <<= 0
            v0 <<= 0
        with _else():
            with _if(v0 & ~take0):
                # The published value is not consumed yet, so hold the slot.
                pass
            with _else():
                with _if(en0):
                    q0 <<= d0
                    v0 <<= 1
                with _else():
                    v0 <<= 0

    with always(clk.posedge, enable=reset1 | en1):
        with _if(reset1):
            q1 <<= 0
            v1 <<= 0
        with _else():
            with _if(v1 & ~take1):
                pass
            with _else():
                with _if(en1):
                    q1 <<= d1
                    v1 <<= 1
                with _else():
                    v1 <<= 0


def SingleLaneModule():
    clk = wire("clk").input.port
    step = wire("step").input.port
    new_value = wire("new_value", 8).input.port
    output_value = reg("output_value", 8).output.port
    requested = wire("requested").output.port
    requested <<= step

    with always(clk.posedge, enable=step):
        output_value <<= new_value


def _Stimulus(clk, en0=1, en1=1, reset0=0, reset1=0, take0=1, take1=1, d0=0, d1=0):
    return dict(clk=clk, en0=en0, en1=en1, reset0=reset0, reset1=reset1, take0=take0,
                take1=take1, d0=d0, d1=d1)


ROWS = [
    # Apply a complete stimulus vector, wait two time units, then print the outputs.
    _Stimulus(0),
    _Stimulus(1, d0=0x11, d1=0xa1),
    _Stimulus(1, en0=0, d0=0x22, d1=0xa2),  # no new edge: lane 0 keeps its value
    _Stimulus(0, en0=0, d0=0x22, d1=0xa2),
    _Stimulus(1, en0=0, d0=0x22, d1=0xa2),  # lane 1 advances, lane 0 paused
    _Stimulus(1, en0=1, d0=0x33, d1=0xa2),  # re-enable while clock is high
    _Stimulus(0, en0=1, d0=0x33, d1=0xa2),
    _Stimulus(1, en0=1, d0=0x33, d1=0xa3),
    _Stimulus(1, en0=1, take0=0, d0=0x44, d1=0xa4),
    _Stimulus(0, en0=1, take0=0, d0=0x44, d1=0xa4),
    _Stimulus(1, en0=1, take0=0, d0=0x44, d1=0xa4),  # lane 0 slot is occupied
    _Stimulus(1, en0=0, reset0=1, take0=0, d0=0x55, d1=0xa5),
    _Stimulus(0, en0=0, reset0=1, take0=0, d0=0x55, d1=0xa5),
    _Stimulus(1, en0=0, reset0=1, take0=0, d0=0x55, d1=0xa5),  # reset lane 0 only
    _Stimulus(1, en0=1, en1=0, reset0=0, take0=1, d0=0x66, d1=0xb6),
    _Stimulus(0, en0=1, en1=0, reset0=0, take0=1, d0=0x66, d1=0xb6),
    _Stimulus(1, en0=1, en1=0, reset0=0, take0=1, d0=0x66, d1=0xb6),
    _Stimulus(1, en0=1, en1=0, d0=0x77, d1=0xb7),  # no new edge after resume
]


SINGLE_ROWS = [
    dict(clk=0, step=0, new_value=0),
    dict(clk=1, step=0, new_value=0x11),
    dict(clk=1, step=1, new_value=0x33),
    dict(clk=1, step=0, new_value=0x44),
    dict(clk=0, step=0, new_value=0x55),
    dict(clk=0, step=1, new_value=0x66),
    dict(clk=1, step=1, new_value=0x77),
    dict(clk=1, step=0, new_value=0x88),
]


def _MakeBench(rows):
    lines = [
        "module bench;",
        "reg clk, en0, en1, reset0, reset1, take0, take1;",
        "reg [7:0] d0, d1;",
        "wire [7:0] q0, q1;",
        "wire v0, v1;",
        "candidate dut(.clk(clk), .en0(en0), .en1(en1), .reset0(reset0), "
        ".reset1(reset1), .take0(take0), .take1(take1), .d0(d0), .d1(d1), "
        ".q0(q0), .q1(q1), .v0(v0), .v1(v1));",
        "initial begin",
    ]
    for row in rows:
        for name, value in row.items():
            if name in ("d0", "d1"):
                lines.append(f"{name}=8'h{value:x};")
            else:
                lines.append(f"{name}=1'b{value};")
        lines.append("#2;")
        lines.append('$display("SAMPLE %h %h %h %h", q0, v0, q1, v1);')
    lines.append("$finish; end endmodule")
    return "\n".join(lines)


def _MakeSingleLaneBench(rows):
    lines = [
        "module bench;",
        "reg clk, step;",
        "reg [7:0] new_value;",
        "wire [7:0] output_value;",
        "wire requested;",
        "candidate dut(.clk(clk), .step(step), .new_value(new_value), "
        ".output_value(output_value), .requested(requested));",
        "initial begin",
    ]
    for row in rows:
        for name, value in row.items():
            if name == "new_value":
                lines.append(f"{name}=8'h{value:x};")
            else:
                lines.append(f"{name}=1'b{value};")
        lines.append("#2;")
        lines.append('$display("SAMPLE %h %h", output_value, requested);')
    lines.append("$finish; end endmodule")
    return "\n".join(lines)


def _RunIverilog(hdl, bench, workDir):
    (workDir / "design.sv").write_text(hdl, encoding="ascii")
    (workDir / "bench.sv").write_text(bench, encoding="ascii")
    subprocess.run(["iverilog", "-g2012", "-s", "bench", "-o", "wave.vvp",
                    "design.sv", "bench.sv"], cwd=workDir, check=True,
                   capture_output=True, text=True)
    result = subprocess.run(["vvp", "wave.vvp"], cwd=workDir, check=True,
                            capture_output=True, text=True)
    return re.findall(r"^SAMPLE (.*)$", result.stdout, re.MULTILINE)


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),
                     "iverilog/vvp are not installed")
class TestClockEnable(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        hdl = CompileModuleToString(DualLaneModule, moduleName="candidate")
        workDir = Path(__file__).parent / "workspace" / "clock_enable"
        workDir.mkdir(parents=True, exist_ok=True)
        cls.workDir = workDir
        cls.wave = _RunIverilog(hdl, _MakeBench(ROWS), workDir)
        cls.hdl = hdl

    def tearDown(self):
        # Reading a missing output would make the assertions below pass for the wrong reason.
        self.assertEqual(len(self.wave), len(ROWS))

    def test_generated_control_stays_synchronous(self):
        self.assertNotIn("gated", self.hdl.lower())
        self.assertIn("always @(posedge clk)", self.hdl)
        self.assertEqual(self.hdl.count("always @(posedge clk)"), 2)
        self.assertNotIn(" posedge en", self.hdl)
        self.assertNotIn(" posedge reset", self.hdl)

    @unittest.skipUnless(shutil.which("yosys"), "yosys is not installed")
    def test_synthesis_has_no_derived_clock_or_latch(self):
        result = subprocess.run(
            ["yosys", "-Q", "-T", "-p",
             "read_verilog design.sv; proc; opt; "
             "select -assert-none t:$dlatch t:$adlatch; stat"],
            cwd=self.workDir, check=False, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("$sdff", result.stdout)

    def test_held_high_enable_change_does_not_sample(self):
        self.assertEqual(self.wave[1], "11 1 a1 1")
        # Clock stays high and only the lane-0 enable changes.
        self.assertEqual(self.wave[2], "11 1 a1 1")
        self.assertEqual(self.wave[4], "11 1 a2 1")
        # Re-opening the enable while the clock is still high has no sampling edge.
        self.assertEqual(self.wave[5], "11 1 a2 1")

    def test_unconsumed_lane_and_independent_reset(self):
        self.assertEqual(self.wave[7], "33 1 a3 1")
        # Lane 0 has an unconsumed result and holds its slot on the next edge.
        self.assertEqual(self.wave[10], "33 1 a4 1")
        # Resetting only lane 0 does not disturb the running lane 1.
        self.assertEqual(self.wave[13], "00 0 a5 1")
        # Lane 0 resumes while lane 1 is paused and keeps lane 1's settled value.
        self.assertEqual(self.wave[16], "66 1 a5 1")
        self.assertEqual(self.wave[17], "66 1 a5 1")

    def test_single_lane_acceptance_sequence(self):
        hdl = CompileModuleToString(SingleLaneModule, moduleName="candidate")
        workDir = self.workDir / "single_lane"
        workDir.mkdir(exist_ok=True)
        wave = _RunIverilog(hdl, _MakeSingleLaneBench(SINGLE_ROWS), workDir)
        self.assertEqual(wave, [
            "xx 0",
            "xx 0",  # rising edge, but the permit is closed
            "xx 1",  # permit opened while the clock stays high
            "xx 0",
            "xx 0",
            "xx 1",
            "77 1",  # rising edge with the permit accepted
            "77 0",
        ])


if __name__ == "__main__":
    unittest.main()

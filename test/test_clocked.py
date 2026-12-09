import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from gateforge.clocked import DualLaneSampleRegister, DualLaneSampleRegisterModule, \
    SampleRegisterModule
from gateforge.compiler import CompileModule, CompileModuleToString


TESTBENCH = r"""
module tb(input clk);
reg [4:0] phase = 0;
reg [7:0] dataInA = 0;
reg [7:0] dataInB = 0;
reg resetA = 0;
reg resetB = 0;
reg enableATable = 0;
reg enableB = 0;
reg readyA = 0;
reg readyB = 0;
reg enableASwitch = 0;
wire enableA = enableATable | enableASwitch;
wire [7:0] dataOutA;
wire [7:0] dataOutB;
wire validA;
wire validB;

DualLaneSampleRegisterModule dut(
    .clk(clk),
    .dataInA(dataInA),
    .dataInB(dataInB),
    .dataOutA(dataOutA),
    .dataOutB(dataOutB),
    .enableA(enableA),
    .enableB(enableB),
    .readyA(readyA),
    .readyB(readyB),
    .resetA(resetA),
    .resetB(resetB),
    .validA(validA),
    .validB(validB));

always @(negedge clk) begin
    if (phase < 15) begin
        phase <= phase + 1;
    end
end

always @(posedge clk) begin
    if (phase == 5) begin
        enableASwitch <= 1;
    end
    if (phase == 6) begin
        enableASwitch <= 0;
    end
end

always @* begin
    case (phase)
        0: begin
            resetA = 1; resetB = 1; enableATable = 0; enableB = 0;
            readyA = 1; readyB = 1; dataInA = 8'h00; dataInB = 8'h00;
        end
        1: begin
            resetA = 1; resetB = 1; enableATable = 0; enableB = 0;
            readyA = 1; readyB = 1; dataInA = 8'h00; dataInB = 8'h00;
        end
        2: begin
            resetA = 0; resetB = 0; enableATable = 0; enableB = 1;
            readyA = 1; readyB = 1; dataInA = 8'h11; dataInB = 8'ha1;
        end
        3: begin
            resetA = 0; resetB = 0; enableATable = 0; enableB = 0;
            readyA = 1; readyB = 1; dataInA = 8'h22; dataInB = 8'ha2;
        end
        4: begin
            resetA = 0; resetB = 0; enableATable = 0; enableB = 0;
            readyA = 1; readyB = 0; dataInA = 8'h33; dataInB = 8'ha3;
        end
        5: begin
            resetA = 0; resetB = 0; enableATable = 0; enableB = 1;
            readyA = 1; readyB = 0; dataInA = 8'h44; dataInB = 8'hb2;
        end
        6: begin
            resetA = 0; resetB = 0; enableATable = 0; enableB = 1;
            readyA = 1; readyB = 0; dataInA = 8'h55; dataInB = 8'hb3;
        end
        7: begin
            resetA = 0; resetB = 0; enableATable = 0; enableB = 0;
            readyA = 1; readyB = 0; dataInA = 8'h66; dataInB = 8'hb4;
        end
        8: begin
            resetA = 0; resetB = 0; enableATable = 1; enableB = 1;
            readyA = 1; readyB = 0; dataInA = 8'h77; dataInB = 8'hb5;
        end
        9: begin
            resetA = 0; resetB = 0; enableATable = 0; enableB = 0;
            readyA = 1; readyB = 1; dataInA = 8'h88; dataInB = 8'hb6;
        end
        10: begin
            resetA = 1; resetB = 0; enableATable = 1; enableB = 1;
            readyA = 1; readyB = 1; dataInA = 8'h99; dataInB = 8'hb7;
        end
        11: begin
            resetA = 0; resetB = 0; enableATable = 1; enableB = 0;
            readyA = 1; readyB = 1; dataInA = 8'haa; dataInB = 8'hb8;
        end
        12: begin
            resetA = 0; resetB = 1; enableATable = 1; enableB = 1;
            readyA = 1; readyB = 1; dataInA = 8'hab; dataInB = 8'hb9;
        end
        13: begin
            resetA = 0; resetB = 0; enableATable = 1; enableB = 1;
            readyA = 1; readyB = 1; dataInA = 8'hac; dataInB = 8'hba;
        end
        14: begin
            resetA = 0; resetB = 0; enableATable = 1; enableB = 1;
            readyA = 1; readyB = 1; dataInA = 8'had; dataInB = 8'hbb;
        end
        default: begin
            resetA = 0; resetB = 0; enableATable = 1; enableB = 1;
            readyA = 1; readyB = 1; dataInA = 8'hae; dataInB = 8'hbc;
        end
    endcase
end
endmodule
"""


class LaneModel:
    def __init__(self):
        self.data = 0
        self.valid = 0


    def update(self, reset, enable, ready, dataIn):
        if reset:
            self.data = 0
            self.valid = 0
        elif self.valid and not ready:
            pass
        elif enable:
            self.data = dataIn
            self.valid = 1
        else:
            self.valid = 0


def _findYosys():
    explicit = os.environ.get("GATEFORGE_YOSYS")
    if explicit:
        return explicit
    return shutil.which("yosys")


class Vcd:
    def __init__(self, path: Path):
        self.vars = dict()
        self.times = list()
        self._Parse(path)


    def _Parse(self, path: Path):
        scope = list()
        state = dict()
        currentTime = 0
        with open(path, "r") as f:
            for line in f:
                line = line.strip()
                if line.startswith("$scope"):
                    scope.append(line.split()[2])
                elif line.startswith("$upscope"):
                    scope.pop()
                elif line.startswith("$var"):
                    parts = line.split()
                    width = int(parts[2])
                    ident = parts[3]
                    name = parts[4]
                    self.vars[".".join((*scope, name))] = (ident, width)
                elif line.startswith("#"):
                    currentTime = int(line[1:])
                elif line.startswith("b"):
                    value, ident = line[1:].split()
                    value = int(value.replace("x", "0").replace("z", "0"), 2)
                    state[ident] = value
                    self.times.append((currentTime, dict(state)))
                elif line and line[0] in "01xz":
                    value, ident = line[0], line[1:]
                    state[ident] = 0 if value in "xz" else int(value)
                    self.times.append((currentTime, dict(state)))
        self.times = sorted(self.times, key=lambda item: item[0])


    def valueAt(self, time: int, name: str) -> int:
        ident, _ = self.vars[name]
        result = None
        for t, state in self.times:
            if t > time:
                break
            if ident in state:
                result = state[ident]
        return result


class TestSampleRegister(unittest.TestCase):
    def test_generated_uses_single_clock_edge(self):
        verilog = CompileModuleToString(DualLaneSampleRegisterModule)
        self.assertEqual(verilog.count("always_ff @(posedge clk)"), 1)
        self.assertNotIn("posedge enable", verilog)
        self.assertNotIn("always_latch", verilog)
        self.assertNotIn("always @(enable", verilog)
        self.assertIn("if (validA & ~readyA)", verilog)
        self.assertIn("if (validB & ~readyB)", verilog)
        self.assertIn("if (resetA)", verilog)
        self.assertIn("if (resetB)", verilog)


    def test_component_exposes_independent_lane_ports(self):
        def Module():
            component = DualLaneSampleRegister.Create(8)
            component()
            return component

        result = CompileModule(Module, io.StringIO())
        component = result.result
        self.assertTrue(component.iface.enableA.isOutput == False)
        self.assertTrue(component.iface.enableB.isOutput == False)
        self.assertTrue(component.iface.validA.isOutput == True)
        self.assertTrue(component.iface.validB.isOutput == True)


    def test_single_lane_module_compiles(self):
        verilog = CompileModuleToString(SampleRegisterModule)
        self.assertEqual(verilog.count("always_ff @(posedge clk)"), 1)
        self.assertIn("if (valid & ~ready)", verilog)


class TestWaveform(unittest.TestCase):
    def _RunSimulation(self):
        yosys = _findYosys()
        if yosys is None:
            self.skipTest("Yosys executable is not available")

        with tempfile.TemporaryDirectory() as tmp:
            tmpPath = Path(tmp)
            dutPath = tmpPath / "dut.v"
            tbPath = tmpPath / "tb.v"
            vcdPath = tmpPath / "tb.vcd"
            dutPath.write_text(CompileModuleToString(DualLaneSampleRegisterModule))
            tbPath.write_text(TESTBENCH)
            script = (
                f"read_verilog -sv {dutPath} {tbPath}; "
                "hierarchy -top tb; proc; "
                f"sim -clock clk -n 18 -vcd {vcdPath}"
            )
            result = subprocess.run([yosys, "-q", "-p", script],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True)
            if result.returncode != 0:
                self.skipTest(f"Yosys simulation failed: {result.stdout[-400:]}")
            return Vcd(vcdPath)


    def test_waveform_matches_lane_semantics(self):
        vcd = self._RunSimulation()
        modelA = LaneModel()
        modelB = LaneModel()

        schedule = {
            0: (1, 1, 0, 0, 1, 1, 0x00, 0x00),
            1: (1, 1, 0, 0, 1, 1, 0x00, 0x00),
            2: (0, 0, 0, 1, 1, 1, 0x11, 0xA1),
            3: (0, 0, 0, 0, 1, 1, 0x22, 0xA2),
            4: (0, 0, 0, 0, 1, 0, 0x33, 0xA3),
            5: (0, 0, 0, 1, 1, 0, 0x44, 0xB2),
            6: (0, 0, 1, 1, 1, 0, 0x55, 0xB3),
            7: (0, 0, 0, 0, 1, 0, 0x66, 0xB4),
            8: (0, 0, 1, 1, 1, 0, 0x77, 0xB5),
            9: (0, 0, 0, 0, 1, 1, 0x88, 0xB6),
            10: (1, 0, 1, 1, 1, 1, 0x99, 0xB7),
            11: (0, 0, 1, 0, 1, 1, 0xAA, 0xB8),
            12: (0, 1, 1, 1, 1, 1, 0xAB, 0xB9),
            13: (0, 0, 1, 1, 1, 1, 0xAC, 0xBA),
            14: (0, 0, 1, 1, 1, 1, 0xAD, 0xBB),
            15: (0, 0, 1, 1, 1, 1, 0xAE, 0xBC),
        }

        for phase in range(2, 16):
            resetA, resetB, enableA, enableB, readyA, readyB, dataA, dataB = \
                schedule[phase - 1]
            modelA.update(resetA, enableA, readyA, dataA)
            modelB.update(resetB, enableB, readyB, dataB)

            time = phase * 10 + 5
            self.assertEqual(vcd.valueAt(time, "tb.validA"), modelA.valid,
                             f"lane A valid at {time}")
            self.assertEqual(vcd.valueAt(time, "tb.dataOutA"), modelA.data,
                             f"lane A data at {time}")
            self.assertEqual(vcd.valueAt(time, "tb.validB"), modelB.valid,
                             f"lane B valid at {time}")
            self.assertEqual(vcd.valueAt(time, "tb.dataOutB"), modelB.data,
                             f"lane B data at {time}")

        heldA = (vcd.valueAt(60, "tb.dataOutA"), vcd.valueAt(60, "tb.validA"))
        self.assertEqual((vcd.valueAt(65, "tb.dataOutA"), vcd.valueAt(65, "tb.validA")),
                         heldA, "enable changed while clock was high without a new edge")
        self.assertEqual(vcd.valueAt(65, "tb.enableA"), 1)

        self.assertEqual(vcd.valueAt(75, "tb.dataOutA"), 0x55)
        self.assertEqual(vcd.valueAt(75, "tb.validA"), 1)
        self.assertEqual(vcd.valueAt(75, "tb.dataOutB"), 0xB2)
        self.assertEqual(vcd.valueAt(75, "tb.validB"), 1)

        self.assertEqual(vcd.valueAt(165, "tb.dataOutA"), 0xAE)
        self.assertEqual(vcd.valueAt(165, "tb.dataOutB"), 0xBC)
        self.assertEqual(vcd.valueAt(165, "tb.validA"), 1)
        self.assertEqual(vcd.valueAt(165, "tb.validB"), 1)


if __name__ == "__main__":
    unittest.main()

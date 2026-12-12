import os

from ..lib.sim_testcase import SimTestCase


class Test(SimTestCase):
    def test_dut(self):
        self.run_test()

    def test_generated_structure(self):
        # Purely structural checks that do not require a simulator. The export
        # performed during setUp() leaves the generated SystemVerilog in the
        # testcase's run directory.
        run_dir = self.get_run_dir()
        with open(os.path.join(run_dir, "regblock.sv"), encoding="utf-8") as f:
            sv = f.read()

        # Module exposes the mode-constraint error output
        assert "output logic enum_error" in sv

        # The constrained field gets a reserved-encoding detector and a legal
        # membership comparison against both enum members (3 and 4)
        assert "field_combo.r0.mode.enum_err =" in sv
        assert "decoded_wr_data[2:0] == 3'h3" in sv
        assert "decoded_wr_data[2:0] == 3'h4" in sv

        # The error is combined into the bus write-error response
        assert "assign cpuif_wr_err = decoded_err" in sv
        assert "| enum_error" in sv

        # The unchecked encoded field has no constraint logic and keeps legacy
        # behavior
        assert "field_combo.r1.unchecked.enum_err" not in sv

        # A plain register is never touched by the feature
        assert "r2.plain" in sv

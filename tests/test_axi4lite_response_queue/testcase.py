from ..lib.cpuifs.axi4lite import FlatAXI4Lite
from ..lib.sim_testcase import SimTestCase


class ControlledAXI4Lite(FlatAXI4Lite):
    tb_template = "controlled_tb_inst.sv"
    tb_files = []


class Test(SimTestCase):
    cpuif = ControlledAXI4Lite()
    retime_read_fanin = True
    retime_read_response = True
    err_if_bad_addr = True

    def test_dut(self):
        self.run_test()

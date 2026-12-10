import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scratch" / "pystubs"))
sys.path.insert(0, str(ROOT))

import jinja2
from systemrdl import RDLCompiler

from peakrdl_regblock import RegblockExporter
from peakrdl_regblock.udps import ALL_UDPS
from tests.lib.sv_line_anchor import SVLineAnchor
from tests.test_axi4lite_response_queue.testcase import ControlledAXI4Lite


rdlc = RDLCompiler()
for udp in ALL_UDPS:
    rdlc.register_udp(udp)
rdlc.compile_file(str(ROOT / "hdl-src" / "regblock_udps.rdl"))
rdlc.compile_file(str(ROOT / "tests" / "test_axi4lite_response_queue" / "regblock.rdl"))
top = rdlc.elaborate("top", "top")

out = ROOT / "scratch" / "permanent_render"
exporter = RegblockExporter()
exporter.export(
    top,
    str(out),
    module_name="regblock",
    package_name="regblock_pkg",
    cpuif_cls=ControlledAXI4Lite.cpuif_cls,
    retime_read_fanin=True,
    retime_read_response=True,
    err_if_bad_addr=True,
)


class FakeTestCase:
    cpuif = ControlledAXI4Lite()
    timeout_clk_cycles = 5000
    init_hwif_in = True
    clocking_hwif_in = True
    clocking_hwif_out = True


env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(str(ROOT / "tests")),
    undefined=jinja2.StrictUndefined,
    extensions=[SVLineAnchor],
)
template = env.get_template("test_axi4lite_response_queue/tb_template.sv")
tb = template.render(testcase=FakeTestCase(), exporter=exporter)
(out / "tb.sv").write_text(tb, encoding="utf-8")
print(out / "tb.sv")

from pathlib import Path

from systemrdl import RDLCompiler

from peakrdl_regblock import RegblockExporter
from peakrdl_regblock.cpuif.axi4lite import AXI4Lite_Cpuif_flattened
from peakrdl_regblock.udps import ALL_UDPS


ROOT = Path(__file__).resolve().parent
CHECKOUT = ROOT.parent

rdlc = RDLCompiler()
for udp in ALL_UDPS:
    rdlc.register_udp(udp)
rdlc.compile_file(str(CHECKOUT / "hdl-src" / "regblock_udps.rdl"))
rdlc.compile_file(str(CHECKOUT / "tests" / "test_pipelined_cpuif" / "regblock.rdl"))
top = rdlc.elaborate("regblock", "regblock")

out = ROOT / "pipelined_axi"
exporter = RegblockExporter()
exporter.export(
    top,
    str(out),
    module_name="regblock",
    package_name="regblock_pkg",
    cpuif_cls=AXI4Lite_Cpuif_flattened,
    retime_read_fanin=True,
    retime_read_response=True,
)
print(out)

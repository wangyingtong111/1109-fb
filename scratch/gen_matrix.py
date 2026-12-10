from pathlib import Path

from systemrdl import RDLCompiler

from peakrdl_regblock import RegblockExporter
from peakrdl_regblock.cpuif.axi4lite import AXI4Lite_Cpuif, AXI4Lite_Cpuif_flattened
from peakrdl_regblock.udps import ALL_UDPS


ROOT = Path(__file__).resolve().parent
CHECKOUT = ROOT.parent

rdlc = RDLCompiler()
for udp in ALL_UDPS:
    rdlc.register_udp(udp)
rdlc.compile_file(str(CHECKOUT / "hdl-src" / "regblock_udps.rdl"))
rdlc.compile_file(str(ROOT / "repro.rdl"))
top = rdlc.elaborate("repro", "repro")

configs = [
    ("flat_none", AXI4Lite_Cpuif_flattened, False, False),
    ("flat_fanin", AXI4Lite_Cpuif_flattened, True, False),
    ("flat_resp", AXI4Lite_Cpuif_flattened, False, True),
    ("flat_both", AXI4Lite_Cpuif_flattened, True, True),
    ("if_none", AXI4Lite_Cpuif, False, False),
    ("if_fanin", AXI4Lite_Cpuif, True, False),
    ("if_resp", AXI4Lite_Cpuif, False, True),
    ("if_both", AXI4Lite_Cpuif, True, True),
]

for name, cpuif_cls, fanin, response in configs:
    out = ROOT / "matrix" / name
    exporter = RegblockExporter()
    exporter.export(
        top,
        str(out),
        module_name="regblock",
        package_name="regblock_pkg",
        cpuif_cls=cpuif_cls,
        retime_read_fanin=fanin,
        retime_read_response=response,
        err_if_bad_addr=True,
    )
    print(name, "ok")

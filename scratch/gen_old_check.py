from pathlib import Path

from systemrdl import RDLCompiler

from peakrdl_regblock import RegblockExporter
from peakrdl_regblock.cpuif.axi4lite import AXI4Lite_Cpuif_flattened
from peakrdl_regblock.udps import ALL_UDPS


ROOT = Path(__file__).resolve().parent
CHECKOUT = ROOT.parent


class OldAXI4Lite(AXI4Lite_Cpuif_flattened):
    template_path = "old_axi_tmpl/axi4lite_tmpl.sv"


rdlc = RDLCompiler()
for udp in ALL_UDPS:
    rdlc.register_udp(udp)
rdlc.compile_file(str(CHECKOUT / "hdl-src" / "regblock_udps.rdl"))
rdlc.compile_file(str(ROOT / "repro.rdl"))
top = rdlc.elaborate("repro", "repro")

out = ROOT / "old_flat_resp"
exporter = RegblockExporter()
exporter.export(
    top,
    str(out),
    module_name="regblock",
    package_name="regblock_pkg",
    cpuif_cls=OldAXI4Lite,
    retime_read_fanin=False,
    retime_read_response=True,
    err_if_bad_addr=True,
)
print(out)

from pathlib import Path

from systemrdl import RDLCompiler

from peakrdl_regblock import RegblockExporter
from peakrdl_regblock.cpuif.axi4lite import AXI4Lite_Cpuif_flattened
from peakrdl_regblock.udps import ALL_UDPS


ROOT = Path(__file__).resolve().parent
CHECKOUT = ROOT.parent


class SizeOneAXI(AXI4Lite_Cpuif_flattened):
    @property
    def max_outstanding(self) -> int:
        return 1

    @property
    def resp_buffer_size(self) -> int:
        return 1


rdlc = RDLCompiler()
for udp in ALL_UDPS:
    rdlc.register_udp(udp)
rdlc.compile_file(str(CHECKOUT / "hdl-src" / "regblock_udps.rdl"))
rdlc.compile_file(str(ROOT / "repro.rdl"))
top = rdlc.elaborate("repro", "repro")

out = ROOT / "size1"
exporter = RegblockExporter()
exporter.export(
    top,
    str(out),
    module_name="regblock",
    package_name="regblock_pkg",
    cpuif_cls=SizeOneAXI,
    err_if_bad_addr=True,
)
print(out)

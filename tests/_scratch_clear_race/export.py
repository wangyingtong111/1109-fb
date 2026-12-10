import os

from systemrdl import RDLCompiler

from peakrdl_regblock import RegblockExporter
from peakrdl_regblock.cpuif.passthrough import PassthroughCpuif
from peakrdl_regblock.udps import ALL_UDPS


here = os.path.dirname(__file__)
rdlc = RDLCompiler()
for udp in ALL_UDPS:
    rdlc.register_udp(udp)

rdlc.compile_file(os.path.join(here, "..", "..", "hdl-src", "regblock_udps.rdl"))
rdlc.compile_file(os.path.join(here, "regblock.rdl"))
root = rdlc.elaborate()

RegblockExporter().export(root, os.path.join(here, "out"), module_name="regblock", package_name="regblock_pkg")
RegblockExporter().export(
    root,
    os.path.join(here, "out_pt"),
    module_name="regblock",
    package_name="regblock_pkg",
    cpuif_cls=PassthroughCpuif,
)

from pathlib import Path

from systemrdl import RDLCompiler

from peakrdl_regblock import RegblockExporter
from peakrdl_regblock.cpuif.axi4lite import AXI4Lite_Cpuif_flattened
from peakrdl_regblock.udps import ALL_UDPS


ROOT = Path(__file__).resolve().parent
OUT = ROOT / "build"
RDL_FILE = ROOT / "repro.rdl"

RDL_FILE.write_text(r"""
addrmap repro {
    default regwidth = 32;
    default accesswidth = 32;
    default sw = rw;
    default hw = na;

    reg {
        field {
            sw = rw;
            hw = na;
        } value[31:0] = 0;
    } data @ 0x00;

    reg {
        field {
            sw = rw;
            hw = na;
            onread = rclr;
        } consume[31:0] = 0xAAAAAAAA;
    } side_effect @ 0x04;

    reg {
        field {
            sw = r;
            hw = na;
        } constant[31:0] = 0x12345678;
    } readonly_reg @ 0x08;
};
""", encoding="utf-8")

rdlc = RDLCompiler()
for udp in ALL_UDPS:
    rdlc.register_udp(udp)
rdlc.compile_file(str(ROOT.parent / "hdl-src" / "regblock_udps.rdl"))
rdlc.compile_file(str(RDL_FILE))
top = rdlc.elaborate("repro", "repro")

exporter = RegblockExporter()
exporter.export(
    top,
    str(OUT),
    module_name="regblock",
    package_name="regblock_pkg",
    cpuif_cls=AXI4Lite_Cpuif_flattened,
    retime_read_fanin=True,
    retime_read_response=True,
    err_if_bad_addr=True,
)
print(OUT)

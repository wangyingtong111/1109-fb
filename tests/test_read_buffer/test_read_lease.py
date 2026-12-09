from pathlib import Path

from systemrdl import RDLCompiler

from peakrdl_regblock import RegblockExporter
from peakrdl_regblock.cpuif.passthrough import PassthroughCpuif
from peakrdl_regblock.udps import ALL_UDPS


TEST_DIR = Path(__file__).resolve().parent
REPO_ROOT = TEST_DIR.parents[1]


def _export_read_buffer(tmp_path: Path) -> str:
    output_dir = tmp_path / "generated"
    output_dir.mkdir()

    compiler = RDLCompiler()
    for udp in ALL_UDPS:
        compiler.register_udp(udp)
    compiler.compile_file(str(REPO_ROOT / "hdl-src" / "regblock_udps.rdl"))
    compiler.compile_file(str(TEST_DIR / "regblock.rdl"))
    root = compiler.elaborate()

    RegblockExporter().export(
        root,
        str(output_dir),
        cpuif_cls=PassthroughCpuif,
        module_name="block_under_test",
        package_name="block_pkg",
    )
    return (output_dir / "block_under_test.sv").read_text(encoding="utf-8")


def test_reg1_uses_two_independent_lease_snapshots(tmp_path: Path) -> None:
    rtl = _export_read_buffer(tmp_path)

    assert "logic [31:0] rlease_reg1_data [0:1];" in rtl
    assert "logic [3:0] rlease_reg1_mask [0:1];" in rtl
    assert "logic [3:0] rlease_reg1_upper_strobe;" in rtl
    assert "logic [3:0] rlease_reg1_next_head_mask;" in rtl
    assert "logic [1:0] rlease_reg1_valid;" in rtl
    assert "logic rlease_reg1_oldest;" in rtl
    assert "assign rlease_reg1_low_full =" in rtl

    assert "rlease_reg1_data[rlease_reg1_oldest][15:8]" in rtl
    assert "rlease_reg1_data[rlease_reg1_oldest][23:16]" in rtl
    assert "rlease_reg1_data[rlease_reg1_oldest][31:24]" in rtl

    assert "rbuf_storage.reg1.data" not in rtl
    assert "rbuf_storage.g1_r1.data" in rtl


def test_reversed_wide_reg1_msb0_uses_lease_snapshots(tmp_path: Path) -> None:
    rtl = _export_read_buffer(tmp_path)

    assert "logic [31:0] rlease_reg1_msb0_data [0:1];" in rtl
    assert "rlease_reg1_msb0_data[rlease_reg1_msb0_oldest][15:8]" in rtl
    assert "rlease_reg1_msb0_data[rlease_reg1_msb0_oldest][23:16]" in rtl
    assert "rlease_reg1_msb0_data[rlease_reg1_msb0_oldest][31:24]" in rtl
    assert "rbuf_storage.reg1_msb0.data" not in rtl

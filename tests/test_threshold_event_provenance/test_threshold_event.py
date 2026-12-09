import subprocess
import sys
import shutil
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent
REPO_ROOT = TEST_DIR.parents[1]
VERIFY_SCRIPT = TEST_DIR / "verify_threshold_events.py"
RDL_FILE = TEST_DIR / "threshold_integration.rdl"
UDP_FILE = REPO_ROOT / "hdl-src" / "regblock_udps.rdl"


def test_threshold_event_ledger_end_to_end() -> None:
    result = subprocess.run(
        [sys.executable, "-B", str(VERIFY_SCRIPT)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    print(result.stdout)
    if result.stderr:
        print(result.stderr, file=sys.stderr)
    assert result.returncode == 0, result.stderr
    assert "THRESHOLD_EVENT_TEST_PASS checks=106" in result.stdout
    assert "THRESHOLD_EVENT_DEPTH3_PASS" in result.stdout
    assert "THRESHOLD_INTEGRATION_TEST_PASS checks=44" in result.stdout
    assert "THRESHOLD_EVENT_VERIFICATION_PASS" in result.stdout


def test_threshold_event_feature_disabled_by_default() -> None:
    from systemrdl import RDLCompiler

    from peakrdl_regblock import RegblockExporter
    from peakrdl_regblock.cpuif.passthrough import PassthroughCpuif
    from peakrdl_regblock.udps import ALL_UDPS

    compiler = RDLCompiler()
    for udp in ALL_UDPS:
        compiler.register_udp(udp)
    compiler.compile_file(str(UDP_FILE))
    compiler.compile_file(str(RDL_FILE))
    top = compiler.elaborate()

    output_dir = TEST_DIR / "run.out" / "default_pytest"
    shutil.rmtree(output_dir, ignore_errors=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    RegblockExporter().export(
        top,
        str(output_dir),
        cpuif_cls=PassthroughCpuif,
        module_name="threshold_default_block",
        package_name="threshold_default_pkg",
        address_width=8,
    )

    block_text = (output_dir / "threshold_default_block.sv").read_text(encoding="utf-8")
    assert "tev_ack" not in block_text
    assert "threshold_event_ledger" not in block_text
    assert "s_cpuif_wr_ack" in block_text
    assert "incrthreshold" in block_text


def test_multi_counter_threshold_channels_export() -> None:
    from systemrdl import RDLCompiler

    from peakrdl_regblock import RegblockExporter
    from peakrdl_regblock.cpuif.passthrough import PassthroughCpuif
    from peakrdl_regblock.udps import ALL_UDPS

    multi_rdl = REPO_ROOT / "tests" / "test_counter_threshold" / "regblock.rdl"
    output_dir = TEST_DIR / "run.out" / "multi_export_pytest"
    shutil.rmtree(output_dir, ignore_errors=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    compiler = RDLCompiler()
    for udp in ALL_UDPS:
        compiler.register_udp(udp)
    compiler.compile_file(str(UDP_FILE))
    compiler.compile_file(str(multi_rdl))
    top = compiler.elaborate()

    RegblockExporter().export(
        top,
        str(output_dir),
        cpuif_cls=PassthroughCpuif,
        module_name="multi_threshold_block",
        package_name="multi_threshold_pkg",
        threshold_event_provenance=True,
        threshold_event_depth=4,
    )

    block_text = (output_dir / "multi_threshold_block.sv").read_text(encoding="utf-8")
    assert block_text.count("assign tev_mon_count_value[") == 6
    assert ".LOWER_CHANNEL(6'b101010)" in block_text
    assert "threshold_event_ledger #" in block_text

import shutil
import subprocess
from types import SimpleNamespace

import pytest

from myhdl import Signal, Simulation, ResetSignal, intbv, delay, now, StopSimulation

from boundary_recorder import (
    BoundaryRecordRecorder,
    STATUS_ACCEPTED,
    STATUS_IDLE,
    STATUS_INCOMPLETE,
    STATUS_NOT_ACCEPTED,
    STATUS_PENDING,
)


CLOCK_HALF_PERIOD = 5
DATA_WIDTH = 8
RECORD_WIDTH = 2 * DATA_WIDTH
HISTORY_DEPTH = 8


def packed(high, low):
    return (high << DATA_WIDTH) | low


def make_signals():
    return SimpleNamespace(
        clk=Signal(bool(0)),
        reset=ResetSignal(1, active=1, isasync=False),
        pause=Signal(bool(0)),
        first=Signal(intbv(0)[DATA_WIDTH:]),
        second=Signal(intbv(0)[DATA_WIDTH:]),
        first_valid=Signal(bool(0)),
        second_valid=Signal(bool(0)),
        accept=Signal(bool(1)),
        boundary=Signal(bool(0)),
        report_valid=Signal(bool(0)),
        report_status=Signal(intbv(0, min=0, max=5)),
        record_valid=Signal(bool(0)),
        last_record=Signal(intbv(0)[RECORD_WIDTH:]),
        stored_count=Signal(intbv(0, min=0, max=HISTORY_DEPTH + 1)),
        accepted_count=Signal(intbv(0)[16:]),
        rejected_count=Signal(intbv(0)[16:]),
    )


def run_scenario(sample_period=4, sample_on_negedge=False, chunked=False,
                  trace_directory=None):
    sig = make_signals()
    reports = []
    observations = []

    dut = BoundaryRecordRecorder(
        sig.clk, sig.reset, sig.pause,
        sig.first, sig.second,
        sig.first_valid, sig.second_valid, sig.accept,
        sig.boundary, sig.report_valid, sig.report_status,
        sig.record_valid, sig.last_record,
        sig.stored_count, sig.accepted_count, sig.rejected_count,
        sample_period=sample_period,
        data_width=DATA_WIDTH,
        history_depth=HISTORY_DEPTH,
        sample_on_negedge=sample_on_negedge,
    )

    if trace_directory is not None:
        dut.config_sim(
            trace=True,
            directory=str(trace_directory),
            filename="boundary_recorder",
        )

    drive_edge = sig.clk.negedge if not sample_on_negedge else sig.clk.posedge

    def clock_generator():
        while True:
            yield delay(CLOCK_HALF_PERIOD)
            sig.clk.next = not sig.clk

    def monitor():
        while True:
            yield sig.report_valid.posedge
            reports.append({
                "time": now(),
                "status": int(sig.report_status),
                "last": int(sig.last_record),
                "stored": int(sig.stored_count),
                "accepted": int(sig.accepted_count),
                "rejected": int(sig.rejected_count),
                "boundary": int(sig.boundary),
            })

    def stimulus():
        sig.reset.next = 1
        sig.pause.next = 0
        sig.first_valid.next = 0
        sig.second_valid.next = 0
        sig.accept.next = 1
        sig.first.next = 0
        sig.second.next = 0

        yield delay(30)
        sig.reset.next = 0

        for index in range(3):
            yield drive_edge
            sig.first.next = 0x10 + index
            sig.second.next = 0x40 + index
            sig.first_valid.next = 1
            sig.second_valid.next = 1
            sig.accept.next = 1
            yield sig.report_valid.posedge

        yield drive_edge
        sig.first.next = 0x5A
        sig.second.next = 0xA5
        sig.first_valid.next = 1
        sig.second_valid.next = 1
        sig.accept.next = 1
        for _ in range(3):
            yield sig.report_valid.posedge

        yield drive_edge
        sig.first.next = 0x11
        sig.second.next = 0x22
        sig.first_valid.next = 1
        sig.second_valid.next = 0
        sig.accept.next = 1
        yield sig.report_valid.posedge

        yield drive_edge
        sig.first.next = 0x33
        sig.second.next = 0x44
        sig.first_valid.next = 1
        sig.second_valid.next = 1
        sig.accept.next = 0
        yield sig.report_valid.posedge

        yield drive_edge
        sig.accept.next = 1
        sig.first.next = 0x33
        sig.second.next = 0xCC
        yield sig.report_valid.posedge

        yield drive_edge
        observations.append((
            "before_pause", int(sig.stored_count),
            int(sig.accepted_count), int(sig.last_record),
        ))
        sig.pause.next = 1
        sig.first.next = 0xFF
        sig.second.next = 0xFF
        sig.first_valid.next = 1
        sig.second_valid.next = 1
        sig.accept.next = 1

        yield delay(120)
        observations.append((
            "during_pause", int(sig.stored_count),
            int(sig.accepted_count), int(sig.last_record),
        ))

        sig.pause.next = 0
        yield drive_edge
        sig.first.next = 0x77
        sig.second.next = 0x88
        sig.first_valid.next = 1
        sig.second_valid.next = 1
        sig.accept.next = 1
        yield sig.report_valid.posedge
        observations.append((
            "after_pause", int(sig.stored_count),
            int(sig.accepted_count), int(sig.last_record),
        ))

        yield delay(20)
        raise StopSimulation

    simulation = Simulation(dut, clock_generator(), stimulus(), monitor())
    if chunked:
        while simulation.run(duration=17, quiet=1):
            pass
    else:
        simulation.run(quiet=1)

    return {"reports": reports, "observations": observations}


EXPECTED_STATUSES = [
    STATUS_ACCEPTED, STATUS_ACCEPTED, STATUS_ACCEPTED,
    STATUS_ACCEPTED, STATUS_ACCEPTED, STATUS_ACCEPTED,
    STATUS_INCOMPLETE, STATUS_NOT_ACCEPTED,
    STATUS_ACCEPTED, STATUS_ACCEPTED,
]

EXPECTED_LAST_RECORDS = [
    packed(0x40, 0x10), packed(0x41, 0x11), packed(0x42, 0x12),
    packed(0xA5, 0x5A), packed(0xA5, 0x5A), packed(0xA5, 0x5A),
    packed(0xA5, 0x5A), packed(0xA5, 0x5A),
    packed(0xCC, 0x33), packed(0x88, 0x77),
]

EXPECTED_ACCEPTED_COUNTS = [1, 2, 3, 4, 5, 6, 6, 6, 7, 8]
EXPECTED_STORED_COUNTS = [1, 2, 3, 4, 5, 6, 6, 6, 7, 8]
EXPECTED_REJECTED_COUNTS = [0, 0, 0, 0, 0, 0, 1, 2, 2, 2]


@pytest.mark.parametrize("sample_period,sample_on_negedge", [
    (4, False),
    (8, False),
    (4, True),
    (8, True),
])
def test_boundary_acceptance_timing_and_pause(sample_period, sample_on_negedge):
    result = run_scenario(sample_period, sample_on_negedge)
    reports = result["reports"]

    assert len(reports) == len(EXPECTED_STATUSES)
    assert [report["status"] for report in reports] == EXPECTED_STATUSES
    assert [report["last"] for report in reports] == EXPECTED_LAST_RECORDS
    assert [report["accepted"] for report in reports] == EXPECTED_ACCEPTED_COUNTS
    assert [report["stored"] for report in reports] == EXPECTED_STORED_COUNTS
    assert [report["rejected"] for report in reports] == EXPECTED_REJECTED_COUNTS
    assert all(report["boundary"] == 1 for report in reports)

    times = [report["time"] for report in reports]
    expected_interval = sample_period * 2 * CLOCK_HALF_PERIOD
    assert all(times[index + 1] - times[index] == expected_interval
               for index in range(8))

    assert result["observations"] == [
        ("before_pause", 7, 7, packed(0xCC, 0x33)),
        ("during_pause", 7, 7, packed(0xCC, 0x33)),
        ("after_pause", 8, 8, packed(0x88, 0x77)),
    ]


def test_chunked_simulation_matches_single_run():
    single = run_scenario(sample_period=4, chunked=False)
    chunked = run_scenario(sample_period=4, chunked=True)
    assert chunked["reports"] == single["reports"]
    assert chunked["observations"] == single["observations"]


def test_staggered_inputs_in_one_period_share_boundary():
    sig = make_signals()
    reports = []
    dut = BoundaryRecordRecorder(
        sig.clk, sig.reset, sig.pause,
        sig.first, sig.second,
        sig.first_valid, sig.second_valid, sig.accept,
        sig.boundary, sig.report_valid, sig.report_status,
        sig.record_valid, sig.last_record,
        sig.stored_count, sig.accepted_count, sig.rejected_count,
        sample_period=4, history_depth=HISTORY_DEPTH,
    )

    def clock_generator():
        while True:
            yield delay(CLOCK_HALF_PERIOD)
            sig.clk.next = not sig.clk

    def monitor():
        while True:
            yield sig.report_valid.posedge
            reports.append((now(), int(sig.report_status), int(sig.last_record),
                            int(sig.stored_count)))

    def stimulus():
        yield delay(30)
        sig.reset.next = 0
        yield sig.clk.negedge
        sig.first.next = 0x01
        sig.second.next = 0x02
        sig.first_valid.next = 1
        sig.second_valid.next = 1
        yield sig.report_valid.posedge

        yield sig.clk.negedge
        sig.first.next = 0x12
        sig.first_valid.next = 1
        yield delay(3)
        sig.second.next = 0x34
        sig.second_valid.next = 1
        yield sig.report_valid.posedge

        yield delay(20)
        raise StopSimulation

    Simulation(dut, clock_generator(), stimulus(), monitor()).run(quiet=1)
    assert [item[1] for item in reports] == [STATUS_ACCEPTED, STATUS_ACCEPTED]
    assert [item[2] for item in reports] == [
        packed(0x02, 0x01), packed(0x34, 0x12),
    ]
    assert [item[3] for item in reports] == [1, 2]


def test_vcd_waveform_final_value_matches_reported_result(tmp_path):
    result = run_scenario(trace_directory=tmp_path)
    vcd_path = tmp_path / "boundary_recorder.vcd"
    assert vcd_path.exists()

    lines = vcd_path.read_text(encoding="utf-8", errors="replace").splitlines()
    code = None
    for line in lines:
        fields = line.split()
        if len(fields) >= 5 and fields[0] == "$var" and fields[4] == "last_record":
            code = fields[3]
            break
    assert code is not None

    waveform_values = []
    for line in lines:
        fields = line.split()
        if fields and fields[-1] == code and fields[0].startswith("b"):
            waveform_values.append(fields[0][1:])

    expected_final = format(result["reports"][-1]["last"], f"0{RECORD_WIDTH}b")
    assert waveform_values[-1] == expected_final


def test_transient_changes_between_boundaries_do_not_accept():
    sig = make_signals()
    reports = []
    dut = BoundaryRecordRecorder(
        sig.clk, sig.reset, sig.pause,
        sig.first, sig.second,
        sig.first_valid, sig.second_valid, sig.accept,
        sig.boundary, sig.report_valid, sig.report_status,
        sig.record_valid, sig.last_record,
        sig.stored_count, sig.accepted_count, sig.rejected_count,
        sample_period=4, history_depth=HISTORY_DEPTH,
    )

    def clock_generator():
        while True:
            yield delay(CLOCK_HALF_PERIOD)
            sig.clk.next = not sig.clk

    def monitor():
        while True:
            yield sig.report_valid.posedge
            reports.append((now(), int(sig.report_status), int(sig.last_record)))

    def stimulus():
        yield delay(30)
        sig.reset.next = 0
        yield sig.clk.negedge
        sig.first.next = 0x11
        sig.second.next = 0x22
        sig.first_valid.next = 1
        sig.second_valid.next = 1
        yield sig.report_valid.posedge

        yield sig.clk.negedge
        sig.first_valid.next = 0
        sig.first.next = 0x00
        yield delay(2)
        sig.first_valid.next = 1
        sig.first.next = 0x33

        yield sig.report_valid.posedge

        yield delay(20)
        raise StopSimulation

    Simulation(dut, clock_generator(), stimulus(), monitor()).run(quiet=1)
    assert len(reports) == 2
    assert [status for _, status, _ in reports] == [
        STATUS_ACCEPTED, STATUS_ACCEPTED,
    ]
    assert [value for _, _, value in reports] == [
        packed(0x22, 0x11), packed(0x22, 0x33),
    ]
    assert reports[1][0] - reports[0][0] == 4 * 2 * CLOCK_HALF_PERIOD


def test_verilog_conversion_is_latch_free(tmp_path):
    sig = make_signals()
    dut = BoundaryRecordRecorder(
        sig.clk, sig.reset, sig.pause,
        sig.first, sig.second,
        sig.first_valid, sig.second_valid, sig.accept,
        sig.boundary, sig.report_valid, sig.report_status,
        sig.record_valid, sig.last_record,
        sig.stored_count, sig.accepted_count, sig.rejected_count,
        sample_period=4, history_depth=HISTORY_DEPTH,
    )

    output = dut.convert(
        hdl="Verilog",
        path=str(tmp_path),
        name="BoundaryRecordRecorder",
        testbench=False,
    )
    assert output is not None

    verilog_path = tmp_path / "BoundaryRecordRecorder.v"
    source = verilog_path.read_text(encoding="utf-8")
    assert "always @(posedge clk)" in source
    assert "always @*" not in source
    assert "latch" not in source.lower()
    assert "module BoundaryRecordRecorder" in source

    yosys = shutil.which("yosys")
    if yosys is not None:
        yosys_command = (
            f"read_verilog {verilog_path.as_posix()}; "
            "hierarchy -top BoundaryRecordRecorder; "
            "proc; opt; stat"
        )
        result = subprocess.run(
            [yosys, "-p", yosys_command],
            check=False, capture_output=True, text=True,
        )
        assert result.returncode == 0, result.stderr
        assert "$dlatch" not in result.stdout + result.stderr
        return

    iverilog = shutil.which("iverilog")
    if iverilog is None:
        pytest.skip("Neither Yosys nor Icarus Verilog is available")

    compiled = tmp_path / "BoundaryRecordRecorder.o"
    result = subprocess.run(
        [iverilog, "-o", str(compiled), str(verilog_path)],
        check=False, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert compiled.exists()


def test_status_constants_are_distinct():
    assert len({STATUS_IDLE, STATUS_PENDING, STATUS_ACCEPTED,
                STATUS_INCOMPLETE, STATUS_NOT_ACCEPTED}) == 5

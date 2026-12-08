import pytest

from myhdl import (
    Simulation,
    Signal,
    StopSimulation,
    TristateSignal,
    delay,
    instance,
)
from myhdl._block import block
from myhdl._intbv import intbv
from myhdl.multi_source_pin import (
    FULL_DRIVE_STATES,
    OPEN_DRAIN_STATES,
    PinDriveState,
    PinPortConfig,
    check_waveform_trace,
    diagnose_drive_states,
    exhaustive_model_check,
    low_duration_ticks,
    low_runs,
    multi_source_open_drain_pin,
    phase_swapped_trace,
    required_two_source_trace,
    resolve_drive_states,
    resolve_open_drain,
    single_source_open_drain_pin,
)


def run_python_waveform(trace, source_count=2):
    requests = Signal(intbv(0)[source_count:])
    reset_mask = Signal(intbv(0)[source_count:])
    pin = TristateSignal(True)
    controller_mask = Signal(intbv(0)[source_count:])
    records = []

    @block
    def bench():
        dut = multi_source_open_drain_pin(
            requests, reset_mask, pin, controller_mask
        )

        @instance
        def stimulus():
            for sample in trace:
                requests.next = int(sample["requests"])
                reset_mask.next = int(sample.get("reset_mask", 0))
                yield delay(1)
                pin_value = pin.val
                records.append(
                    {
                        "time": int(sample["time"]),
                        "requests": int(requests.val),
                        "reset_mask": int(reset_mask.val),
                        "controller_mask": int(controller_mask.val),
                        "pin_level": 1 if pin_value is None else int(pin_value),
                    }
                )
            raise StopSimulation

        return dut, stimulus

    Simulation(bench()).run()
    return records


def test_open_drain_truth_table_and_source_reset():
    config = PinPortConfig.open_drain(2)
    expected = {
        (0b00, 0b00): (1, 0, ()),
        (0b01, 0b00): (0, 0b01, (0,)),
        (0b10, 0b00): (0, 0b10, (1,)),
        (0b11, 0b00): (0, 0b11, (0, 1)),
        (0b11, 0b01): (0, 0b10, (1,)),
        (0b11, 0b10): (0, 0b01, (0,)),
        (0b01, 0b01): (1, 0, ()),
        (0b10, 0b10): (1, 0, ()),
    }
    for (requests, reset_mask), (level, mask, owners) in expected.items():
        resolution = resolve_open_drain(requests, reset_mask, config)
        assert resolution.pin_level == level
        assert resolution.controller_mask == mask
        assert resolution.active_sources == owners


@pytest.mark.parametrize("source_count", [1, 2, 3, 4])
def test_exhaustive_model_check_all_combinations(source_count):
    report = exhaustive_model_check(source_count)
    assert report.ok, report.violations[:5]
    assert report.observations == 4 ** source_count


def test_permuted_source_labels_preserve_level_and_map_mask():
    config = PinPortConfig.open_drain(3)
    order = (2, 0, 1)
    for requests in range(1 << 3):
        for reset_mask in range(1 << 3):
            original = resolve_open_drain(requests, reset_mask, config)
            permuted_requests = sum(
                ((requests >> old) & 1) << new for new, old in enumerate(order)
            )
            permuted_reset = sum(
                ((reset_mask >> old) & 1) << new for new, old in enumerate(order)
            )
            permuted = resolve_open_drain(
                permuted_requests, permuted_reset, config
            )
            assert permuted.pin_level == original.pin_level
            assert permuted.active_sources == tuple(
                new
                for new, old in enumerate(order)
                if original.controller_mask >> old & 1
            )


def test_required_waveform_contains_all_required_scenes():
    trace = required_two_source_trace()
    by_time = {sample["time"]: sample for sample in trace}

    assert by_time[2]["requests"] == 0b11
    assert by_time[3]["requests"] == 0b11
    assert by_time[4]["requests"] == 0b10
    assert resolve_open_drain(by_time[4]).pin_level == 0
    assert by_time[5]["requests"] == 0b00
    assert resolve_open_drain(by_time[5]).pin_level == 1

    assert by_time[6]["requests"] == 0b00
    assert by_time[6]["reset_mask"] == 0b11
    idle_reset = resolve_open_drain(
        by_time[6]["requests"], by_time[6]["reset_mask"]
    )
    assert idle_reset.pin_level == 1
    assert idle_reset.controller_mask == 0

    assert by_time[8]["requests"] == 0b11
    assert by_time[9]["reset_mask"] == 0b01
    reset_cuts_a = resolve_open_drain(
        by_time[9]["requests"], by_time[9]["reset_mask"]
    )
    assert reset_cuts_a.pin_level == 0
    assert reset_cuts_a.controller_mask == 0b10

    assert by_time[11]["requests"] == 0b10
    assert by_time[12]["requests"] == 0b01
    handoff = resolve_open_drain(by_time[12])
    assert handoff.pin_level == 0
    assert handoff.controller_mask == 0b01

    report = check_waveform_trace(trace, PinPortConfig.open_drain(2))
    assert report.ok, report.violations
    assert report.observations == len(trace)


def test_checker_does_not_misclassify_active_observation_as_idle():
    trace = [
        {"time": 0, "requests": 0b00, "pin_level": 1, "controller_mask": 0},
        {"time": 1, "requests": 0b01, "pin_level": 0, "controller_mask": 0b01},
        {"time": 2, "requests": 0b11, "pin_level": 0, "controller_mask": 0b11},
    ]
    assert check_waveform_trace(trace).ok

    false_idle = [dict(trace[1], pin_level=1, idle=True)]
    report = check_waveform_trace(false_idle)
    assert not report.ok
    assert any("observed pin 1 != expected 0" in item for item in report.violations)
    assert any("idle=True is wrong" in item for item in report.violations)

    false_mask = [dict(trace[2], controller_mask=0)]
    report = check_waveform_trace(false_mask)
    assert not report.ok
    assert any("controller mask" in item for item in report.violations)

    false_release_idle = [
        {"time": 0, "requests": 0, "pin_level": 1, "controller_mask": 0, "idle": False}
    ]
    report = check_waveform_trace(false_release_idle)
    assert not report.ok
    assert any("idle=False is wrong" in item for item in report.violations)


def test_phase_swapped_waveform_has_order_independent_low_duration():
    original = required_two_source_trace()
    swapped = phase_swapped_trace()
    config = PinPortConfig.open_drain(2)

    assert check_waveform_trace(original, config).ok
    assert check_waveform_trace(swapped, config).ok

    original_levels = [
        resolve_open_drain(sample["requests"], sample.get("reset_mask"), config).pin_level
        for sample in original
    ]
    swapped_levels = [
        resolve_open_drain(sample["requests"], sample.get("reset_mask"), config).pin_level
        for sample in swapped
    ]
    assert original_levels == swapped_levels
    assert low_duration_ticks(original) == low_duration_ticks(swapped) == 9
    assert low_runs(original) == low_runs(swapped) == [(1, 5), (8, 13)]

    swapped_owners = [
        resolve_open_drain(sample["requests"], sample.get("reset_mask"), config).active_sources
        for sample in swapped
    ]
    assert swapped_owners[1] == (1,)
    assert swapped_owners[4] == (0,)
    assert swapped_owners[9] == (0,)
    assert swapped_owners[12] == (1,)


def test_python_simulation_matches_resolved_waveform():
    trace = required_two_source_trace()
    records = run_python_waveform(trace)
    report = check_waveform_trace(records, PinPortConfig.open_drain(2))
    assert report.ok, report.violations

    by_time = {record["time"]: record for record in records}
    assert by_time[2]["pin_level"] == 0
    assert by_time[2]["controller_mask"] == 0b11
    assert by_time[4]["pin_level"] == 0
    assert by_time[4]["controller_mask"] == 0b10
    assert by_time[5]["pin_level"] == 1
    assert by_time[6]["pin_level"] == 1
    assert by_time[9]["pin_level"] == 0
    assert by_time[9]["controller_mask"] == 0b10
    assert by_time[12]["pin_level"] == 0
    assert by_time[12]["controller_mask"] == 0b01
    assert by_time[13]["pin_level"] == 1


def test_open_drain_diagnostics_use_only_allowed_states():
    report = check_waveform_trace(
        required_two_source_trace(), PinPortConfig.open_drain(2)
    )
    assert report.ok
    assert len(report.diagnostics) == 4
    allowed = {"release", "pull_low"}
    for diagnostic in report.diagnostics:
        assert diagnostic.kind == "shared_open_drain_control"
        assert set(diagnostic.drive_states) <= allowed
        assert set(diagnostic.allowed_states) == allowed
        assert all(state in allowed for state in diagnostic.drive_states)


def test_open_drain_config_is_consumer_choice_and_rejects_pull_high():
    config = PinPortConfig.open_drain(2)
    assert config.open_drain_only
    assert config.allowed_states == OPEN_DRAIN_STATES
    with pytest.raises(ValueError, match="allowed states"):
        resolve_drive_states(
            [PinDriveState.PULL_HIGH, PinDriveState.RELEASE], config
        )

    full_config = PinPortConfig.full_drive(2)
    assert not full_config.open_drain_only
    assert full_config.allowed_states == FULL_DRIVE_STATES


def test_configured_conflict_diagnostic_is_bounded_by_port_states():
    config = PinPortConfig.full_drive(2)
    resolution = resolve_drive_states(
        [PinDriveState.PULL_LOW, PinDriveState.PULL_HIGH], config
    )
    assert resolution.conflict
    assert resolution.conflicting_sources == (0, 1)

    diagnostics = diagnose_drive_states(
        3, [PinDriveState.PULL_LOW, PinDriveState.PULL_HIGH], config
    )
    assert len(diagnostics) == 1
    diagnostic = diagnostics[0]
    assert diagnostic.kind == "drive_state_conflict"
    assert diagnostic.controllers == (0, 1)
    assert diagnostic.drive_states == ("pull_low", "pull_high")
    assert set(diagnostic.allowed_states) == {
        "release",
        "pull_low",
        "pull_high",
    }


def test_legacy_single_driver_open_drain_port_remains_available():
    request = Signal(False)
    pin = TristateSignal(True)

    @block
    def bench():
        driver = single_source_open_drain_pin(request, pin)

        @instance
        def stimulus():
            assert pin.val is None
            request.next = True
            yield delay(1)
            assert pin.val == 0
            request.next = False
            yield delay(1)
            assert pin.val is None
            raise StopSimulation

        return driver, stimulus

    Simulation(bench()).run()

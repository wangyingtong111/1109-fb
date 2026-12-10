import sys
from pathlib import Path

import pytest

import pyxhdl as X
from pyxhdl import CodeGen, Emitter, create_globals

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from offset_correction import OffsetCorrection, OffsetCorrectionModel


def make_model(step=4, width=16):
    return OffsetCorrectionModel(width=width, max_step=step)


def advance(model, count, **kwargs):
    samples = []
    for _ in range(count):
        samples.append(model.tick(**kwargs))
    return samples


def run_to_arrival(model, target, valid_first=True, max_ticks=10000):
    first = model.tick(target=target, valid=valid_first)
    samples = [first]
    while not model.arrived and len(samples) < max_ticks:
        samples.append(model.tick())
    assert model.arrived
    return samples


@pytest.mark.parametrize("target", [-5, -4, -3, 3, 4, 5])
def test_final_step_margin_less_equal_greater(target):
    step = 4
    model = make_model(step=step)
    samples = run_to_arrival(model, target)

    assert samples[0].accepted is True
    assert samples[0].arrived is False
    assert samples[0].offset == 0

    for previous, current in zip(samples, samples[1:]):
        assert abs(current.offset - previous.offset) <= step

    arrival_indexes = [index for index, sample in enumerate(samples) if sample.arrived]
    assert len(arrival_indexes) == 1
    arrival = samples[arrival_indexes[0]]
    assert arrival.offset == target
    assert arrival.busy is False

    stable = model.tick()
    assert stable.offset == target
    assert stable.arrived is False
    assert stable.busy is False


def test_reverse_after_upward_target_has_no_long_old_direction_run():
    model = make_model(step=4)
    model.tick(target=20, valid=True)
    assert model.tick().offset == 4
    assert model.tick().offset == 8

    change = model.tick(target=-12, valid=True)
    assert change.accepted is True
    assert change.offset == 12
    assert change.arrived is False

    trajectory = [change]
    for _ in range(12):
        trajectory.append(model.tick())

    offsets = [sample.offset for sample in trajectory]
    assert offsets[0] == 12
    assert offsets[1:] == sorted(offsets[1:], reverse=True)
    assert offsets[-1] == -12
    assert sum(1 for sample in trajectory if sample.arrived) == 1


def test_full_scale_reversal_has_no_signed_wrap():
    model = make_model(step=1000)
    negative = run_to_arrival(model, -32768)
    assert negative[-1].offset == -32768
    assert all(-32768 <= sample.offset <= 32767 for sample in negative)

    collision = model.tick(target=32767, valid=True)
    assert collision.accepted is True
    assert collision.offset == -32768

    positive = [collision]
    while not model.arrived and len(positive) < 1000:
        positive.append(model.tick())

    assert positive[-1].offset == 32767
    assert model.arrived is True
    assert all(-32768 <= sample.offset <= 32767 for sample in positive)
    assert sum(sample.arrived for sample in positive) == 1


def test_old_arrival_and_new_accept_in_same_cycle_are_distinct():
    model = make_model(step=4)
    model.tick(target=8, valid=True)
    assert model.tick().offset == 4

    collision = model.tick(target=-8, valid=True)
    assert collision.offset == 8
    assert collision.arrived is True
    assert collision.accepted is True
    assert collision.busy is True
    assert model.goal == -8

    following = advance(model, 6)
    assert [sample.offset for sample in following[:4]] == [4, 0, -4, -8]
    assert following[3].arrived is True
    assert following[4].arrived is False
    assert sum(sample.arrived for sample in following) == 1


def test_pause_blocks_acceptance_and_holds_progress():
    model = make_model(step=4)
    model.tick(target=20, valid=True)
    assert model.tick().offset == 4
    assert model.tick().offset == 8

    rejected = model.tick(target=99, valid=True, pause=True)
    assert rejected.accepted is False
    assert rejected.arrived is False
    assert rejected.busy is True
    assert rejected.offset == 8
    assert model.goal == 20

    paused = advance(model, 2, pause=True)
    assert all(sample.offset == 8 and sample.busy and not sample.arrived for sample in paused)

    resumed = model.tick()
    assert resumed.offset == 12
    assert resumed.arrived is False

    samples = advance(model, 6)
    assert samples[-1].offset == 20
    assert sum(sample.arrived for sample in samples) == 1
    assert any(sample.offset == 20 and sample.arrived for sample in samples)
    assert samples[-1].arrived is False


def test_pause_can_postpone_final_arrival_to_resume():
    model = make_model(step=4)
    model.tick(target=4, valid=True)
    paused_final = model.tick(pause=True)
    assert paused_final.offset == 0
    assert paused_final.arrived is False
    assert paused_final.busy is True

    resumed = model.tick()
    assert resumed.offset == 4
    assert resumed.arrived is True
    assert resumed.busy is False


def test_arrival_is_one_shot_and_first_step_is_fast():
    model = make_model(step=2)
    accepted = model.tick(target=7, valid=True)
    first_step = model.tick()
    assert accepted.accepted is True
    assert accepted.offset == 0
    assert first_step.offset == 2
    assert first_step.arrived is False

    samples = [first_step]
    while not model.arrived and len(samples) < 20:
        samples.append(model.tick())

    arrivals = [index for index, sample in enumerate(samples) if sample.arrived]
    assert arrivals == [len(samples) - 1]
    assert samples[-1].offset == 7
    stable = model.tick()
    assert stable.offset == 7
    assert stable.arrived is False


def test_synchronous_reset_clears_events_and_state():
    model = make_model(step=4)
    run_to_arrival(model, 12)

    reset = model.tick(reset_n=False)
    assert reset.offset == 0
    assert reset.accepted is False
    assert reset.arrived is False
    assert reset.busy is False
    assert model.goal == 0

    idle = model.tick()
    assert idle == reset


def test_held_valid_does_not_repeat_confirmed_arrival():
    model = make_model(step=4)
    samples = [model.tick(target=4, valid=True) for _ in range(6)]

    assert [sample.accepted for sample in samples] == [True, False, False, False, False, False]
    assert [sample.arrived for sample in samples] == [False, True, False, False, False, False]
    assert samples[1].offset == 4
    assert samples[-1].offset == 4


def test_new_pulse_for_same_target_starts_another_transaction():
    model = make_model(step=4)
    model.tick(target=4, valid=True)
    while not model.arrived:
        model.tick()
    assert model.arrived is True

    new_request = model.tick(target=4, valid=True)
    assert new_request.accepted is True
    assert new_request.arrived is False

    arrival = model.tick()
    assert arrival.arrived is True
    assert arrival.offset == 4


def test_continuous_legal_targets_always_respect_step():
    model = make_model(step=3)
    targets = [10, 13, 9, -4, -12, -8, 2, 15, 15, -20]
    samples = []
    for target in targets:
        samples.append(model.tick(target=target, valid=True))
    samples.extend(advance(model, 80))

    for previous, current in zip(samples, samples[1:]):
        assert abs(current.offset - previous.offset) <= 3
        assert -32768 <= current.offset <= 32767

    final = run_to_arrival(model, targets[-1])
    assert final[-1].offset == targets[-1]


def generate_verilog(step=4, width=16):
    inputs = {
        "CLK": X.mkwire(X.BIT),
        "RST_N": X.mkwire(X.BIT),
        "TARGET": X.mkwire(X.Sint(width)),
        "TARGET_VALID": X.mkwire(X.BIT),
        "PAUSE": X.mkwire(X.BIT),
        "OFFSET": X.mkreg(X.Sint(width)),
        "ARRIVED": X.mkreg(X.BIT),
        "ACCEPTED": X.mkreg(X.BIT),
        "BUSY": X.mkreg(X.BIT),
    }
    emitter = Emitter.create("verilog")
    codegen = CodeGen(
        emitter,
        create_globals(OffsetCorrection, source_globals=globals()),
    )
    with codegen.context():
        inputs["MAX_STEP"] = step
        codegen.generate_entity(OffsetCorrection, inputs)
        return "\n".join(codegen.flush())


def test_generated_verilog_has_signed_wide_difference_and_pulse_logic():
    code = generate_verilog(step=4)

    assert "module OffsetCorrection(" in code
    assert "input logic signed [15: 0] TARGET" in code
    assert "output logic signed [15: 0] OFFSET" in code
    assert "always_ff @(posedge CLK)" in code
    assert "valid_prev" in code
    assert "17'(goal) - 17'(OFFSET)" in code
    assert "OFFSET <= goal;" in code
    assert "ARRIVED <=" in code
    assert "ACCEPTED <=" in code

    parameterized = generate_verilog(step=7)
    assert "17'd7" in parameterized
    assert "OFFSET <= OFFSET + 7;" in parameterized

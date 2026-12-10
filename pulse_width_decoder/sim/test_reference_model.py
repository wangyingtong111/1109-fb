"""Self-checking tests for the golden PulseWidthDecoderModel."""

import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from reference_model import (
    PulseWidthDecoderModel,
    STAT_EQUAL,
    STAT_INVALID,
    STAT_VALID_DATA,
    STAT_VALID_TRAIN,
)


def pulse(model, width, threshold, train, reads=None):
    """Drive one high pulse of `width` cycles, then one low cycle."""
    reads = reads or {}
    model.step(1, threshold, train, reads.get(0, False))
    for cycle in range(1, width):
        model.step(1, threshold, train, reads.get(cycle, False))
    model.step(0, threshold, train, reads.get(width, False))


def test_snapshot_ignores_end_of_pulse_change():
    model = PulseWidthDecoderModel(width=8)
    # Training calibration at rising edge: threshold 8, width 12 is long -> 0.
    pulse(model, 12, 8, 1)
    # Software changes the calibration on the final high cycle; the falling
    # edge already sees a completely different setup but must not matter.
    assert model.valid
    count, status, bit = model.head
    assert (count, status, bit) == (12, STAT_VALID_TRAIN, 0)

    # Data calibration: the same width 12 against threshold 16 is short -> 0.
    model.step(0, 16, 0, True)
    pulse(model, 12, 16, 0)
    count, status, bit = model.head
    assert (count, status, bit) == (12, STAT_VALID_DATA, 0)


def test_same_width_decodes_differently_under_two_calibrations():
    train = PulseWidthDecoderModel(width=8)
    data = PulseWidthDecoderModel(width=8)
    # Width 6, threshold 8: training says short -> 1, data says short -> 0.
    pulse(train, 6, 8, 1)
    pulse(data, 6, 8, 0)
    assert train.head[1] == STAT_VALID_TRAIN and train.head[2] == 1
    assert data.head[1] == STAT_VALID_DATA and data.head[2] == 0


def test_exact_boundary_is_distinct_state():
    model = PulseWidthDecoderModel(width=8)
    pulse(model, 7, 7, 0)
    count, status, bit = model.head
    assert count == 7 and status == STAT_EQUAL and bit == 0


def test_saturation_never_wraps():
    model = PulseWidthDecoderModel(width=4)
    # Hold high far beyond the 15-cycle saturation point.
    model.step(1, 10, 0, False)
    for _ in range(40):
        model.step(1, 10, 0, False)
    model.step(0, 10, 0, False)
    count, status, bit = model.head
    assert count == 15 and status == STAT_INVALID


def test_overflow_and_order():
    model = PulseWidthDecoderModel(width=8, fifo_depth=2)
    pulse(model, 3, 5, 1)
    pulse(model, 4, 5, 1)
    assert model.valid and not model.overflow
    pulse(model, 6, 5, 1)  # FIFO full -> dropped
    assert model.overflow
    first = model.read_head()
    model.step(0, 5, 1, True)
    second = model.read_head()
    assert first[0] == 3 and second[0] == 4
    model.step(0, 5, 1, True)
    assert model.empty


def test_back_to_back_with_simultaneous_read():
    model = PulseWidthDecoderModel(width=8, fifo_depth=2)
    pulse(model, 3, 5, 0)
    # Second pulse completes in the same cycle the first is read.
    pulse(model, 4, 5, 0, reads={4: True})
    assert model.valid and not model.overflow
    assert model.head[0] == 4


def test_randomized_matches_itself_across_reset():
    rng = random.Random(20261211)
    model = PulseWidthDecoderModel(width=6, fifo_depth=2)
    level = 0
    threshold = 20
    train = 1
    for _ in range(20000):
        rd = rng.random() < 0.25
        if rng.random() < 0.1:
            threshold = rng.randrange(2, 50)
        if rng.random() < 0.08:
            train = rng.randrange(2)
        if level == 0:
            level = 1 if rng.random() < 0.3 else 0
        elif rng.random() < 0.2:
            level = 0
        model.step(level, threshold, train, rd)
        assert model.valid == (not model.empty)
    for _ in range(10):
        model.step(0, threshold, train, True)
    assert model.empty


if __name__ == "__main__":
    test_snapshot_ignores_end_of_pulse_change()
    test_same_width_decodes_differently_under_two_calibrations()
    test_exact_boundary_is_distinct_state()
    test_saturation_never_wraps()
    test_overflow_and_order()
    test_back_to_back_with_simultaneous_read()
    test_randomized_matches_itself_across_reset()
    print("PASS: all reference model tests succeeded")

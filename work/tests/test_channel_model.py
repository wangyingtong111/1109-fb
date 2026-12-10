"""Behavioural tests for the executable dual-channel model."""

from dual_channel.channel import Direction, DualChannel


def test_single_item_input_reads_normally():
    channel = DualChannel.from_list([42], marker=0)
    forward = channel.read(Direction.FORWARD)
    reverse = channel.read(Direction.REVERSE)
    assert forward.events == (42, 0)
    assert reverse.events == (0, 42)
    assert forward.marker_index == 1
    assert reverse.marker_index == 0


def test_marker_only_input_when_both_ends_are_marker_values():
    # Empty original batch: the only element on both readouts is the marker.
    channel = DualChannel.from_list([], marker=7)
    forward = channel.read(Direction.FORWARD)
    reverse = channel.read(Direction.REVERSE)
    assert forward.events == (7,)
    assert reverse.events == (7,)
    assert forward.original_length == 0
    assert reverse.marker_index == 0


def test_marker_distinguished_from_duplicate_data_values():
    # The marker value already occurs in the middle and at the tail of the
    # original data.  Only the *new* endpoint element counts as the marker.
    channel = DualChannel.from_list([9, 1, 9], marker=9)
    forward = channel.read(Direction.FORWARD)
    reverse = channel.read(Direction.REVERSE)
    assert forward.events == (9, 1, 9, 9)
    assert forward.marker_index == 3
    assert reverse.events == (9, 9, 1, 9)
    assert reverse.marker_index == 0


def test_roundtrip_restores_every_sample_and_endpoint():
    channel = DualChannel.from_list([3, 1, 4, 1, 5], marker=9)
    forward = channel.read(Direction.FORWARD)
    assert channel.restored_events() == forward.events
    assert channel.original_without_marker() == (3, 1, 4, 1, 5)


def test_empty_input_preserves_true_order():
    channel = DualChannel.from_list([], marker="end")
    assert channel.read(Direction.FORWARD).events == ("end",)
    assert channel.read(Direction.REVERSE).events == ("end",)
    assert channel.restored_events() == ("end",)


def test_many_duplicates_keep_true_positions():
    samples = [2, 2, 2, 5, 2, 5]
    channel = DualChannel.from_list(samples, marker=2)
    forward = channel.read(Direction.FORWARD)
    assert forward.events[:-1] == tuple(samples)
    assert forward.events[-1] == 2
    reverse = channel.read(Direction.REVERSE)
    assert reverse.events[1:] == tuple(reversed(samples))


def test_repeated_endpoint_reads_do_not_reprocess_input():
    channel = DualChannel.from_list([1, 2, 3], marker=0)
    channel.endpoint(Direction.FORWARD)
    channel.endpoint(Direction.FORWARD)
    channel.endpoint(Direction.FORWARD)
    channel.endpoint(Direction.REVERSE)
    channel.endpoint(Direction.REVERSE)
    assert channel.input_touches == 2


def test_repeated_read_returns_same_cached_object():
    channel = DualChannel.from_list([1], marker=0)
    first = channel.read(Direction.FORWARD)
    second = channel.read(Direction.FORWARD)
    assert first is second

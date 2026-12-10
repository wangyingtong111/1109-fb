"""Concrete kernel-checked instances for the tricky edge cases.

These complement the polymorphic theorems: the kernel normalises concrete
lists with ``rfl`` / ``decide`` so the marker's endpoint identity is checked
even when its value is indistinguishable from existing data.
"""

import pytest

from dual_channel.verifier import Verifier


@pytest.fixture(scope="module")
def verifier():
    engine = Verifier()
    engine.load_model()
    yield engine
    engine.close()


CONCRETE_CASES = [
    # Empty input: the marker is the only element on both channels.
    (
        "empty_forward",
        "DualChannel.forwardRead ([] : List Nat) 7 = [7]",
        "rfl",
    ),
    (
        "empty_reverse",
        "DualChannel.reverseRead ([] : List Nat) 7 = [7]",
        "unfold DualChannel.reverseRead; rfl",
    ),
    # Marker value already present at the tail endpoint of the original data.
    (
        "tail_value_equal_to_marker_forward",
        "DualChannel.forwardRead [1, 7] 7 = [1, 7, 7]",
        "rfl",
    ),
    (
        "tail_value_equal_to_marker_reverse",
        "DualChannel.reverseRead [1, 7] 7 = [7, 7, 1]",
        "unfold DualChannel.reverseRead; rfl",
    ),
    # Several duplicates of the marker value inside the original sequence.
    (
        "many_duplicates_forward",
        "DualChannel.forwardRead [7, 7, 1, 7] 7 = [7, 7, 1, 7, 7]",
        "rfl",
    ),
    (
        "many_duplicates_reverse",
        "DualChannel.reverseRead [7, 7, 1, 7] 7 = [7, 7, 1, 7, 7]",
        "unfold DualChannel.reverseRead; rfl",
    ),
    # The genuinely new element is at the tail/head endpoint, not elsewhere.
    (
        "marker_endpoint_tail",
        "(DualChannel.forwardRead [7, 1, 7] 7).getLast? = some 7",
        "rfl",
    ),
    (
        "marker_endpoint_head",
        "(DualChannel.reverseRead [7, 1, 7] 7).head? = some 7",
        "unfold DualChannel.reverseRead; rfl",
    ),
    # Roundtrip on a duplicated-value batch.
    (
        "duplicate_roundtrip",
        "List.reverse (DualChannel.reverseRead [7, 1, 7] 7) = "
        "DualChannel.forwardRead [7, 1, 7] 7",
        "unfold DualChannel.reverseRead DualChannel.forwardRead; "
        "rw [List.reverse_reverse]",
    ),
]


@pytest.mark.parametrize("tag,statement,tactic", CONCRETE_CASES,
                         ids=[case[0] for case in CONCRETE_CASES])
def test_concrete_edge_case(verifier, tag, statement, tactic):
    state0 = verifier.server.goal_start(statement)
    state1 = verifier.server.goal_tactic(state0, tactic=tactic)
    root = verifier.server.goal_root(state1)
    assert root is not None
    assert "sorry" not in str(root)

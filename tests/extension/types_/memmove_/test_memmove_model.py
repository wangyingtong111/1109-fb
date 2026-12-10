from __future__ import absolute_import
from __future__ import print_function
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sim_model import System, IDLE, RUN, DONE  # noqa: E402


DEPTH = 64


def initial_image():
    return [(i * 7 + 3) & 0xffffffff for i in range(DEPTH)]


def expected(initial, src, dst, length):
    image = list(initial)
    if length:
        image[dst:dst + length] = initial[src:src + length]
    return image


def run_copy(src, dst, length, init=None):
    if init is None:
        init = initial_image()
    system = System(init)
    system.issue(src, dst, length)
    system.run_to_idle()
    return system


def test_non_overlapping_move_matches_memmove():
    system = run_copy(0, 48, 12)
    assert system.image() == expected(initial_image(), 0, 48, 12)
    assert system.engine.done == 1
    assert system.engine.error == 0


def test_forward_overlap_uses_descending_direction():
    # destination starts inside and ahead of the source window, so the move
    # must run from the high address downward to avoid self-overwrite
    src, dst, length = 8, 12, 16
    system = run_copy(src, dst, length)
    assert system.engine.direction == 1
    assert system.image() == expected(initial_image(), src, dst, length)


def test_backward_overlap_uses_ascending_direction():
    # destination starts inside and behind the source window, so the move
    # runs from the low address upward
    src, dst, length = 20, 16, 16
    system = run_copy(src, dst, length)
    assert system.engine.direction == 0
    assert system.image() == expected(initial_image(), src, dst, length)


def test_identical_src_and_dst_is_stable():
    src, dst, length = 32, 32, 8
    system = run_copy(src, dst, length)
    assert system.image() == initial_image()
    assert system.engine.done == 1


def test_zero_length_changes_nothing():
    init = initial_image()
    system = run_copy(40, 48, 0, init=list(init))
    assert system.image() == init
    assert system.engine.error == 0
    # zero-length never enters a running state
    assert system.engine.rstate == IDLE
    assert system.engine.wstate == IDLE


def test_full_window_copy():
    system = run_copy(0, 0, DEPTH)
    assert system.image() == initial_image()
    assert system.engine.written == DEPTH


def test_source_range_past_physical_end_is_flagged():
    init = initial_image()
    system = System(list(init))
    system.issue(60, 0, 8)  # 60 + 8 > 64
    system.run_to_idle()
    assert system.engine.error == 1
    assert system.engine.done == 0
    assert system.image() == init


def test_destination_range_past_physical_end_is_flagged():
    init = initial_image()
    system = System(list(init))
    system.issue(0, 60, 8)
    system.run_to_idle()
    assert system.engine.error == 1
    assert system.image() == init


def test_range_check_holds_at_maximum_length_width():
    init = initial_image()
    # length is one bit wider than the address, so the end address must be
    # computed without truncation; 60 + 64 clearly exceeds the 64-word RAM
    system = System(list(init))
    system.issue(60, 0, 64)
    system.run_to_idle()
    assert system.engine.error == 1
    assert system.image() == init


def test_failed_range_preserves_confirmed_contents():
    init = initial_image()
    system = System(list(init))
    # a valid copy first, then an illegal command on the same RAM
    system.issue(0, 16, 8)
    system.run_to_idle()
    good_image = system.image()
    system.issue(70, 0, 4)
    system.run_to_idle()
    assert system.engine.error == 1
    assert system.image() == good_image


def test_pause_freezes_progress_then_resumes_without_loss():
    init = initial_image()
    src, dst, length = 4, 40, 20
    system = System(list(init))
    system.issue(src, dst, length)

    # let a few words move, then hold pause
    for _ in range(5):
        system.step()
    system.engine.pause = 1
    written_at_pause = system.engine.written
    for _ in range(10):
        system.step()
    assert system.engine.written == written_at_pause

    # resume and finish; no duplicate or missing word
    system.engine.pause = 0
    system.run_to_idle()
    assert system.engine.done == 1
    assert system.engine.written == length
    assert system.image() == expected(init, src, dst, length)


def test_fifo_fills_to_depth_and_wraps_correctly():
    # hold the writer paused long enough to fill the 8-entry FIFO, then drain;
    # the circular pointers must wrap without dropping or duplicating a word
    init = initial_image()
    src, dst, length = 0, 40, 24
    system = System(list(init))
    system.issue(src, dst, length)

    peak_count = 0
    # stall only the writer so the reader fills the FIFO up to its depth
    for _ in range(20):
        system.engine.write_pause = 1
        system.step()
        peak_count = max(peak_count, system.engine.count)
    assert peak_count == 8

    system.engine.write_pause = 0
    system.run_to_idle()
    assert system.engine.written == length
    assert system.image() == expected(init, src, dst, length)


def test_progress_reports_true_completed_writes():
    system = System(initial_image())
    system.issue(0, 48, 16)
    last_progress = 0
    while system.engine.busy:
        system.step()
        assert system.engine.progress >= last_progress
        last_progress = system.engine.progress
    assert system.engine.progress == 16


def test_steady_state_uses_one_read_and_one_write_per_word():
    # long non-overlapping copy: once the FIFO is primed, every cycle should
    # sustain both a read and a write until the tail drains
    system = System(initial_image())
    length = 16
    system.issue(0, 48, length)
    while system.engine.busy:
        system.step()
    assert system.engine.total_reads == length
    assert system.engine.total_writes == length
    assert system.image() == expected(initial_image(), 0, 48, length)


def test_pause_resume_adds_at_most_two_recovery_cycles():
    # measure the no-pause baseline, then compare against a paused run whose
    # pause window is excluded from the accounting
    baseline = run_copy(0, 24, 32)
    baseline_cycles = baseline.cycles

    system = System(initial_image())
    system.issue(0, 24, 32)
    for _ in range(4):
        system.step()
    system.engine.pause = 1
    paused_at = system.cycles
    for _ in range(8):
        system.step()
    system.engine.pause = 0
    resume_at = system.cycles
    system.run_to_idle()

    active_cycles = system.cycles - (resume_at - paused_at)
    assert active_cycles - baseline_cycles <= 2


def test_double_sized_range_does_not_grow_control_storage():
    # the FIFO pointer/count width must stay log2(depth): doubling the
    # transfer length must not instantiate another full buffer
    from veriloggen.types.memmove import mkMemmoveDefinition
    import veriloggen
    veriloggen.reset()
    small = mkMemmoveDefinition('small', addrwidth=6).to_verilog()
    veriloggen.reset()
    large = mkMemmoveDefinition('large', addrwidth=7).to_verilog()
    # FIFO storage remains 8 entries regardless of addressable range
    assert 'fifo_mem [0:8-1]' in small
    assert 'fifo_mem [0:8-1]' in large

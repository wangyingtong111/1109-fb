"""Noise-tolerant frame synchronizer with bounded holdover.

The module observes a one-clock start-of-frame pulse and reports the position
inside the frame together with a small synchronization state.  A pulse is
qualified against the phase predicted by the previous valid frame; a single
extra pulse can neither complete qualification nor move a locked phase.

State encoding of ``sync_state``:

    0  SEARCH    no usable phase, waiting for a new candidate
    1  VERIFY    a candidate exists, waiting for consecutive confirmation
    2  LOCKED    aligned; the reported frame position is usable
    3  HOLDOVER  one or more observations are missing, old phase retained

``lock_event`` is high for one clock when qualification succeeds, including a
relock from HOLDOVER.  ``loss_event`` is high for one clock when the holdover
limit expires and the module returns to SEARCH.

Timing convention: a start pulse is expected on the clock edge at which the
internal position equals ``frame_len - 1``.  Pulses arriving up to
``phase_window`` clocks late are still accepted.  A pulse accepted at an
unexpected position in SEARCH simply becomes a candidate; in every other state
it is ignored.
"""

from myhdl import block, always_seq, Signal, intbv


SEARCH = 0
VERIFY = 1
LOCKED = 2
HOLDOVER = 3

ACTIVE_LOW = 0


def _check_parameters(frame_len, phase_window, acquire_frames, holdover_frames):
    if frame_len < 2:
        raise ValueError("frame_len must be at least 2")
    if phase_window < 0 or phase_window > frame_len - 2:
        raise ValueError("phase_window must be in 0 .. frame_len - 2")
    if acquire_frames < 2:
        raise ValueError("acquire_frames must be at least 2 to reject a glitch")
    if holdover_frames < 1:
        raise ValueError("holdover_frames must be at least 1")


@block
def frame_sync(
    clk,
    reset_n,
    start_pulse,
    frame_pos,
    sync_state,
    lock_event,
    loss_event,
    frame_len=8,
    phase_window=1,
    acquire_frames=2,
    holdover_frames=2,
):
    """Synchronize to a noisy periodic start pulse.

    Args:
        clk: Clock input.
        reset_n: Synchronous active-low reset.
        start_pulse: One-clock start-of-frame indication.
        frame_pos: Frame position, counting from the last accepted boundary.
        sync_state: SEARCH, VERIFY, LOCKED or HOLDOVER (see module docstring).
        lock_event: One-clock pulse on entry to LOCKED.
        loss_event: One-clock pulse when holdover expires.
        frame_len: Number of clocks in a frame.
        phase_window: Number of clocks a pulse may arrive late.
        acquire_frames: Consecutive valid frames required for lock.
        holdover_frames: Missing frames tolerated before declaring loss.
    """

    _check_parameters(frame_len, phase_window, acquire_frames, holdover_frames)

    last_pos = frame_len - 1
    last_acquire = acquire_frames - 1

    verify_cnt = Signal(intbv(0, min=0, max=acquire_frames))
    miss_cnt = Signal(intbv(0, min=0, max=holdover_frames + 1))
    pulse_seen = Signal(bool(0))
    frame_ok = Signal(bool(0))
    frame_wait = Signal(bool(0))

    @always_seq(clk.posedge, reset=reset_n)
    def frame_sync_logic():
        if reset_n == ACTIVE_LOW:
            frame_pos.next = 0
            sync_state.next = SEARCH
            verify_cnt.next = 0
            miss_cnt.next = 0
            pulse_seen.next = 0
            frame_ok.next = 0
            frame_wait.next = 0
            lock_event.next = 0
            loss_event.next = 0
        else:
            lock_event.next = 0
            loss_event.next = 0

            # A pulse is eligible at the predicted boundary or late in the
            # acceptance window.  Only one pulse per frame is consumed, so an
            # extra pulse next to a valid one cannot advance qualification.
            accept = (
                start_pulse
                and not pulse_seen
                and (
                    sync_state == SEARCH
                    or frame_pos == last_pos
                    or frame_pos <= phase_window
                )
            )
            arming = accept and sync_state == SEARCH

            if frame_pos == last_pos:
                frame_pos.next = 0
                frame_wait.next = 0
            else:
                frame_pos.next = frame_pos + 1

            if accept:
                pulse_seen.next = 1
                frame_ok.next = 1
                if sync_state == SEARCH:
                    sync_state.next = VERIFY
                    verify_cnt.next = 1
                    frame_pos.next = 0
                    frame_wait.next = 1
                elif sync_state == VERIFY:
                    if verify_cnt == last_acquire:
                        sync_state.next = LOCKED
                        verify_cnt.next = 0
                        lock_event.next = 1
                        miss_cnt.next = 0
                    else:
                        verify_cnt.next = verify_cnt + 1
                elif sync_state == LOCKED:
                    miss_cnt.next = 0
                else:  # HOLDOVER: a legal pulse restores the old phase.
                    sync_state.next = LOCKED
                    miss_cnt.next = 0
                    frame_pos.next = 0
                    lock_event.next = 1

            # The acceptance window ends at position phase_window.  A frame
            # with no pulse in that window is one missing observation.
            if frame_pos == phase_window and not arming:
                if not frame_wait:
                    if not frame_ok and not accept:
                        if sync_state == LOCKED:
                            sync_state.next = HOLDOVER
                            miss_cnt.next = 1
                        elif sync_state == HOLDOVER:
                            if miss_cnt >= holdover_frames:
                                sync_state.next = SEARCH
                                miss_cnt.next = 0
                                loss_event.next = 1
                            else:
                                miss_cnt.next = miss_cnt + 1
                        elif sync_state == VERIFY:
                            sync_state.next = SEARCH
                            verify_cnt.next = 0
                frame_ok.next = 0
                pulse_seen.next = 0

    return frame_sync_logic

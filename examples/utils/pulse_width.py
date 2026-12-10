"""High-pulse width monitor with an independent sampled-width count.

The physical width is counted on every clock while DIN is high, regardless of
the sampling permission EN.  The sampled width increments only on clocks where
both DIN and EN are high.  Both counters saturate at (2**width - 1); OVF marks
that at least one of them attempted to exceed that value.

A completed measurement is held in a single result slot.  If the consumer has
not removed the previous result (VALID=1 and RDY=0), the new measurement is
dropped and LOST pulses for one clock.  DONE pulses on every pulse completion,
so DONE together with LOST distinguishes an accepted measurement from a
dropped one.

CLR aborts an in-progress measurement without publishing its partial count.
It does not clear a completed result which is waiting to be consumed.  When CLR
is removed while DIN is still high, a new measurement starts on the next clock.
"""

import pyxhdl as X


class PulseWidth(X.Entity):

  PORTS = ('CLK, RST_N, DIN, EN, CLR, RDY, '
           '=PULSE_WIDTH, =SAMPLE_WIDTH, =VALID, =OVF, =DONE, =LOST')
  ARGS = dict(width=8)

  @X.hdl_process(sens='+CLK')
  def run(self):
    max_count = (1 << width) - 1

    active = X.mkreg(X.BIT)
    pulse_count = X.mkreg(X.Uint(width))
    sample_count = X.mkreg(X.Uint(width))
    overflow = X.mkreg(X.BIT)

    if RST_N != 1:
      active = 0
      pulse_count = 0
      sample_count = 0
      overflow = 0

      PULSE_WIDTH = 0
      SAMPLE_WIDTH = 0
      VALID = 0
      OVF = 0
      DONE = 0
      LOST = 0
    else:
      DONE = 0
      LOST = 0

      if VALID == 1 and RDY == 1:
        VALID = 0

      if CLR == 1:
        # Discard an in-progress measurement.  A completed result is not
        # affected by CLR and remains available until it is consumed.
        active = 0
        pulse_count = 0
        sample_count = 0
        overflow = 0
      elif active == 0:
        if DIN == 1:
          active = 1
          pulse_count = 1
          if EN == 1:
            sample_count = 1
          else:
            sample_count = 0
          overflow = 0
      else:
        if DIN == 1:
          if pulse_count == max_count:
            overflow = 1
          else:
            pulse_count += 1

          if EN == 1:
            if sample_count == max_count:
              overflow = 1
            else:
              sample_count += 1
        else:
          active = 0
          DONE = 1

          # VALID here is the pre-edge value: it is free when no result is
          # pending, or when the consumer removes the pending result on this
          # same clock edge.
          if VALID == 0 or RDY == 1:
            VALID = 1
            PULSE_WIDTH = pulse_count
            SAMPLE_WIDTH = sample_count
            OVF = overflow
          else:
            LOST = 1


class Test(X.Entity):

  ARGS = dict(clock_frequency=100e6) | PulseWidth.ARGS

  @X.hdl_process(kind=X.ROOT_PROCESS)
  def root(self):
    import py_misc_utils.utils as pyu

    from . import clock

    CLK = X.mkreg(X.BIT)

    clock.Clock(CLK=CLK,
                frequency=clock_frequency)

    RST_N = X.mkreg(X.BIT)
    DIN = X.mkreg(X.BIT)
    EN = X.mkreg(X.BIT)
    CLR = X.mkreg(X.BIT)
    RDY = X.mkreg(X.BIT)
    PULSE_WIDTH = X.mkreg(X.Uint(width))
    SAMPLE_WIDTH = X.mkreg(X.Uint(width))
    VALID = X.mkreg(X.BIT)
    OVF = X.mkreg(X.BIT)
    DONE = X.mkreg(X.BIT)
    LOST = X.mkreg(X.BIT)

    PulseWidth(CLK=CLK,
               RST_N=RST_N,
               DIN=DIN,
               EN=EN,
               CLR=CLR,
               RDY=RDY,
               PULSE_WIDTH=PULSE_WIDTH,
               SAMPLE_WIDTH=SAMPLE_WIDTH,
               VALID=VALID,
               OVF=OVF,
               DONE=DONE,
               LOST=LOST,
               **pyu.mget(locals(), *PulseWidth.ARGS.keys(), as_dict=True))

  @X.hdl_process(kind=X.INIT_PROCESS)
  def test_run(self):
    from pyxhdl import testbench as TB
    from pyxhdl import xlib as XL

    RST_N = 0
    DIN = 0
    EN = 0
    CLR = 0
    RDY = 0

    TB.wait_rising(CLK)

    RST_N = 1

    TB.wait_rising(CLK)

    # A single high sample with sampling disabled: both the physical width and
    # the (empty) sampled width are visible.
    DIN = 1
    EN = 0
    TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    TB.compare_value(PULSE_WIDTH, 1, msg=' one-cycle pulse (EN=0)')
    TB.compare_value(SAMPLE_WIDTH, 0, msg=' one-cycle pulse (EN=0)')
    TB.compare_value(VALID, 1, msg=' one-cycle pulse (EN=0)')
    TB.compare_value(OVF, 0, msg=' one-cycle pulse (EN=0)')
    TB.compare_value(DONE, 1, msg=' one-cycle pulse (EN=0)')
    TB.compare_value(LOST, 0, msg=' one-cycle pulse (EN=0)')

    RDY = 1
    TB.wait_rising(CLK)

    RDY = 0
    TB.compare_value(VALID, 0, msg=' consume one-cycle pulse (EN=0)')

    # Same one-cycle pulse, but this time the sample permission is active.
    DIN = 1
    EN = 1
    TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    TB.compare_value(PULSE_WIDTH, 1, msg=' one-cycle pulse (EN=1)')
    TB.compare_value(SAMPLE_WIDTH, 1, msg=' one-cycle pulse (EN=1)')
    TB.compare_value(VALID, 1, msg=' one-cycle pulse (EN=1)')
    TB.compare_value(DONE, 1, msg=' one-cycle pulse (EN=1)')
    TB.compare_value(LOST, 0, msg=' one-cycle pulse (EN=1)')

    RDY = 1
    TB.wait_rising(CLK)

    RDY = 0

    # An uninterrupted five-clock pulse is accepted at the full input rate.
    DIN = 1
    EN = 1

    for _ in range(5):
      TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    TB.compare_value(PULSE_WIDTH, 5, msg=' normal five-clock pulse')
    TB.compare_value(SAMPLE_WIDTH, 5, msg=' normal five-clock pulse')
    TB.compare_value(OVF, 0, msg=' normal five-clock pulse')
    TB.compare_value(VALID, 1, msg=' normal five-clock pulse')
    TB.compare_value(DONE, 1, msg=' normal five-clock pulse')
    TB.compare_value(LOST, 0, msg=' normal five-clock pulse')

    RDY = 1
    TB.wait_rising(CLK)

    RDY = 0

    # Three clocks are high with permission, two more are high without it,
    # followed by three sampled clocks.  The physical and sampled widths must
    # not hide the pause from each other.
    DIN = 1
    EN = 1
    TB.wait_rising(CLK)
    TB.wait_rising(CLK)
    TB.wait_rising(CLK)

    EN = 0
    TB.wait_rising(CLK)
    TB.wait_rising(CLK)

    EN = 1
    TB.wait_rising(CLK)
    TB.wait_rising(CLK)
    TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    TB.compare_value(PULSE_WIDTH, 8, msg=' pulse with mid-pulse pause')
    TB.compare_value(SAMPLE_WIDTH, 6, msg=' pulse with mid-pulse pause')
    TB.compare_value(VALID, 1, msg=' pulse with mid-pulse pause')
    TB.compare_value(DONE, 1, msg=' pulse with mid-pulse pause')
    TB.compare_value(LOST, 0, msg=' pulse with mid-pulse pause')

    RDY = 1
    TB.wait_rising(CLK)

    RDY = 0

    # A pulse entirely inside the pause window still has a physical width.
    DIN = 1
    EN = 0

    for _ in range(4):
      TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    TB.compare_value(PULSE_WIDTH, 4, msg=' all-paused pulse')
    TB.compare_value(SAMPLE_WIDTH, 0, msg=' all-paused pulse')
    TB.compare_value(VALID, 1, msg=' all-paused pulse')
    TB.compare_value(DONE, 1, msg=' all-paused pulse')
    TB.compare_value(LOST, 0, msg=' all-paused pulse')

    RDY = 1
    TB.wait_rising(CLK)

    RDY = 0

    # A pulse that started while reset was asserted begins at the first clock
    # edge after reset release.
    RST_N = 0
    DIN = 1
    EN = 1

    for _ in range(3):
      TB.wait_rising(CLK)

    RST_N = 1

    for _ in range(3):
      TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    TB.compare_value(PULSE_WIDTH, 3, msg=' pulse started in reset')
    TB.compare_value(SAMPLE_WIDTH, 3, msg=' pulse started in reset')
    TB.compare_value(VALID, 1, msg=' pulse started in reset')
    TB.compare_value(DONE, 1, msg=' pulse started in reset')
    TB.compare_value(LOST, 0, msg=' pulse started in reset')

    RDY = 1
    TB.wait_rising(CLK)

    RDY = 0

    # Saturate every counter bit.  The width is clamped and the overflow flag
    # distinguishes the clamped value from an exact-width pulse.
    DIN = 1
    EN = 1

    for _ in range(1 << width):
      TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    max_count = (1 << width) - 1

    TB.compare_value(PULSE_WIDTH, max_count, msg=' overflowing pulse')
    TB.compare_value(SAMPLE_WIDTH, max_count, msg=' overflowing pulse')
    TB.compare_value(OVF, 1, msg=' overflowing pulse')
    TB.compare_value(VALID, 1, msg=' overflowing pulse')
    TB.compare_value(DONE, 1, msg=' overflowing pulse')
    TB.compare_value(LOST, 0, msg=' overflowing pulse')

    RDY = 1
    TB.wait_rising(CLK)

    RDY = 0

    # The overflow marker is a property of the completed pulse, not a sticky
    # state of the monitor.
    DIN = 1
    EN = 1

    for _ in range(3):
      TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    TB.compare_value(PULSE_WIDTH, 3, msg=' pulse after overflow')
    TB.compare_value(SAMPLE_WIDTH, 3, msg=' pulse after overflow')
    TB.compare_value(OVF, 0, msg=' pulse after overflow')
    TB.compare_value(VALID, 1, msg=' pulse after overflow')
    TB.compare_value(DONE, 1, msg=' pulse after overflow')
    TB.compare_value(LOST, 0, msg=' pulse after overflow')

    RDY = 1
    TB.wait_rising(CLK)

    RDY = 0

    # If a completed result has not been consumed, the next pulse is dropped
    # explicitly rather than overwriting the pending result.
    DIN = 1
    EN = 1

    for _ in range(4):
      TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    TB.compare_value(PULSE_WIDTH, 4, msg=' first back-to-back pulse')
    TB.compare_value(SAMPLE_WIDTH, 4, msg=' first back-to-back pulse')
    TB.compare_value(VALID, 1, msg=' first back-to-back pulse')
    TB.compare_value(DONE, 1, msg=' first back-to-back pulse')
    TB.compare_value(LOST, 0, msg=' first back-to-back pulse')

    DIN = 1

    for _ in range(3):
      TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    TB.compare_value(PULSE_WIDTH, 4, msg=' dropped back-to-back pulse')
    TB.compare_value(SAMPLE_WIDTH, 4, msg=' dropped back-to-back pulse')
    TB.compare_value(VALID, 1, msg=' dropped back-to-back pulse')
    TB.compare_value(DONE, 1, msg=' dropped back-to-back pulse')
    TB.compare_value(LOST, 1, msg=' dropped back-to-back pulse')

    RDY = 1
    TB.wait_rising(CLK)

    RDY = 0
    TB.compare_value(VALID, 0, msg=' consume first back-to-back pulse')

    # The monitor recovers and reports the next pulse independently.
    DIN = 1
    EN = 1

    for _ in range(2):
      TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    TB.compare_value(PULSE_WIDTH, 2, msg=' pulse after a dropped result')
    TB.compare_value(SAMPLE_WIDTH, 2, msg=' pulse after a dropped result')
    TB.compare_value(VALID, 1, msg=' pulse after a dropped result')
    TB.compare_value(DONE, 1, msg=' pulse after a dropped result')
    TB.compare_value(LOST, 0, msg=' pulse after a dropped result')

    RDY = 1
    TB.wait_rising(CLK)

    RDY = 0

    # With the result side always ready, two immediately adjacent pulses both
    # complete and both are accepted.
    RDY = 1

    DIN = 1
    EN = 1

    for _ in range(2):
      TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    TB.compare_value(PULSE_WIDTH, 2, msg=' first adjacent accepted pulse')
    TB.compare_value(SAMPLE_WIDTH, 2, msg=' first adjacent accepted pulse')
    TB.compare_value(VALID, 1, msg=' first adjacent accepted pulse')
    TB.compare_value(DONE, 1, msg=' first adjacent accepted pulse')
    TB.compare_value(LOST, 0, msg=' first adjacent accepted pulse')

    DIN = 1

    for _ in range(4):
      TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    TB.compare_value(PULSE_WIDTH, 4, msg=' second adjacent accepted pulse')
    TB.compare_value(SAMPLE_WIDTH, 4, msg=' second adjacent accepted pulse')
    TB.compare_value(VALID, 1, msg=' second adjacent accepted pulse')
    TB.compare_value(DONE, 1, msg=' second adjacent accepted pulse')
    TB.compare_value(LOST, 0, msg=' second adjacent accepted pulse')

    RDY = 0
    TB.wait_rising(CLK)

    RDY = 1
    TB.wait_rising(CLK)

    RDY = 0

    DIN = 1
    EN = 1

    for _ in range(3):
      TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    TB.compare_value(PULSE_WIDTH, 3, msg=' pending result before clear')
    TB.compare_value(SAMPLE_WIDTH, 3, msg=' pending result before clear')
    TB.compare_value(VALID, 1, msg=' pending result before clear')

    # Start another pulse while the previous result is still pending and abort
    # it.  The half-record must not be published, and the pending result must
    # remain untouched until it is consumed.
    DIN = 1
    TB.wait_rising(CLK)
    TB.wait_rising(CLK)

    CLR = 1
    TB.wait_rising(CLK)

    CLR = 0
    TB.compare_value(PULSE_WIDTH, 3, msg=' clear during in-progress pulse')
    TB.compare_value(SAMPLE_WIDTH, 3, msg=' clear during in-progress pulse')
    TB.compare_value(VALID, 1, msg=' clear during in-progress pulse')
    TB.compare_value(DONE, 0, msg=' clear during in-progress pulse')
    TB.compare_value(LOST, 0, msg=' clear during in-progress pulse')

    # Restart the measurement while DIN remains high, consume the old result,
    # and then complete the restarted pulse.
    DIN = 1
    TB.wait_rising(CLK)

    RDY = 1
    TB.wait_rising(CLK)

    RDY = 0
    TB.wait_rising(CLK)

    DIN = 0
    TB.wait_rising(CLK)

    TB.compare_value(PULSE_WIDTH, 3, msg=' pulse restarted after clear')
    TB.compare_value(SAMPLE_WIDTH, 3, msg=' pulse restarted after clear')
    TB.compare_value(VALID, 1, msg=' pulse restarted after clear')
    TB.compare_value(DONE, 1, msg=' pulse restarted after clear')
    TB.compare_value(LOST, 0, msg=' pulse restarted after clear')

    XL.finish()


UNIT_TESTS = (Test,)

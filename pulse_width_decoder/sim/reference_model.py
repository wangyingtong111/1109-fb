"""Cycle-accurate golden model for pulse_width_decoder.

The model mirrors the RTL contract independently and is used by the
directed/randomized test harness.  It captures the calibration on each
synchronized rising edge and freezes it for the whole pulse, so a software
change at the tail cannot reinterpret the sample.
"""

STAT_INVALID = 0
STAT_EQUAL = 1
STAT_VALID_TRAIN = 2
STAT_VALID_DATA = 3


class PulseWidthDecoderModel:
    def __init__(self, width=8, fifo_depth=2):
        self.width = width
        self.fifo_depth = fifo_depth
        self.max_count = (1 << width) - 1
        self.reset()

    def reset(self):
        self._meta = 0
        self._sync = 0
        self._prev = 0
        self._count = 0
        self._cap_threshold = 0
        self._cap_train = 0
        self._fifo = []
        self._overflow = False

    @property
    def valid(self):
        return bool(self._fifo)

    @property
    def empty(self):
        return not self._fifo

    @property
    def overflow(self):
        return self._overflow

    @property
    def head(self):
        return self._fifo[0]

    def _classify(self):
        if self._count == self.max_count:
            return self._count, STAT_INVALID, 0
        if self._count == self._cap_threshold:
            return self._count, STAT_EQUAL, 0
        above = self._count > self._cap_threshold
        if self._cap_train:
            status = STAT_VALID_TRAIN
            bit = 0 if above else 1
        else:
            status = STAT_VALID_DATA
            bit = 1 if above else 0
        return self._count, status, bit

    def step(self, din, threshold, train, rd_en):
        """Advance one rising clock edge.  Returns True on pulse completion."""
        self._sync = din & 1
        rise = self._sync == 1 and self._prev == 0
        fall = self._sync == 0 and self._prev == 1

        if rise:
            self._count = 1
            self._cap_threshold = threshold & self.max_count
            self._cap_train = train & 1
        elif self._sync == 1 and self._count != self.max_count:
            self._count += 1

        completed = False
        if fall:
            sample = self._classify()
            if rd_en and self._fifo:
                # Simultaneous push + pop: drop head, append at tail.
                self._fifo.pop(0)
                self._fifo.append(sample)
                self._overflow = False
            elif len(self._fifo) < self.fifo_depth:
                self._fifo.append(sample)
            else:
                self._overflow = True
            completed = True
        elif rd_en:
            if self._fifo:
                self._fifo.pop(0)
            self._overflow = False

        self._prev = self._sync
        return completed

    def read_head(self):
        if not self._fifo:
            return None
        return self._fifo[0]

#
# This file is part of LiteSPI.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest
import re

from migen import *
from migen.fhdl import verilog

from litespi.cscontrol import LiteSPICSControl
from litespi.observer import LiteSPIObservationFIFO
from litespi.arbiter import LiteSPIPathArbiter


class _CSControlTop(Module):
    def __init__(self, ncs=2):
        self.pads = Record([("cs_n", ncs)])
        self.cs = Signal(ncs)
        self.submodules.dut = LiteSPICSControl(
            pads        = self.pads,
            cs          = self.cs,
            cs_delay    = 4,
            with_sdr_cs = False,
        )


class _ObserverTop(Module):
    def __init__(self):
        self.submodules.fifo = LiteSPIObservationFIFO([("data", 8)], depth=4)


class _ArbiterTop(Module):
    def __init__(self):
        self.submodules.arbiter = LiteSPIPathArbiter()


class TestSynthesisLatchFree(unittest.TestCase):
    def _assert_latch_free(self, top, name):
        output = str(verilog.convert(top, name=name))
        # Migen lowers fully-assigned combinational logic to an always @(*) with defaults; an
        # inferred latch would appear explicitly in the generated Verilog.
        self.assertNotIn("latch", output.lower())
        for block in output.split("always @(*)")[1:]:
            # Every combinational block must establish a default (e.g. "signal <= N'd0;") before
            # any conditional assignment, which is what makes it latch-free.
            head = block.split("if")[0].split("case")[0]
            self.assertRegex(head, r"<=\s*\d+'d0\s*;")

    def test_cscontrol_is_latch_free(self):
        self._assert_latch_free(_CSControlTop(), "cscontrol_top")

    def test_observer_is_latch_free(self):
        self._assert_latch_free(_ObserverTop(), "observer_top")

    def test_arbiter_is_latch_free(self):
        self._assert_latch_free(_ArbiterTop(), "arbiter_top")


if __name__ == "__main__":
    unittest.main()

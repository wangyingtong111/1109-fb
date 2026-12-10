#
# This file is part of LiteSPI.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *
from migen.sim import run_simulation

from litespi.arbiter import LiteSPIPathArbiter


class TestLiteSPIPathArbiter(unittest.TestCase):
    def _drive(self, request, available):
        dut = LiteSPIPathArbiter()
        observed = []

        def generator():
            for req, avail in zip(request, available):
                yield dut.request.eq(req)
                yield dut.available.eq(avail)
                yield
                observed.append((
                    (yield dut.selected),
                    (yield dut.grant),
                ))

        run_simulation(dut, generator())
        return observed

    def test_simultaneous_requests_are_mutually_exclusive(self):
        observed = self._drive(
            request   = [0b11, 0b11, 0b11],
            available = [0b11, 0b11, 0b11],
        )
        for selected, grant in observed:
            self.assertIn(selected, (0b00, 0b01, 0b10))
            self.assertIn(grant,    (0b00, 0b01, 0b10))
        # Fixed priority: path 0 wins while both are eligible.
        self.assertEqual(observed[0][0], 0b01)

    def test_unavailable_path_never_grants(self):
        observed = self._drive(
            request   = [0b01, 0b10, 0b11],
            available = [0b10, 0b01, 0b00],
        )
        # Path 0 requests but only path 1 is available: nothing selected.
        self.assertEqual(observed[0][0], 0b00)
        # Path 1 requests but only path 0 is available: nothing selected.
        self.assertEqual(observed[1][0], 0b00)
        # Neither path available despite both requesting: nothing selected.
        self.assertEqual(observed[2][0], 0b00)

    def test_other_path_keeps_visible_grant_when_one_unavailable(self):
        observed = self._drive(
            request   = [0b10, 0b10],
            available = [0b10, 0b10],
        )
        # Path 1 stays eligible and gets its own, independently visible selection/grant.
        self.assertEqual(observed[0][0], 0b10)
        self.assertEqual(observed[1][1], 0b10)

    def test_withdrawn_request_clears_grant_without_reuse(self):
        observed = self._drive(
            request   = [0b01, 0b00, 0b00, 0b10],
            available = [0b11, 0b11, 0b11, 0b11],
        )
        # The combinational selection clears immediately on withdrawal; the registered grant
        # clears one edge later, with no stale grant left once both have settled.
        self.assertEqual(observed[1][0], 0b00)
        self.assertEqual(observed[2], (0b00, 0b00))
        # A later, different request produces a fresh grant rather than reusing the old one.
        self.assertEqual(observed[3][0], 0b10)

    def test_path_becoming_unavailable_releases_grant(self):
        observed = self._drive(
            request   = [0b01, 0b01],
            available = [0b11, 0b10],
        )
        self.assertEqual(observed[0][0], 0b01)
        # Path 0 still requests but its availability is removed: selection released.
        self.assertEqual(observed[1][0], 0b00)


if __name__ == "__main__":
    unittest.main()

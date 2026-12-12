#
# This file is part of LiteX.
#
# Copyright (c) 2018-2019 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest
import random
from itertools import combinations

from migen import *
from migen.fhdl import verilog

from litex.soc.cores.ecc import (
    ECCEncoder, ECCDecoder, compute_m_n, compute_syndrome_positions,
    compute_data_positions, compute_cover_positions,
)


def received_payload(word, n):
    """Payload bits as they appear in a received word (codeword + overall parity)."""
    return sum(((word >> position) & 1) << index
               for index, position in enumerate(compute_data_positions(n)))


def decoder_vectors(k, vectors):
    """Run the decoder alone on (word, enable) vectors and return (o, sec, ded)."""
    class DUT(Module):
        def __init__(self):
            self.submodules.decoder = ECCDecoder(k)

    dut, results = DUT(), []

    def generator():
        for word, enable in vectors:
            yield dut.decoder.enable.eq(enable)
            yield dut.decoder.i.eq(word)
            yield
            results.append(((yield dut.decoder.o), (yield dut.decoder.sec), (yield dut.decoder.ded)))

    run_simulation(dut, generator())
    return results


def decoder_verilog(k):
    decoder = ECCDecoder(k)
    ports = ((decoder.enable, "enable"), (decoder.i, "i"), (decoder.o, "o"),
             (decoder.sec, "sec"), (decoder.ded, "ded"))
    for signal, port in ports:
        signal.name_override = port
    return str(verilog.convert(decoder, ios={signal for signal, _ in ports}, name="dut"))


class TestECC(unittest.TestCase):
    def test_all_single_bits_and_small_double_bit_pairs(self):
        for k in [1, 4, 8, 15, 32, 64]:
            with self.subTest(k=k):
                class DUT(Module):
                    def __init__(self):
                        self.submodules.encoder = ECCEncoder(k)
                        self.submodules.decoder = ECCDecoder(k)
                        self.flip = Signal(len(self.encoder.o))
                        self.comb += self.decoder.i.eq(self.encoder.o ^ self.flip)
                dut = DUT()
                width = len(dut.flip)
                flips = [(0, 0)] + [(1 << bit, 1) for bit in range(width)]
                if k <= 8:
                    flips += [((1 << a) | (1 << b), 2) for a, b in combinations(range(width), 2)]

                def gen():
                    for value in [0, (1 << k) - 1, ((1 << k) - 1)//3]:
                        yield dut.encoder.i.eq(value)
                        for flip, nerrors in flips:
                            yield dut.decoder.enable.eq(1)
                            yield dut.flip.eq(flip)
                            yield
                            if nerrors <= 1:
                                self.assertEqual((yield dut.decoder.o), value)
                            self.assertEqual((yield dut.decoder.sec), nerrors == 1)
                            self.assertEqual((yield dut.decoder.ded), nerrors == 2)

                            # Disabling ECC preserves the raw payload and suppresses both flags.
                            yield dut.decoder.enable.eq(0)
                            yield
                            word = (yield dut.encoder.o) ^ flip
                            raw = sum(((word >> position) & 1) << bit
                                      for bit, position in enumerate(compute_data_positions(width - 1)))
                            self.assertEqual((yield dut.decoder.o), raw)
                            self.assertEqual((yield dut.decoder.sec), 0)
                            self.assertEqual((yield dut.decoder.ded), 0)
                run_simulation(dut, gen())

    def test_m_n(self):
        m, n = compute_m_n(15)
        self.assertEqual(m, 5)
        self.assertEqual(n, 20)

    def test_syndrome_positions(self):
        p_pos = compute_syndrome_positions(20)
        p_pos_ref = [1, 2, 4, 8, 16]
        self.assertEqual(p_pos, p_pos_ref)

    def test_data_positions(self):
        d_pos = compute_data_positions(20)
        d_pos_ref = [3, 5, 6, 7, 9, 10, 11, 12, 13, 14, 15, 17, 18, 19, 20]
        self.assertEqual(d_pos, d_pos_ref)

    def test_cover_positions(self):
        c_pos_ref = {
            0 : [1, 3, 5, 7, 9, 11, 13, 15, 17, 19],
            1 : [2, 3, 6, 7, 10, 11, 14, 15, 18, 19],
            2 : [4, 5, 6, 7, 12, 13, 14, 15, 20],
            3 : [8, 9, 10, 11, 12, 13, 14, 15],
            4 : [16, 17, 18, 19, 20]
        }
        for i in range(5):
            c_pos = compute_cover_positions(20, 2**i)
            self.assertEqual(c_pos, c_pos_ref[i])

    def test_ecc(self, k=15):
        class DUT(Module):
            def __init__(self, k):
                m, n = compute_m_n(k)
                self.flip = Signal(n + 1)

                # # #

                self.submodules.encoder = ECCEncoder(k)
                self.submodules.decoder = ECCDecoder(k)

                self.comb += self.decoder.i.eq(self.encoder.o ^ self.flip)

        def generator(dut, k, nvalues, nerrors):
            dut.errors = 0
            prng = random.Random(42)
            yield dut.decoder.enable.eq(1)
            for i in range(nvalues):
                data = prng.randrange(2**k)
                yield dut.encoder.i.eq(data)
                if nerrors == 1:
                    flip_bit1 = prng.randrange(len(dut.flip))
                    yield dut.flip.eq(1<<flip_bit1)
                elif nerrors == 2:
                    flip_bit1, flip_bit2 = prng.sample(range(len(dut.flip)), 2)
                    yield dut.flip.eq((1<<flip_bit1) | (1<<flip_bit2))
                yield
                # if less than 2 errors, check data
                if nerrors < 2:
                    if (yield dut.decoder.o) != data:
                        dut.errors += 1
                # if 0 error, verify sec == 0 / ded == 0
                if nerrors == 0:
                    if (yield dut.decoder.sec) != 0:
                        dut.errors += 1
                    if (yield dut.decoder.ded) != 0:
                        dut.errors += 1
                # if 1 error, verify sec == 1 / dec == 0
                elif nerrors == 1:
                    if (yield dut.decoder.sec) != 1:
                        dut.errors += 1
                    if (yield dut.decoder.ded) != 0:
                        dut.errors += 1
                # if 2 errors, verify sec == 0 / ded == 1
                elif nerrors == 2:
                    if (yield dut.decoder.sec) != 0:
                        dut.errors += 1
                    if (yield dut.decoder.ded) != 1:
                        dut.errors += 1

        for i in range(3):
            dut = DUT(k)
            run_simulation(dut, generator(dut, k, 128, i))
            self.assertEqual(dut.errors, 0)

    def test_single_bit_errors_are_all_correctable(self):
        # Every bit of the codeword (overall parity included) is a real, correctable position.
        for k in [4, 5, 15, 64]:
            with self.subTest(k=k):
                n = compute_m_n(k)[1]
                results = decoder_vectors(k, [(sum(1 << bit for bit in bits), 1)
                                              for bits in [(bit,) for bit in range(n + 1)]])
                for bit, (o, sec, ded) in enumerate(results):
                    self.assertEqual((sec, ded), (1, 0), (k, bit))
                    # The all-zero codeword's payload is still all-zero after the correction.
                    self.assertEqual(o, 0, (k, bit))

    def test_unaddressable_syndrome_is_uncorrectable(self):
        # A syndrome above the last codeword position (odd number of errors greater than one for
        # shortened words) must not be reported as a corrected single-bit error, and the payload
        # that was actually received must be returned unmodified.
        for k in [5, 15]:
            with self.subTest(k=k):
                m, n = compute_m_n(k)
                self.assertLess(n, 2**m - 1)

                class DUT(Module):
                    def __init__(self):
                        self.submodules.encoder = ECCEncoder(k)
                        self.submodules.decoder = ECCDecoder(k)
                        self.flip = Signal(n + 1)
                        self.comb += self.decoder.i.eq(self.encoder.o ^ self.flip)

                dut, failures = DUT(), []

                def generator():
                    yield dut.decoder.enable.eq(1)
                    for value in [0, (1 << k) - 1]:
                        yield dut.encoder.i.eq(value)
                        yield
                        clean = (yield dut.encoder.o)
                        for bits in combinations(range(n + 1), 3):
                            syndrome = 0
                            for bit in bits:
                                if bit >= 1:
                                    syndrome ^= bit
                            if syndrome <= n:
                                continue
                            word = clean ^ sum(1 << bit for bit in bits)
                            yield dut.flip.eq(sum(1 << bit for bit in bits))
                            yield
                            observed = ((yield dut.decoder.o), (yield dut.decoder.sec),
                                        (yield dut.decoder.ded))
                            expected = (received_payload(word, n), 0, 1)
                            if observed != expected:
                                failures.append((value, bits, syndrome, observed, expected))
                run_simulation(dut, generator())
                self.assertEqual(failures, [], failures[:4])

    def test_double_error_returns_received_payload(self):
        # Known double errors are uncorrectable: both flags describe them and the payload must be
        # the one that was received, not a mixture with the correction of the syndrome.
        for k in [4, 5, 15]:
            with self.subTest(k=k):
                n = compute_m_n(k)[1]

                class DUT(Module):
                    def __init__(self):
                        self.submodules.encoder = ECCEncoder(k)
                        self.submodules.decoder = ECCDecoder(k)
                        self.flip = Signal(n + 1)
                        self.comb += self.decoder.i.eq(self.encoder.o ^ self.flip)

                dut, failures = DUT(), []

                def generator():
                    yield dut.decoder.enable.eq(1)
                    for value in [0, (1 << k) - 1, ((1 << k) - 1)//3]:
                        yield dut.encoder.i.eq(value)
                        yield
                        clean = (yield dut.encoder.o)
                        for bits in combinations(range(n + 1), 2):
                            word = clean ^ sum(1 << bit for bit in bits)
                            yield dut.flip.eq(sum(1 << bit for bit in bits))
                            yield
                            observed = ((yield dut.decoder.o), (yield dut.decoder.sec),
                                        (yield dut.decoder.ded))
                            expected = (received_payload(word, n), 0, 1)
                            if observed != expected:
                                failures.append((value, bits, observed, expected))
                run_simulation(dut, generator())
                self.assertEqual(failures, [], failures[:4])

    def test_generated_verilog_matches_simulation(self):
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path
        if not shutil.which('iverilog') or not shutil.which('vvp'):
            self.skipTest('Icarus Verilog is required')
        for k in [4, 5, 15, 64]:
            with self.subTest(k=k):
                n = compute_m_n(k)[1]
                # Clean word, localizable single errors (data, check and overall parity bits),
                # known double errors and the first unaddressable (out-of-codeword) syndrome.
                flips = [0] + [1 << bit for bit in range(n + 1)]
                flips += [sum(1 << bit for bit in bits)
                          for bits in list(combinations(range(n + 1), 2))[:8]]
                for bits in combinations(range(n + 1), 3):
                    syndrome = 0
                    for bit in bits:
                        if bit >= 1:
                            syndrome ^= bit
                    if syndrome > n:
                        flips.append(sum(1 << bit for bit in bits))
                        break
                vectors = [(flip, 1) for flip in flips] + [(0, 0), ((1 << (n + 1)) - 1, 0)]
                expected = decoder_vectors(k, vectors)
                bench_lines = []
                for index, (word, enable) in enumerate(vectors):
                    bench_lines.append(f"        enable = 1'b{enable}; i = {n + 1}'h{word:x}; #1; "
                                       f"$display(\"{index} %0d %0d %0d\", o, sec, ded);")
                bench = f"""
module tb;
reg enable;
reg [{n}:0] i;
wire [{k - 1}:0] o;
wire sec;
wire ded;
dut dut_i(.enable(enable), .i(i), .o(o), .sec(sec), .ded(ded));
initial begin
{chr(10).join(bench_lines)}
    $finish;
end
endmodule
"""
                with tempfile.TemporaryDirectory() as directory:
                    path = Path(directory)
                    (path/'dut.v').write_text(decoder_verilog(k))
                    (path/'tb.v').write_text(bench)
                    for command in [['iverilog', '-g2012', '-s', 'tb', '-o', 'sim', 'dut.v', 'tb.v'],
                                    ['vvp', 'sim']]:
                        result = subprocess.run(command, cwd=directory, capture_output=True, text=True,
                                                timeout=60)
                        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                observed = {}
                for line in result.stdout.splitlines():
                    fields = line.split()
                    if len(fields) == 4:
                        observed[int(fields[0])] = tuple(int(field) for field in fields[1:])
                self.assertEqual([observed[index] for index in range(len(vectors))], expected)

    def test_generated_verilog_has_no_phantom_correction(self):
        # The correction enable must only allow positions that exist in the codeword: widening the
        # payload must not make the combinational correction depend on absent bits.
        import re
        for k in [4, 5, 15, 64]:
            with self.subTest(k=k):
                n = compute_m_n(k)[1]
                source = decoder_verilog(k)
                covered = [int(mask.split("'d")[1]) for mask in re.findall(r"codeword \^ (\d+'d\d+)", source)]
                self.assertEqual(covered, [1 << position for position in range(n)])
                # Both status flags compare the syndrome with the last real position.
                bounds = set(re.findall(r"\((?:syndrome <= \d+'d|syndrome > \d+'d)(\d+)\)", source))
                self.assertEqual(bounds, {str(n)})

    def test_generated_verilog_synthesizes_and_scales(self):
        # The decoder must stay combinational (one result per cycle, no latch) and its cost must
        # follow the real codeword size instead of the phantom positions of the raw syndrome.
        import re
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path
        if not shutil.which('yosys'):
            self.skipTest('Yosys is required')
        cells = {}
        script = "read_verilog dut.v\nhierarchy -top dut\nsynth -noabc\nstat\n"
        for k in [4, 5, 15, 64]:
            with self.subTest(k=k):
                source = decoder_verilog(k)
                self.assertNotIn("posedge", source)
                with tempfile.TemporaryDirectory() as directory:
                    path = Path(directory)
                    (path/'dut.v').write_text(source)
                    (path/'synth.ys').write_text(script)
                    result = subprocess.run(['yosys', '-s', 'synth.ys'], cwd=directory,
                                            capture_output=True, text=True, timeout=300)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("$_DLATCH", result.stdout)
                cells[k] = int(re.findall(r"^\s+(\d+) cells$", result.stdout, re.M)[-1])
        self.assertLess(cells[4], cells[5])
        self.assertLess(cells[5], cells[15])
        self.assertLess(cells[15], cells[64])

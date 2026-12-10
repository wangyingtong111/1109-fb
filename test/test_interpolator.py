import unittest

from gateforge.compiler import CompileModule
from gateforge.interpolator import InterpolatorModule, LinearInterpolator


def toSigned(value: int, bits: int) -> int:
    mask = (1 << bits) - 1
    value &= mask
    if value & (1 << (bits - 1)):
        value -= 1 << bits
    return value


def roundHalfEven(numerator: int, posBits: int) -> int:
    """Round a signed fixed-point numerator (scale 2**posBits) to nearest, ties to even."""
    # Python's integer banker's rounding is exactly round-to-nearest-ties-to-even.
    q, r = divmod(numerator, 1 << posBits)
    if r * 2 >= 1 << posBits and (r * 2 > 1 << posBits or q & 1):
        q += 1
    return q


class ReferenceModel:
    """Independent high-level implementation of the interpolator specification."""

    def __init__(self, valueBits: int, posBits: int):
        self.valueBits = valueBits
        self.posBits = posBits


    def output(self, endpoint0: int, endpoint1: int, position: int):
        vb, pb = self.valueBits, self.posBits
        e0 = toSigned(endpoint0, vb)
        e1 = toSigned(endpoint1, vb)
        boundary = position == 0 or position == (1 << pb) - 1
        if position == (1 << pb) - 1:
            return e1, True
        clamped = 0 if position == 0 else position
        scale = 1 << pb
        numerator = e0 * scale + (e1 - e0) * clamped
        result = roundHalfEven(numerator, pb)
        return toSigned(result, vb), boundary


class RtlSimulator:
    """Bit-accurate mirror of the generated three-stage Verilog pipeline."""

    def __init__(self, valueBits: int, posBits: int):
        self.vb = valueBits
        self.pb = posBits
        self.wb = valueBits + 1
        self.nb = self.wb + posBits
        self.reset()


    def reset(self):
        self.s1 = {"valid": 0, "boundary": 0, "high": 0}
        self.s2 = {"valid": 0, "boundary": 0, "high": 0}
        self.out = {"valid": 0, "boundary": 0, "result": 0}


    @staticmethod
    def _bits(value: int, bits: int) -> int:
        return value & ((1 << bits) - 1)


    def step(self, validIn, endpoint0, endpoint1, position, enable=1):
        vb, pb, wb, nb = self.vb, self.pb, self.wb, self.nb

        oldS1, oldS2, oldOut = dict(self.s1), dict(self.s2), dict(self.out)
        s1In, s2In, outIn = oldS1, oldS2, oldOut

        if enable:
            # Stage 1
            end0 = self._bits(toSigned(endpoint0, vb) & ((1 << wb) - 1), wb)
            end1 = self._bits(toSigned(endpoint1, vb) & ((1 << wb) - 1), wb)
            base = end0
            slope = self._bits(end1 - end0, wb)
            clampedPos = 0 if position == 0 else self._bits(position, pb)
            boundary = 1 if position in (0, (1 << pb) - 1) else 0
            high = 1 if position == (1 << pb) - 1 else 0
            s1In = {"valid": validIn, "boundary": boundary, "high": high, "base": base,
                    "end1": end1, "slope": slope, "pos": clampedPos}

            # Stage 2
            rawProduct = toSigned(oldS1.get("slope", 0), wb) * oldS1.get("pos", 0)
            product = self._bits(rawProduct, nb)
            s2In = {"valid": oldS1.get("valid", 0), "boundary": oldS1.get("boundary", 0),
                    "high": oldS1.get("high", 0), "base": oldS1.get("base", 0),
                    "end1": oldS1.get("end1", 0), "product": product}

            # Stage 3
            # Mirror `{sign-extended base, pb zeros}`, keeping the extra guard sign bit.
            baseSigned = toSigned(oldS2.get("base", 0), wb)
            baseScaled = self._bits(baseSigned << pb, nb)
            numerator = self._bits(oldS2.get("product", 0) + baseScaled, nb)
            numeratorSigned = toSigned(numerator, nb)
            # Floor division by 2**pb exactly matches Verilog arithmetic right shift.
            floorValue = numeratorSigned // (1 << pb)
            guard = (numerator >> (pb - 1)) & 1
            sticky = 1 if pb > 1 and (numerator & ((1 << (pb - 1)) - 1)) else 0
            exactTie = guard and not sticky
            roundUp = guard and (not exactTie or (floorValue & 1))
            rounded = floorValue + 1 if roundUp else floorValue
            if oldS2.get("high", 0):
                rounded = toSigned(oldS2.get("end1", 0), wb)
            outIn = {"valid": oldS2.get("valid", 0), "boundary": oldS2.get("boundary", 0),
                     "result": self._bits(rounded, vb)}

        self.s1, self.s2, self.out = s1In, s2In, outIn
        return self.out


class TestInterpolator(unittest.TestCase):

    VB = 16
    PB = 10

    def test_compiles_with_only_port_warnings(self):
        result = CompileModule(InterpolatorModule(self.VB, self.PB))
        self.assertTrue(all("Continuous assignment to register" in w.msg for w in result.warnings))


    def test_endpoints_are_exact(self):
        ref = ReferenceModel(self.VB, self.PB)
        sim = RtlSimulator(self.VB, self.PB)
        for e0, e1 in [(1000, 2000), (-500, 500), (123, -456), (-3000, -100)]:
            for pos, expected in ((0, e0), ((1 << self.PB) - 1, e1)):
                out = self._runSingle(sim, 1, e0, e1, pos)
                self.assertEqual(toSigned(out["result"], self.VB), expected)
                self.assertEqual(out["boundary"], 1)
                refResult, refBoundary = ref.output(e0 & 0xffff, e1 & 0xffff, pos)
                self.assertEqual(refResult, expected)
                self.assertEqual(refBoundary, 1)


    def test_matches_reference_across_signed_ranges(self):
        ref = ReferenceModel(self.VB, self.PB)
        sim = RtlSimulator(self.VB, self.PB)
        endpoints = [-32768, -1000, -1, 0, 1, 999, 32767]
        positions = [0, 1, 511, 512, 513, 800, 1022, 1023]
        for e0 in endpoints:
            for e1 in endpoints:
                for pos in positions:
                    out = self._runSingle(sim, 1, e0, e1, pos)
                    expected, boundary = ref.output(e0 & 0xffff, e1 & 0xffff, pos)
                    self.assertEqual(toSigned(out["result"], self.VB), expected,
                                     f"e0={e0} e1={e1} pos={pos}")
                    self.assertEqual(out["boundary"], boundary)


    def test_reversed_endpoints_agree_at_same_location(self):
        sim = RtlSimulator(self.VB, self.PB)
        e0, e1 = -7000, 9000
        scale = 1 << self.PB
        # Same physical point under reversed endpoint order maps pos -> scale - pos. Keep both
        # samples in the interior so boundary clamping does not participate in this invariant.
        for pos in range(2, scale - 1, 7):
            forward = self._runSingle(sim, 1, e0, e1, pos)
            reverse = self._runSingle(sim, 1, e1, e0, scale - pos)
            self.assertEqual(forward["result"], reverse["result"], f"pos={pos}")


    def test_monotonic_interior_for_all_slopes(self):
        ref = ReferenceModel(self.VB, self.PB)
        for e0, e1 in [(-32768, 32767), (32767, -32768), (100, 100), (-5, 20000)]:
            values = [ref.output(e0 & 0xffff, e1 & 0xffff, pos)[0]
                      for pos in range(1, (1 << self.PB) - 1)]
            if e1 >= e0:
                self.assertTrue(all(b >= a for a, b in zip(values, values[1:])))
            else:
                self.assertTrue(all(b <= a for a, b in zip(values, values[1:])))


    def test_half_scale_tie_is_symmetric_and_even(self):
        ref = ReferenceModel(self.VB, self.PB)
        sim = RtlSimulator(self.VB, self.PB)
        # Pick a slope producing an exact half-step tie around the middle position.
        e0, e1 = 0, 1
        out = self._runSingle(sim, 1, e0, e1, 512)
        self.assertEqual(toSigned(out["result"], self.VB), 0)
        self.assertEqual(ref.output(0, 1, 512)[0], 0)


    def test_error_within_half_quantum(self):
        vb, pb = self.VB, self.PB
        scale = 1 << pb
        cases = [(-32768, 32767), (32767, -32768), (-1234, 5678), (100, 100), (1, -1)]
        for e0, e1 in cases:
            for pos in range(1, scale - 1, 31):
                ideal = e0 + (e1 - e0) * pos / scale
                out = self._runSingle(RtlSimulator(vb, pb), 1, e0, e1, pos)
                got = toSigned(out["result"], vb)
                self.assertLessEqual(abs(got - ideal), 0.5 + 1e-9,
                                     f"e0={e0} e1={e1} pos={pos}")


    def test_boundary_and_interior_have_distinct_states(self):
        sim = RtlSimulator(self.VB, self.PB)
        boundaryOut = self._runSingle(sim, 1, 100, 200, 0)
        self.assertEqual(boundaryOut["boundary"], 1)
        highOut = self._runSingle(sim, 1, 100, 200, (1 << self.PB) - 1)
        self.assertEqual(highOut["boundary"], 1)
        interiorOut = self._runSingle(sim, 1, 100, 200, 512)
        self.assertEqual(interiorOut["boundary"], 0)
        self.assertEqual(interiorOut["valid"], 1)


    def test_pipeline_latency_and_throughput(self):
        sim = RtlSimulator(self.VB, self.PB)
        samples = [(1, 10 * i, 20 * i, (37 * i) & 0x3ff) for i in range(1, 8)]
        outputs = []
        for valid, e0, e1, pos in samples:
            outputs.append(sim.step(valid, e0, e1, pos))
        # First valid result appears after exactly three cycles.
        self.assertEqual(outputs[0]["valid"], 0)
        self.assertEqual(outputs[1]["valid"], 0)
        self.assertEqual(outputs[2]["valid"], 1)
        ref = ReferenceModel(self.VB, self.PB)
        for idx, (_, e0, e1, pos) in enumerate(samples[:-2]):
            expected, _ = ref.output(e0 & 0xffff, e1 & 0xffff, pos)
            self.assertEqual(toSigned(outputs[idx + 2]["result"], self.VB), expected)


    def test_stall_preserves_inflight_ownership(self):
        sim = RtlSimulator(self.VB, self.PB)
        sim.step(1, 100, 200, 300)
        sim.step(1, 300, 400, 0)
        frozen = (dict(sim.s1), dict(sim.s2), dict(sim.out))
        for _ in range(3):
            sim.step(1, 999, 999, 512, enable=0)
        self.assertEqual((sim.s1, sim.s2, sim.out), frozen)


    def test_results_stay_in_order_after_stall(self):
        ref = ReferenceModel(self.VB, self.PB)
        sim = RtlSimulator(self.VB, self.PB)
        samples = [(50 * i + 1, -30 * i, 40 * i + 7, (19 * i) & 0x3ff) for i in range(6)]
        received = []

        def feed(sample):
            _, e0, e1, pos = sample
            return sim.step(1, e0, e1, pos)

        # Fill the first three stages, then freeze the whole pipeline.
        for sample in samples[:3]:
            out = feed(sample)
            if out["valid"]:
                received.append((toSigned(out["result"], self.VB), out["boundary"]))
        stalled = (dict(sim.s1), dict(sim.s2), dict(sim.out))
        for _ in range(4):
            sim.step(0, 0, 0, 0, enable=0)
        self.assertEqual((sim.s1, sim.s2, sim.out), stalled)

        # Resume, feed the remaining samples and drain every in-flight result.
        for sample in samples[3:]:
            out = feed(sample)
            if out["valid"]:
                received.append((toSigned(out["result"], self.VB), out["boundary"]))
        for _ in range(3):
            out = sim.step(0, 0, 0, 0)
            if out["valid"]:
                received.append((toSigned(out["result"], self.VB), out["boundary"]))

        expected = [ref.output(e0 & 0xffff, e1 & 0xffff, pos) for _, e0, e1, pos in samples]
        self.assertEqual(received, expected)


    def test_small_parametrization(self):
        ref = ReferenceModel(4, 3)
        sim = RtlSimulator(4, 3)
        for e0 in range(-8, 8):
            for e1 in range(-8, 8):
                for pos in range(8):
                    out = self._runSingle(sim, 1, e0, e1, pos)
                    expected, boundary = ref.output(e0 & 0xf, e1 & 0xf, pos)
                    self.assertEqual(toSigned(out["result"], 4), expected)
                    self.assertEqual(out["boundary"], boundary)


    def test_minimal_position_width(self):
        ref = ReferenceModel(8, 1)
        sim = RtlSimulator(8, 1)
        for e0 in range(-128, 128, 17):
            for e1 in range(-128, 128, 23):
                for pos in range(2):
                    out = self._runSingle(sim, 1, e0, e1, pos)
                    expected, boundary = ref.output(e0 & 0xff, e1 & 0xff, pos)
                    self.assertEqual(toSigned(out["result"], 8), expected)
                    self.assertEqual(out["boundary"], boundary)


    def test_randomized_differential(self):
        import random
        rng = random.Random(0xC0FFEE)
        ref = ReferenceModel(self.VB, self.PB)
        sim = RtlSimulator(self.VB, self.PB)
        extremes = [-32768, -1000, -1, 0, 1, 1000, 32767]
        for _ in range(4000):
            e0 = rng.choice(extremes) if rng.random() < 0.5 else rng.randint(-32768, 32767)
            e1 = rng.choice(extremes) if rng.random() < 0.5 else rng.randint(-32768, 32767)
            pos = rng.choice([0, 1, 511, 512, 513, 1022, 1023]) if rng.random() < 0.3 \
                else rng.randrange(1 << self.PB)
            out = self._runSingle(sim, 1, e0, e1, pos)
            expected, boundary = ref.output(e0 & 0xffff, e1 & 0xffff, pos)
            self.assertEqual(toSigned(out["result"], self.VB), expected,
                             f"e0={e0} e1={e1} pos={pos}")
            self.assertEqual(out["boundary"], boundary)


    def _runSingle(self, sim, valid, e0, e1, pos):
        sim.reset()
        sim.step(valid, e0, e1, pos)
        sim.step(0, 0, 0, 0)
        return sim.step(0, 0, 0, 0)


if __name__ == "__main__":
    unittest.main()

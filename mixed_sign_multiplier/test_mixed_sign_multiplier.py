"""Tests for the synthesizable mixed-sign multiplier."""

from myhdl import (ResetSignal, Simulation, block, always, delay, intbv,
                   instance, now, Signal, StopSimulation)

from mixed_sign_multiplier import (FixedBitmapMultiplier,
                                   MixedSignMultiplier)

SIGNED_WIDTH = 8
UNSIGNED_WIDTH = 4
NARROW_WIDTH = 4
WIDE_WIDTH = 8


def make_signals():
    clock = Signal(bool(0))
    reset = ResetSignal(0, active=1, isasync=True)

    a = Signal(intbv(0, min=-128, max=128))
    b = Signal(intbv(0, min=0, max=16))
    in_valid = Signal(bool(0))
    in_ready = Signal(bool(0))

    narrow_data = Signal(intbv(0, min=0, max=16))
    narrow_overflow = Signal(bool(0))
    narrow_valid = Signal(bool(0))
    narrow_ready = Signal(bool(1))

    wide_data = Signal(intbv(0, min=-128, max=128))
    wide_overflow = Signal(bool(0))
    wide_valid = Signal(bool(0))
    wide_ready = Signal(bool(1))

    return {
        "clock": clock,
        "reset": reset,
        "a": a,
        "b": b,
        "in_valid": in_valid,
        "in_ready": in_ready,
        "narrow_data": narrow_data,
        "narrow_overflow": narrow_overflow,
        "narrow_valid": narrow_valid,
        "narrow_ready": narrow_ready,
        "wide_data": wide_data,
        "wide_overflow": wide_overflow,
        "wide_valid": wide_valid,
        "wide_ready": wide_ready,
    }


def wide_signed(value):
    wrapped = value % (1 << WIDE_WIDTH)
    if wrapped >= 1 << (WIDE_WIDTH - 1):
        wrapped -= 1 << WIDE_WIDTH
    return wrapped


def narrow_in_range(product):
    return -(2 ** (NARROW_WIDTH - 1)) <= product <= \
        (2 ** (NARROW_WIDTH - 1) - 1)


def wide_in_range(product):
    return -(2 ** (WIDE_WIDTH - 1)) <= product <= \
        (2 ** (WIDE_WIDTH - 1) - 1)


@block
def clock_driver(clock):
    @always(delay(5))
    def drive():
        clock.next = not clock

    return drive


@block
def dut_wrapper(signals):
    clock = clock_driver(signals["clock"])
    multiplier = MixedSignMultiplier(
        clock=signals["clock"],
        reset=signals["reset"],
        a=signals["a"],
        b=signals["b"],
        in_valid=signals["in_valid"],
        in_ready=signals["in_ready"],
        narrow_data=signals["narrow_data"],
        narrow_overflow=signals["narrow_overflow"],
        narrow_valid=signals["narrow_valid"],
        narrow_ready=signals["narrow_ready"],
        wide_data=signals["wide_data"],
        wide_overflow=signals["wide_overflow"],
        wide_valid=signals["wide_valid"],
        wide_ready=signals["wide_ready"],
        signed_width=SIGNED_WIDTH,
        unsigned_width=UNSIGNED_WIDTH,
        narrow_width=NARROW_WIDTH,
        wide_width=WIDE_WIDTH,
    )
    return clock, multiplier


@block
def bench_vector(signals, vectors, captured):
    dut = dut_wrapper(signals)

    @instance
    def stimulus():
        signals["reset"].next = 1
        yield signals["clock"].negedge
        yield signals["clock"].negedge
        signals["reset"].next = 0
        yield signals["clock"].negedge

        for a_val, b_val in vectors:
            signals["a"].next = a_val
            signals["b"].next = b_val
            signals["in_valid"].next = 1
            yield signals["clock"].negedge
            while not signals["in_ready"]:
                yield signals["clock"].negedge
            signals["in_valid"].next = 0

            while not signals["wide_valid"] or not signals["narrow_valid"]:
                yield signals["clock"].negedge

            product = a_val * b_val
            captured.append({
                "product": product,
                "narrow_data": int(signals["narrow_data"]),
                "narrow_overflow": bool(signals["narrow_overflow"]),
                "wide_data": int(signals["wide_data"]),
                "wide_overflow": bool(signals["wide_overflow"]),
            })

            signals["narrow_ready"].next = 1
            signals["wide_ready"].next = 1
            yield signals["clock"].negedge

        yield delay(10)
        raise StopSimulation

    return dut, stimulus


def run(vectors):
    signals = make_signals()
    captured = []
    bench = bench_vector(signals, vectors, captured)
    Simulation(bench).run()
    bench.run_sim = None
    return signals, captured


def test_specification_samples():
    vectors = [(-9, 1), (7, 1), (-9, 15)]
    _, captured = run(vectors)

    first, second, third = captured

    assert first["narrow_data"] == 7
    assert first["wide_data"] == -9
    assert first["narrow_overflow"] is True
    assert first["wide_overflow"] is False

    assert second["narrow_data"] == 7
    assert second["wide_data"] == 7
    assert second["narrow_overflow"] is False
    assert second["wide_overflow"] is False

    assert third["narrow_data"] == 9
    assert third["wide_data"] == 121
    assert third["narrow_overflow"] is True
    assert third["wide_overflow"] is True


def test_both_ports_share_one_operation_and_wrap_rules():
    vectors = [(-9, 1), (7, 1), (-9, 15), (-128, 15), (127, 15), (5, 3)]
    _, captured = run(vectors)

    for result in captured:
        product = result["product"]
        assert result["narrow_data"] == product % (1 << NARROW_WIDTH)
        assert result["wide_data"] == wide_signed(product)
        assert result["narrow_overflow"] is (not narrow_in_range(product))
        assert result["wide_overflow"] is (not wide_in_range(product))


def test_stalling_one_consumer_keeps_its_result():
    signals = make_signals()
    dut = dut_wrapper(signals)

    @instance
    def stimulus():
        signals["reset"].next = 1
        yield signals["clock"].negedge
        yield signals["clock"].negedge
        signals["reset"].next = 0
        yield signals["clock"].negedge

        first = (-9, 15)
        second = (-9, 1)
        first_product = first[0] * first[1]
        second_product = second[0] * second[1]

        # Both consumers stall: the result must be held and back-pressure
        # applied, never overwritten while it has not been consumed.
        signals["narrow_ready"].next = 0
        signals["wide_ready"].next = 0

        signals["a"].next = first[0]
        signals["b"].next = first[1]
        signals["in_valid"].next = 1

        yield signals["clock"].negedge
        yield signals["clock"].negedge

        for _ in range(4):
            yield signals["clock"].negedge
            assert bool(signals["in_ready"]) is False
            assert int(signals["narrow_data"]) == \
                first_product % (1 << NARROW_WIDTH)
            assert int(signals["wide_data"]) == wide_signed(first_product)

        # Releasing only one consumer keeps back-pressure active and preserves
        # the narrow result that has not been consumed yet.
        signals["wide_ready"].next = 1
        yield signals["clock"].negedge
        yield signals["clock"].negedge
        assert bool(signals["in_ready"]) is False
        assert int(signals["narrow_data"]) == \
            first_product % (1 << NARROW_WIDTH)

        # Once the stalled consumer releases too, the next operation is
        # accepted on the following clock and replaces the held result.
        signals["narrow_ready"].next = 1
        signals["a"].next = second[0]
        signals["b"].next = second[1]
        yield signals["clock"].negedge
        yield signals["clock"].negedge
        yield signals["clock"].negedge

        assert int(signals["narrow_data"]) == \
            second_product % (1 << NARROW_WIDTH)
        assert int(signals["wide_data"]) == wide_signed(second_product)
        raise StopSimulation

    Simulation(dut, stimulus).run()


def test_one_operation_per_clock_without_waiting():
    signals = make_signals()
    dut = dut_wrapper(signals)
    vectors = [(1, 1), (2, 2), (3, 3), (4, 4)]
    accept_times = []
    output_times = []

    @instance
    def stimulus():
        signals["reset"].next = 1
        yield signals["clock"].negedge
        yield signals["clock"].negedge
        signals["reset"].next = 0
        yield signals["clock"].negedge

        expected = [a_val * b_val for a_val, b_val in vectors]
        seen = []

        # Keep the inputs presented for one extra clock so the registered
        # result of the final operation is observable before in_valid drops.
        for a_val, b_val in vectors:
            signals["a"].next = a_val
            signals["b"].next = b_val
            signals["in_valid"].next = 1
            yield signals["clock"].negedge
            assert bool(signals["in_ready"]) is True
            accept_times.append(now())
            if signals["narrow_valid"]:
                output_times.append(now())
                seen.append(int(signals["narrow_data"]))

        signals["in_valid"].next = 0
        yield signals["clock"].negedge
        if signals["narrow_valid"]:
            output_times.append(now())
            seen.append(int(signals["narrow_data"]))

        gaps = [output_times[i + 1] - output_times[i]
                for i in range(len(output_times) - 1)]
        assert gaps == [10, 10, 10]
        assert seen == [product % (1 << NARROW_WIDTH) for product in expected]
        assert accept_times == [40, 50, 60, 70]
        raise StopSimulation

    Simulation(dut, stimulus).run()


def test_fixed_bitmap_legacy_entry():
    a = Signal(intbv(-9, min=-128, max=128))
    b = Signal(intbv(15, min=0, max=16))
    narrow_bitmap = Signal(intbv(0, min=0, max=16))
    wide_bitmap = Signal(intbv(0, min=0, max=256))

    dut = FixedBitmapMultiplier(
        a=a,
        b=b,
        narrow_bitmap=narrow_bitmap,
        wide_bitmap=wide_bitmap,
        signed_width=SIGNED_WIDTH,
        unsigned_width=UNSIGNED_WIDTH,
        narrow_width=NARROW_WIDTH,
        wide_width=WIDE_WIDTH,
    )

    @instance
    def stimulus():
        yield delay(1)
        assert int(narrow_bitmap) == (-135) % (1 << NARROW_WIDTH)
        assert int(wide_bitmap) == (-135) % (1 << WIDE_WIDTH)

        a.next = 7
        b.next = 1
        yield delay(1)
        assert int(narrow_bitmap) == 7
        assert int(wide_bitmap) == 7
        raise StopSimulation

    Simulation(dut, stimulus).run()
    dut.run_sim = None

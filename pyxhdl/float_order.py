"""Bit-accurate IEEE-754 half/single ordering and sample selection.

The comparator in this module works directly on the packed bitmap.  It does
not instantiate the external FPU helper interface, so the generated Verilog
contains only fixed-width bitwise logic, comparators and muxes.
"""

import ast
from collections import namedtuple

import pyxhdl as X


REL_A_GREATER = 0
REL_B_GREATER = 1
REL_EQUAL = 2
REL_UNORDERED = 3

KIND_FINITE = 0
KIND_ZERO = 1
KIND_SUBNORMAL = 2
KIND_INFINITY = 3
KIND_NAN = 4

_FLOAT_LAYOUTS = {
    16: (5, 10),
    32: (8, 23),
}

OrderResult = namedtuple(
    'OrderResult',
    ('pick', 'status', 'a_kind', 'b_kind', 'pick_kind',
     'valid', 'exception', 'source_b'),
)


def _mux(condition, true_value, false_value):
    emitter = X.CodeGen.current().emitter
    return emitter.eval_IfExp(condition, true_value, false_value)


def _eq(left, right):
    emitter = X.CodeGen.current().emitter
    return emitter.eval_Compare(left, [ast.Eq()], [right])


def _raw_bits(value):
    width = value.dtype.nbits
    return value.new_value(value.ref, dtype=X.Bits(width))


def _kind(nan, infinity, zero, subnormal):
    return _mux(nan, KIND_NAN,
                 _mux(infinity, KIND_INFINITY,
                      _mux(zero, KIND_ZERO,
                           _mux(subnormal, KIND_SUBNORMAL, KIND_FINITE))))


def build_float_order(a, b, keep_exceptions=False, zero_rule='signed'):
    """Build the combinational result packet for two packed FP operands."""

    width = a.dtype.nbits
    exp_width, mant_width = _FLOAT_LAYOUTS[width]

    sign_mask = 1 << (width - 1)
    magnitude_mask = sign_mask - 1
    exponent_mask = ((1 << exp_width) - 1) << mant_width
    mantissa_mask = (1 << mant_width) - 1

    abits = _raw_bits(a)
    bbits = _raw_bits(b)

    a_sign = (abits & sign_mask) != 0
    b_sign = (bbits & sign_mask) != 0

    a_exp_all = _eq(abits & exponent_mask, exponent_mask)
    b_exp_all = _eq(bbits & exponent_mask, exponent_mask)
    a_mant_nonzero = (abits & mantissa_mask) != 0
    b_mant_nonzero = (bbits & mantissa_mask) != 0

    a_nan = a_exp_all.And(a_mant_nonzero)
    b_nan = b_exp_all.And(b_mant_nonzero)
    a_inf = a_exp_all.And(a_mant_nonzero.Not())
    b_inf = b_exp_all.And(b_mant_nonzero.Not())
    a_zero = _eq(abits & magnitude_mask, 0)
    b_zero = _eq(bbits & magnitude_mask, 0)
    a_subnormal = _eq(abits & exponent_mask, 0).And(a_mant_nonzero)
    b_subnormal = _eq(bbits & exponent_mask, 0).And(b_mant_nonzero)

    a_kind = X.CodeGen.current().emitter.cast(
        _kind(a_nan, a_inf, a_zero, a_subnormal), X.Bits(3))
    b_kind = X.CodeGen.current().emitter.cast(
        _kind(b_nan, b_inf, b_zero, b_subnormal), X.Bits(3))

    # Offset-binary total order for every non-NaN bitmap.  Negative values
    # use the complemented magnitude in the low width-1 bits, which places
    # -0 below +0 and keeps subnormals adjacent to zero.
    a_magnitude = abits & magnitude_mask
    b_magnitude = bbits & magnitude_mask
    a_order_key = _mux(
        a_sign,
        (~a_magnitude) & magnitude_mask,
        sign_mask | a_magnitude,
    )
    b_order_key = _mux(
        b_sign,
        (~b_magnitude) & magnitude_mask,
        sign_mask | b_magnitude,
    )

    a_greater = a_order_key > b_order_key
    b_greater = a_order_key < b_order_key
    key_equal = _eq(a_order_key, b_order_key)

    if zero_rule == 'ieee_equal':
        zero_pair = a_zero.And(b_zero)
        a_greater = a_greater.And(zero_pair.Not())
        b_greater = b_greater.And(zero_pair.Not())
        equal = key_equal.Or(zero_pair)

        # IEEE equality makes +/-0 ties.  Select the canonical positive-zero
        # bitmap when the pair contains one; otherwise both bitmaps are equal
        # (including two negative zeros), so choosing A is order-independent.
        a_positive_zero = a_zero.And(a_sign.Not())
        b_positive_zero = b_zero.And(b_sign.Not())
        zero_tie_select_a = a_positive_zero.Or(b_positive_zero.Not())
        tie_select_a = key_equal.Or(zero_pair.And(zero_tie_select_a))
    else:
        equal = key_equal
        tie_select_a = key_equal

    ordered_pick = _mux(
        a_greater, a,
        _mux(b_greater, b,
             _mux(tie_select_a, a, b)),
    )
    ordered_source_b = _mux(
        a_greater, 0,
        _mux(b_greater, 1,
             _mux(tie_select_a, 0, 1)),
    )

    any_nan = a_nan.Or(b_nan)
    both_nan = a_nan.And(b_nan)
    only_a_nan = a_nan.And(b_nan.Not())
    only_b_nan = b_nan.And(a_nan.Not())

    # Exception retention is deterministic and invariant under operand order:
    # a lone NaN is preserved exactly; for two NaNs the larger packed payload
    # wins, with identical payloads resolving to A.
    keep_select_a = a_nan.And(
        b_nan.Not().Or(abits >= bbits)
    )
    keep_pick = _mux(keep_select_a, a, b)
    keep_source_b = keep_select_a.Not()

    filtered_pick = _mux(
        both_nan, 0,
        _mux(only_a_nan, b,
             _mux(only_b_nan, a, ordered_pick)),
    )
    filtered_source_b = _mux(
        both_nan, 0,
        _mux(only_a_nan, 1,
             _mux(only_b_nan, 0, ordered_source_b)),
    )
    filtered_valid = both_nan.Not()

    if isinstance(keep_exceptions, X.Value):
        keep_valid = _mux(any_nan, 0, 1)
        keep_normal_pick = _mux(any_nan, keep_pick, ordered_pick)
        keep_normal_source_b = _mux(any_nan, keep_source_b, ordered_source_b)
        final_pick = _mux(keep_exceptions, keep_normal_pick, filtered_pick)
        final_source_b = _mux(keep_exceptions, keep_normal_source_b,
                              filtered_source_b)
        final_valid = _mux(keep_exceptions, keep_valid, filtered_valid)
        final_exception = _mux(keep_exceptions, any_nan, 0)
    elif keep_exceptions:
        final_pick = _mux(any_nan, keep_pick, ordered_pick)
        final_source_b = _mux(any_nan, keep_source_b, ordered_source_b)
        final_valid = _mux(any_nan, 0, 1)
        final_exception = any_nan
    else:
        final_pick = filtered_pick
        final_source_b = filtered_source_b
        final_valid = filtered_valid
        final_exception = 0

    relation = _mux(
        any_nan, REL_UNORDERED,
        _mux(a_greater, REL_A_GREATER,
             _mux(b_greater, REL_B_GREATER, REL_EQUAL)))

    status = X.CodeGen.current().emitter.cast(relation, X.Bits(3))
    source_b = X.CodeGen.current().emitter.cast(final_source_b, X.BIT)
    valid = X.CodeGen.current().emitter.cast(final_valid, X.BIT)
    exception = X.CodeGen.current().emitter.cast(final_exception, X.BIT)

    pick_kind = _mux(
        exception, KIND_NAN,
        _mux(valid,
             _mux(source_b, b_kind, a_kind),
             KIND_ZERO),
    )
    pick_kind = X.CodeGen.current().emitter.cast(pick_kind, X.Bits(3))

    return OrderResult(
        pick=final_pick,
        status=status,
        a_kind=a_kind,
        b_kind=b_kind,
        pick_kind=pick_kind,
        valid=valid,
        exception=exception,
        source_b=source_b,
    )


class FloatOrderPicker(X.Entity):
    """Combinational FP16/FP32 ordered sample picker and status packet."""

    PORTS = ('A, B, =PICK, =STATUS, =A_KIND, =B_KIND, =PICK_KIND, '
             '=VALID, =EXCEPTION, =SOURCE_B')
    ARGS = dict(keep_exceptions=False, zero_rule='signed')

    @X.hdl_process(sens='A, B')
    def run():
        result = build_float_order(
            A, B,
            keep_exceptions=keep_exceptions,
            zero_rule=zero_rule,
        )
        PICK = result.pick
        STATUS = result.status
        A_KIND = result.a_kind
        B_KIND = result.b_kind
        PICK_KIND = result.pick_kind
        VALID = result.valid
        EXCEPTION = result.exception
        SOURCE_B = result.source_b


class FloatOrderModePicker(X.Entity):
    """Runtime-mode picker; ``KEEP=1`` retains deterministic NaN payloads."""

    PORTS = ('KEEP, A, B, =PICK, =STATUS, =A_KIND, =B_KIND, =PICK_KIND, '
             '=VALID, =EXCEPTION, =SOURCE_B')
    ARGS = dict(zero_rule='signed')

    @X.hdl_process(sens='KEEP, A, B')
    def run():
        result = build_float_order(
            A, B,
            keep_exceptions=KEEP,
            zero_rule=zero_rule,
        )
        PICK = result.pick
        STATUS = result.status
        A_KIND = result.a_kind
        B_KIND = result.b_kind
        PICK_KIND = result.pick_kind
        VALID = result.valid
        EXCEPTION = result.exception
        SOURCE_B = result.source_b


class FloatCompareLegacy(X.Entity):
    """Original direct PyXHDL float-bit comparison and max selection."""

    PORTS = 'A, B, =PICK, =GT, =EQ, =LT, =DEFINED'

    @X.hdl_process(sens='A, B')
    def run():
        GT = A > B
        EQ = A == B
        LT = A < B
        PICK = A if A > B else B
        DEFINED = 1


class FloatPickFilter(X.Entity):
    """Minimal valid-sample picker with the historical A/B/PICK/DEFINED port.

    Unlike the shortcut that called the external NaN predicate, this uses the
    self-contained bitmap classifier.  ``DEFINED`` is low only when both
    operands are NaN and no ordered sample exists.
    """

    PORTS = 'A, B, =PICK, =DEFINED'
    ARGS = dict(zero_rule='signed')

    @X.hdl_process(sens='A, B')
    def run():
        result = build_float_order(
            A, B,
            keep_exceptions=False,
            zero_rule=zero_rule,
        )
        PICK = result.pick
        DEFINED = result.valid


class FloatOrderHeld(X.Entity):
    """Clock-held packet wrapper for a slow receiver.

    The combinational picker remains the zero-latency ordering datapath.
    This wrapper captures one complete data/status/mode packet and holds it
    while ``READY`` is low; changing A/B or KEEP mode after capture cannot
    rewrite a packet already accepted by the receiver side.
    """

    PORTS = ('CLK, RESET, ACCEPT, READY, KEEP, A, B, '
             '=PICK, =STATUS, =A_KIND, =B_KIND, =PICK_KIND, '
             '=VALID, =EXCEPTION, =SOURCE_B, =OUT_VALID')
    ARGS = dict(zero_rule='signed')

    @X.hdl_process(sens='+CLK')
    def run():
        candidate = build_float_order(
            A, B,
            keep_exceptions=KEEP,
            zero_rule=zero_rule,
        )

        if RESET:
            OUT_VALID = 0
        elif OUT_VALID == 0:
            if ACCEPT:
                PICK = candidate.pick
                STATUS = candidate.status
                A_KIND = candidate.a_kind
                B_KIND = candidate.b_kind
                PICK_KIND = candidate.pick_kind
                VALID = candidate.valid
                EXCEPTION = candidate.exception
                SOURCE_B = candidate.source_b
                OUT_VALID = 1
        elif READY:
            if ACCEPT:
                PICK = candidate.pick
                STATUS = candidate.status
                A_KIND = candidate.a_kind
                B_KIND = candidate.b_kind
                PICK_KIND = candidate.pick_kind
                VALID = candidate.valid
                EXCEPTION = candidate.exception
                SOURCE_B = candidate.source_b
            else:
                OUT_VALID = 0

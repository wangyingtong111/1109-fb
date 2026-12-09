import unittest

import pyxhdl as X
from test_utils import generate_code
from pyxhdl.float_order import (
    FloatOrderPicker,
    FloatOrderModePicker,
    FloatPickFilter,
)

import verify_float_order as vfo


class TestFloatOrderReference(unittest.TestCase):

  def test_required_bit_vectors_and_order_swap(self):
    cases = [
      (16, False, 'signed', 0x0000, 0x8000, 0x0000, 0),
      (16, False, 'signed', 0x8000, 0x0000, 0x0000, 1),
      (16, False, 'signed', 0x0001, 0x0000, 0x0001, 0),
      (16, False, 'signed', 0x0000, 0x0001, 0x0001, 1),
      (16, False, 'signed', 0x3C00, 0x7E00, 0x3C00, 0),
      (16, False, 'signed', 0x7E00, 0x3C00, 0x3C00, 1),
      (16, True, 'signed', 0x3C00, 0x7E00, 0x7E00, 1),
      (16, True, 'signed', 0x7E00, 0x3C00, 0x7E00, 0),
      (16, True, 'signed', 0x7E00, 0x7E01, 0x7E01, 1),
      (16, True, 'signed', 0x7E01, 0x7E00, 0x7E01, 0),
      (32, False, 'signed', 0x00000000, 0x80000000, 0x00000000, 0),
      (32, False, 'signed', 0x80000000, 0x00000000, 0x00000000, 1),
      (32, False, 'signed', 0x00000001, 0x00000000, 0x00000001, 0),
      (32, True, 'signed', 0x3F800000, 0x7FC00000, 0x7FC00000, 1),
    ]

    for width, keep, zero_rule, left, right, expected_pick, expected_source in cases:
      with self.subTest(width=width, keep=keep, left=hex(left), right=hex(right)):
        packet = vfo.reference_packet(
            left, right, width, keep=keep, zero_rule=zero_rule)
        self.assertEqual(packet[0], expected_pick)
        self.assertEqual(packet[7], expected_source)

  def test_all_curated_pairs_are_order_invariant(self):
    for width in (16, 32):
      pairs = vfo.curated_pairs(width)
      for keep in (False, True):
        for zero_rule in ('signed', 'ieee_equal'):
          for left, right in pairs:
            first = vfo.reference_packet(
                left, right, width, keep=keep, zero_rule=zero_rule)
            second = vfo.reference_packet(
                right, left, width, keep=keep, zero_rule=zero_rule)

            self.assertEqual(first[0], second[0])
            self.assertEqual(first[4], second[4])
            self.assertEqual(first[5], second[5])
            self.assertEqual(first[6], second[6])
            self.assertEqual(first[2], second[3])
            self.assertEqual(first[3], second[2])

            relation = first[1]
            swapped_relation = second[1]
            if relation == 0:
              self.assertEqual(swapped_relation, 1)
            elif relation == 1:
              self.assertEqual(swapped_relation, 0)
            else:
              self.assertEqual(swapped_relation, relation)


class TestFloatOrderCodeGen(unittest.TestCase):

  def _picker_inputs(self, width, keep=None, runtime=False):
    inputs = {
      'A': X.mkwire(X.Float(width)),
      'B': X.mkwire(X.Float(width)),
      'PICK': X.mkreg(X.Float(width)),
      'STATUS': X.mkreg(X.Bits(3)),
      'A_KIND': X.mkreg(X.Bits(3)),
      'B_KIND': X.mkreg(X.Bits(3)),
      'PICK_KIND': X.mkreg(X.Bits(3)),
      'VALID': X.mkreg(X.BIT),
      'EXCEPTION': X.mkreg(X.BIT),
      'SOURCE_B': X.mkreg(X.BIT),
    }
    if runtime:
      inputs['KEEP'] = X.mkwire(X.BIT)
    else:
      inputs['keep_exceptions'] = keep
      inputs['zero_rule'] = 'signed'
    return inputs

  def test_bitwise_picker_generates_self_contained_verilog(self):
    for width in (16, 32):
      for keep in (False, True):
        code = '\n'.join(generate_code(
            FloatOrderPicker, self._picker_inputs(width, keep=keep), 'verilog'))
        self.assertIn('module FloatOrderPicker', code)
        self.assertNotIn('fpu_', code)
        self.assertNotIn('is_nan', code)
        self.assertNotIn('interface fpu', code)
        self.assertIn('always @(A or B)', code)
        self.assertIn('?', code)

    code = '\n'.join(generate_code(
        FloatOrderModePicker, self._picker_inputs(16, runtime=True), 'verilog'))
    self.assertIn('module FloatOrderModePicker', code)
    self.assertIn('input logic KEEP;', code)
    self.assertNotIn('fpu_', code)

    compat_inputs = {
      'A': X.mkwire(X.Float(16)),
      'B': X.mkwire(X.Float(16)),
      'PICK': X.mkreg(X.Float(16)),
      'DEFINED': X.mkreg(X.BIT),
      'zero_rule': 'signed',
    }
    compat_code = '\n'.join(generate_code(
        FloatPickFilter, compat_inputs, 'verilog'))
    self.assertIn('module FloatPickFilter', compat_code)
    self.assertNotIn('fpu_', compat_code)
    self.assertNotIn('is_nan', compat_code)
if __name__ == '__main__':
  unittest.main()

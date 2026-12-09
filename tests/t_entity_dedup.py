import re
import unittest

import py_misc_utils.utils as pyu

import pyxhdl as X

import test_utils as tu


class DedupEnt(X.Entity):

  PORTS = 'A, B, =XOUT'
  ARGS = dict(index=1, _label='')

  @X.hdl_process(sens='A, B')
  def run():
    # The "_label" argument is a debug-only tag. It must never influence the
    # generated hardware, only the "index" argument does.
    XOUT = A + B - index


class LabelOnly(X.Entity):

  PORTS = 'A, B, =XOUT1, =XOUT2'

  @X.hdl_process(sens='A, B', kind=X.ROOT_PROCESS)
  def root():
    # Same functional arguments, only the debug label differs: a single
    # effective "DedupEnt" definition must be generated and instantiated twice.
    DedupEnt(A=A, B=B, XOUT=XOUT1, index=5, _label='lane0')
    DedupEnt(A=A, B=B, XOUT=XOUT2, index=5, _label='lane2')


class TypeDistinct(X.Entity):

  PORTS = 'A, B, =XOUT1, =XOUT2'

  @X.hdl_process(sens='A, B', kind=X.ROOT_PROCESS)
  def root():
    # Values compare equal in Python (1 == 1.0) but have a different type and
    # therefore drive different hardware: they must remain separate versions.
    DedupEnt(A=A, B=B, XOUT=XOUT1, index=1)
    DedupEnt(A=A, B=B, XOUT=XOUT2, index=1.0)


def _generated_modules(code, backend):
  if backend == 'verilog':
    return re.findall(r'^module (\w+)', '\n'.join(code), flags=re.MULTILINE)

  return re.findall(r'architecture \w+ of (\w+)', '\n'.join(code))


class TestEntityDedup(unittest.TestCase):

  def _check(self, obj, inputs, expected_entities):
    for backend, _ in X.Emitter.available():
      code = tu.generate_code(obj, inputs, backend)
      modules = [name for name in _generated_modules(code, backend)
                 if name.startswith('DedupEnt')]

      self.assertEqual(sorted(modules), sorted(expected_entities),
                       msg=f'backend={backend}')

  def test_label_does_not_duplicate(self):
    inputs = dict(
      A=X.mkwire(X.UINT8),
      B=X.mkwire(X.UINT16),
      XOUT1=X.mkwire(X.UINT8),
      XOUT2=X.mkwire(X.UINT8),
    )

    tu.run(self, tu.test_name(self, pyu.fname()), LabelOnly, inputs)

    self._check(LabelOnly, inputs, ['DedupEnt'])

  def test_type_distinct_keeps_versions(self):
    inputs = dict(
      A=X.mkwire(X.UINT8),
      B=X.mkwire(X.UINT16),
      XOUT1=X.mkwire(X.UINT8),
      XOUT2=X.mkwire(X.UINT8),
    )

    tu.run(self, tu.test_name(self, pyu.fname()), TypeDistinct, inputs)

    self._check(TypeDistinct, inputs, ['DedupEnt', 'DedupEnt_V1'])

from __future__ import absolute_import
from __future__ import print_function
import os
import shutil
import subprocess
import tempfile

import veriloggen
import types_fixed_compare as tb


def _have(tool):
    return shutil.which(tool) is not None


def test_reference_model_identifies_equal_scaled_codes():
    # 16 @ point 4 and 128 @ point 7 both represent 1.0.
    entry = (16, 128, 4, 7, 1, 1)
    eq, lt, gt, select, value = tb.reference(entry)
    assert (eq, lt, gt) == (1, 0, 0)


def test_reference_model_strict_direction_one_unit_apart():
    eq, lt, gt, _, _ = tb.reference((16, 17, 4, 4, 1, 1))
    assert (eq, lt, gt) == (0, 1, 0)
    eq, lt, gt, _, _ = tb.reference((17, 16, 4, 4, 1, 1))
    assert (eq, lt, gt) == (0, 0, 1)


def test_reference_model_keeps_negative_signed_distinct_from_unsigned():
    # Signed -1 must never be read as a large unsigned magnitude.
    eq, lt, gt, select, value = tb.reference((0xFF, 1, 0, 0, 1, 0))
    assert (eq, lt, gt) == (0, 1, 0)
    assert select == 1 and value == 1


def test_reference_model_unsigned_large_beats_signed_negative():
    # Unsigned 0x800 (2048) must stay larger than signed 0x80 (-128).
    eq, lt, gt, select, value = tb.reference((0x80, 0x800, 0, 0, 1, 0))
    assert (eq, lt, gt) == (0, 1, 0)
    assert select == 1 and value == 0x800
    # Reversed operands keep the strict opposite direction.
    eq, lt, gt, select, value = tb.reference((0x800, 0x80, 0, 0, 0, 1))
    assert (eq, lt, gt) == (0, 0, 1)
    assert select == 0 and value == 0x800


def test_reference_model_different_fractional_points_can_be_equal():
    # 15 @ point 0 and 240 @ point 4 both represent 15.
    eq, lt, gt, _, value = tb.reference((0x0F, 0x0F0, 0, 4, 0, 0))
    assert (eq, lt, gt) == (1, 0, 0)
    assert value == 0x0F


def test_sixty_four_beats_under_backpressure():
    veriloggen.reset()
    module = tb.mkTest(count=64)

    if not (_have('iverilog') and _have('vvp')):
        # Still validate code generation where no simulator is available.
        module.to_verilog()
        return

    verilog_text = module.to_verilog()

    # iverilog needs real files; try every plausible temp location and skip
    # the simulation only when the sandbox forbids creating any.
    candidates = [os.getcwd(), tempfile.gettempdir()]
    workdir = None
    for base in candidates:
        try:
            workdir = tempfile.mkdtemp(prefix='fixed_compare_', dir=base)
            src = os.path.join(workdir, 'tb.v')
            with open(src, 'w') as handle:
                handle.write(verilog_text)
            break
        except (OSError, IOError):
            workdir = None

    if workdir is None:
        import pytest
        pytest.skip('simulation work directory is not writable in sandbox')

    try:
        src = os.path.join(workdir, 'tb.v')
        out = os.path.join(workdir, 'tb.out')
        subprocess.check_call(
            ['iverilog', '-g2012', '-s', 'test', '-o', out, src])
        result = subprocess.check_output(['vvp', out],
                                         universal_newlines=True)
        assert 'RESULT errors=0 received=64' in result
        assert 'MISMATCH' not in result
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

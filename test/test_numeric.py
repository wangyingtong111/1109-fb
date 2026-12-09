import re
import unittest

from gateforge.compiler import CompileModuleToString
from gateforge.core import CompileCtx, RenderCtx
from gateforge.dsl import cond, const, wire


class TestNumericExpressions(unittest.TestCase):

    def setUp(self):
        self.compileCtx = CompileCtx("numeric")
        CompileCtx.Open(self.compileCtx, 0)


    def tearDown(self):
        CompileCtx.Close()


    def test_plain_expression_keeps_legacy_semantics(self):
        a = wire("a", 8)
        b = wire("b", 7)
        expr = a + b
        self.assertFalse(expr.isNumeric)
        self.assertFalse(expr.isSigned)
        self.assertEqual(expr.vectorSize, 8)


    def test_signed_operation_is_self_determined(self):
        a = wire("a", 8)
        b = wire("b", 7)
        c = wire("c", 6)
        expr = (a.signed + b).sra(c)
        self.assertTrue(expr.isNumeric)
        self.assertTrue(expr.isSigned)
        # Addition keeps one guard bit. The shift keeps the left operand width.
        self.assertEqual(expr.vectorSize, 9)
        self.assertTrue(expr.lhs.isSigned)
        self.assertEqual(expr.lhs.vectorSize, 9)
        self.assertEqual((a.signed + b + c).vectorSize, 10)


    def test_unsigned_numeric_operation_is_opt_in(self):
        a = wire("a", 8)
        b = wire("b", 7)
        expr = a.unsigned + b
        self.assertTrue(expr.isNumeric)
        self.assertFalse(expr.isSigned)
        self.assertEqual(expr.vectorSize, 9)


    def test_slice_inherits_signed_interpretation(self):
        a = wire("a", 8)
        expr = a.signed[3:0]
        self.assertTrue(expr.isNumeric)
        self.assertTrue(expr.isSigned)
        self.assertEqual(expr.vectorSize, 4)


    def test_unbound_positive_constant_stays_positive(self):
        ctx = RenderCtx()
        import io
        with io.StringIO() as output:
            const(1).RenderSignedLiteral(ctx.CreateNested(output))
            self.assertEqual(output.getvalue(), "2'sh1")
        with io.StringIO() as output:
            const(125, 7).RenderSignedLiteral(ctx.CreateNested(output))
            self.assertEqual(output.getvalue(), "7'sh7d")


class TestNumericCompilation(unittest.TestCase):

    def test_shared_signed_expression_is_materialized_once(self):
        def design():
            raw = wire("raw", 8).input.port
            bias = wire("bias", 7).input.port
            distance = wire("distance", 4).input.port
            narrow = wire("narrow", 8).output.port
            wide = wire("wide", 12).output.port
            correction = (raw.signed + bias).sra(distance)
            narrow <<= correction
            wide <<= correction

        hdl = CompileModuleToString(design)
        self.assertEqual(hdl.count(" + "), 1)
        self.assertEqual(hdl.count(">>>"), 1)
        assignments = dict(re.findall(r"assign (narrow|wide) = (w_\d+);", hdl))
        self.assertEqual(assignments["narrow"], assignments["wide"])


    def test_shared_conditional_is_materialized_once(self):
        def design():
            sel = wire("sel").input.port
            raw = wire("raw", 8).input.port
            bias = wire("bias", 7).input.port
            narrow = wire("narrow", 8).output.port
            wide = wire("wide", 12).output.port
            value = cond(sel, raw.signed, bias)
            narrow <<= value
            wide <<= value

        hdl = CompileModuleToString(design)
        self.assertEqual(hdl.count(" ? "), 1)
        assignments = dict(re.findall(r"assign (narrow|wide) = (w_\d+);", hdl))
        self.assertEqual(assignments["narrow"], assignments["wide"])


    def test_signed_literal_uses_own_width(self):
        ctx = RenderCtx()
        import io
        with io.StringIO() as output:
            const(0x7D, 7).RenderSignedLiteral(ctx.CreateNested(output))
            self.assertEqual(output.getvalue(), "7'sh7d")


if __name__ == "__main__":
    unittest.main()

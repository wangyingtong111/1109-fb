import unittest

from amaranth.lib import wiring
from amaranth.lib.wiring import Out

from amaranth_soc.periph import *
from amaranth_soc.memory import MemoryMap
from amaranth_soc import event


class _MockResource(wiring.Component):
    foo: Out(1)

    def __init__(self, name):
        self._name = name

    def __repr__(self):
        return f"_MockResource('{self._name}')"


class ConstantBoolTestCase(unittest.TestCase):
    def test_init(self):
        a = ConstantBool(True)
        b = ConstantBool(False)
        self.assertTrue(a.value)
        self.assertFalse(b.value)

    def test_value_wrong(self):
        with self.assertRaisesRegex(TypeError, r"Value must be a bool, not 'foo'"):
            ConstantBool("foo")

    def test_repr(self):
        self.assertEqual(repr(ConstantBool(True)), "ConstantBool(True)")


class ConstantIntTestCase(unittest.TestCase):
    def test_init(self):
        c = ConstantInt(5, width=8, signed=True)
        self.assertEqual(c.value,  5)
        self.assertEqual(c.width,  8)
        self.assertEqual(c.signed, True)

    def test_init_default(self):
        c = ConstantInt(5)
        self.assertEqual(c.value,  5)
        self.assertEqual(c.width,  3)
        self.assertEqual(c.signed, False)

    def test_value_wrong(self):
        with self.assertRaisesRegex(TypeError, r"Value must be an integer, not 'foo'"):
            ConstantInt("foo")

    def test_width_wrong(self):
        with self.assertRaisesRegex(TypeError, r"Width must be an integer, not 'foo'"):
            ConstantInt(5, width="foo")

    def test_width_overflow(self):
        with self.assertRaisesRegex(ValueError,
                r"Width must be greater than or equal to the number of bits needed to represent 5"):
            ConstantInt(5, width=1)

    def test_signed_wrong(self):
        with self.assertRaisesRegex(TypeError, r"Signedness must be a bool, not 'foo'"):
            ConstantInt(5, signed="foo")

    def test_repr(self):
        self.assertEqual(
            repr(ConstantInt(-5, width=8, signed=True)),
            "ConstantInt(-5, width=8, signed=True)"
        )

    def test_range(self):
        self.assertEqual(ConstantInt(0, width=8, signed=False).min, 0)
        self.assertEqual(ConstantInt(0, width=8, signed=False).max, 255)
        self.assertEqual(ConstantInt(0, width=8, signed=True).min, -128)
        self.assertEqual(ConstantInt(0, width=8, signed=True).max, 127)
        self.assertEqual(ConstantInt(0, width=16, signed=True).min, -32768)
        self.assertEqual(ConstantInt(0, width=16, signed=True).max, 32767)

    def test_validate(self):
        # Same 8-bit bit pattern (0xFF), opposite declared meanings: both are valid on their own.
        ConstantInt(-1,   width=8, signed=True ).validate()
        ConstantInt(255,  width=8, signed=False).validate()
        # Signed boundaries.
        ConstantInt(-128, width=8, signed=True ).validate()
        ConstantInt(127,  width=8, signed=True ).validate()
        # Unsigned boundaries.
        ConstantInt(0,    width=8, signed=False).validate()
        ConstantInt(255,  width=8, signed=False).validate()
        # Wider declaration keeps its own range.
        ConstantInt(200,  width=16, signed=True ).validate()

    def test_validate_unsigned_negative(self):
        constant = ConstantInt(-1, width=8, signed=False)
        with self.assertRaisesRegex(
                ConstantError,
                r"constant sensor.OFFSET = -1 cannot be represented as an unsigned 8-bit integer "
                r"\(valid range: 0\.\.255\)"):
            constant.validate(path=(("sensor",), "OFFSET"))

    def test_validate_signed_overflow(self):
        constant = ConstantInt(200, width=8, signed=True)
        with self.assertRaisesRegex(
                ConstantError,
                r"constant sensor.LIMIT = 200 cannot be represented as a signed 8-bit integer "
                r"\(valid range: -128\.\.127\)"):
            constant.validate(path=(("sensor",), "LIMIT"))

    def test_validate_signed_underflow(self):
        # The constructor already guarantees that a negative value has enough magnitude bits for
        # its own width; the lower signed boundary must therefore validate cleanly.
        ConstantInt(-128, width=8, signed=True).validate()
        ConstantInt(-32768, width=16, signed=True).validate()

    def test_validate_path_with_integer_name(self):
        with self.assertRaisesRegex(ConstantError,
                r"constant bank.3.BAD = -1 cannot be represented as an unsigned 8-bit integer"):
            ConstantInt(-1, width=8, signed=False).validate(path=(("bank", 3), "BAD"))


class ConstantMapTestCase(unittest.TestCase):
    def test_init(self):
        constant_map = ConstantMap(A=5, B=True, C=ConstantBool(False))
        self.assertEqual(
            repr(constant_map), "ConstantMap(["
            "('A', ConstantInt(5, width=3, signed=False)), "
            "('B', ConstantBool(True)), "
            "('C', ConstantBool(False))])",
        )

    def test_init_wrong_value(self):
        with self.assertRaisesRegex(TypeError,
                r"Constant value must be an instance of ConstantValue, not \('foo', 'bar'\)"):
            ConstantMap(A=("foo", "bar"))

    def test_getitem(self):
        a = ConstantInt(1)
        b = ConstantBool(False)
        constant_map = ConstantMap(A=a, B=b)
        self.assertIs(constant_map["A"], a)
        self.assertIs(constant_map["B"], b)

    def test_iter(self):
        a = ConstantInt(1)
        b = ConstantBool(False)
        constant_map = ConstantMap(B=b, A=a)
        self.assertEqual(list(constant_map.items()), [
            ("B", b),
            ("A", a),
        ])

    def test_len(self):
        a = ConstantInt(1)
        b = ConstantBool(False)
        constant_map = ConstantMap(B=b, A=a)
        self.assertEqual(len(constant_map), 2)

    def test_validate(self):
        constant_map = ConstantMap(
            LIMIT=ConstantInt(-128, width=8, signed=True),
            MASK=ConstantInt(255, width=8, signed=False),
            ENABLE=ConstantBool(True),
        )
        constant_map.validate()
        constant_map.validate(path=(("sensor",),))

    def test_validate_wrong(self):
        constant_map = ConstantMap(BAD=ConstantInt(-1, width=8, signed=False))
        with self.assertRaisesRegex(ConstantError,
                r"constant sensor.BAD = -1 cannot be represented as an unsigned 8-bit integer"):
            constant_map.validate(path=(("sensor",),))

    def test_validate_wrong_without_path(self):
        constant_map = ConstantMap(BAD=ConstantInt(200, width=8, signed=True))
        with self.assertRaisesRegex(ConstantError, r"constant BAD = 200"):
            constant_map.validate()


class PeripheralInfoTestCase(unittest.TestCase):
    def test_memory_map(self):
        memory_map = MemoryMap(addr_width=1, data_width=8)
        info = PeripheralInfo(memory_map=memory_map)
        self.assertIs(info.memory_map, memory_map)

    def test_memory_map_frozen(self):
        memory_map = MemoryMap(addr_width=1, data_width=8)
        info = PeripheralInfo(memory_map=memory_map)
        with self.assertRaisesRegex(ValueError,
                r"Memory map has been frozen. Cannot add resource 'a'"):
            memory_map.add_resource("a", name="foo", size=3)

    def test_memory_map_wrong(self):
        with self.assertRaisesRegex(TypeError,
                r"Memory map must be an instance of MemoryMap, not 'foo'"):
            info = PeripheralInfo(memory_map="foo")

    def test_irq(self):
        memory_map = MemoryMap(addr_width=1, data_width=8)
        irq = event.Source.Signature().create(path=("irq",))
        info = PeripheralInfo(memory_map=memory_map, irq=irq)
        self.assertIs(info.irq, irq)

    def test_irq_none(self):
        memory_map = MemoryMap(addr_width=1, data_width=8)
        info = PeripheralInfo(memory_map=memory_map, irq=None)
        with self.assertRaisesRegex(NotImplementedError,
                r"Peripheral info does not have an IRQ line"):
            info.irq

    def test_irq_default(self):
        memory_map = MemoryMap(addr_width=1, data_width=8)
        info = PeripheralInfo(memory_map=memory_map)
        with self.assertRaisesRegex(NotImplementedError,
                r"Peripheral info does not have an IRQ line"):
            info.irq

    def test_irq_wrong(self):
        memory_map = MemoryMap(addr_width=1, data_width=8)
        with self.assertRaisesRegex(TypeError,
                r"IRQ line must be an instance of event.Source, not 'foo'"):
            info = PeripheralInfo(memory_map=memory_map, irq="foo")

    def test_constant_map(self):
        constant_map = ConstantMap()
        memory_map = MemoryMap(addr_width=1, data_width=8)
        info = PeripheralInfo(memory_map=memory_map, constant_map=constant_map)
        self.assertIs(info.constant_map, constant_map)

    def test_constant_map_none(self):
        memory_map = MemoryMap(addr_width=1, data_width=8)
        info = PeripheralInfo(memory_map=memory_map, constant_map=None)
        self.assertIsInstance(info.constant_map, ConstantMap)
        self.assertEqual(info.constant_map, {})

    def test_constant_map_default(self):
        memory_map = MemoryMap(addr_width=1, data_width=8)
        info = PeripheralInfo(memory_map=memory_map)
        self.assertIsInstance(info.constant_map, ConstantMap)
        self.assertEqual(info.constant_map, {})

    def test_constant_map_wrong(self):
        memory_map = MemoryMap(addr_width=1, data_width=8)
        with self.assertRaisesRegex(TypeError,
                r"Constant map must be an instance of ConstantMap, not 'foo'"):
            info = PeripheralInfo(memory_map=memory_map, constant_map="foo")

    def test_registry(self):
        memory_map = MemoryMap(addr_width=1, data_width=8)
        info = PeripheralInfo(memory_map=memory_map)
        self.assertIs(PeripheralInfo.from_memory_map(memory_map), info)
        self.assertIsNone(PeripheralInfo.from_memory_map(
            MemoryMap(addr_width=1, data_width=8)))

    def test_registry_wrong(self):
        with self.assertRaisesRegex(TypeError,
                r"Memory map must be an instance of MemoryMap, not 'foo'"):
            PeripheralInfo.from_memory_map("foo")

    def test_registry_does_not_keep_objects_alive(self):
        import gc
        import weakref
        from amaranth_soc import periph

        memory_map = MemoryMap(addr_width=1, data_width=8)
        info = PeripheralInfo(memory_map=memory_map)
        map_ref = weakref.ref(memory_map)
        info_ref = weakref.ref(info)
        del memory_map, info
        gc.collect()
        self.assertIsNone(map_ref())
        self.assertIsNone(info_ref())
        self.assertEqual(periph._peripheral_infos, {})

    def test_registry_id_reuse(self):
        import gc

        memory_map = MemoryMap(addr_width=1, data_width=8)
        PeripheralInfo(memory_map=memory_map)
        del memory_map
        gc.collect()
        # A freshly allocated memory map must not be confused with the collected one.
        fresh_map = MemoryMap(addr_width=1, data_width=8)
        self.assertIsNone(PeripheralInfo.from_memory_map(fresh_map))

    def test_validate(self):
        memory_map = MemoryMap(addr_width=1, data_width=8)
        info = PeripheralInfo(memory_map=memory_map, constant_map=ConstantMap(
            GOOD=ConstantInt(5, width=8, signed=True)))
        info.validate()
        info.validate(path=(("top",),))

    def test_validate_wrong(self):
        memory_map = MemoryMap(addr_width=1, data_width=8)
        info = PeripheralInfo(memory_map=memory_map, constant_map=ConstantMap(
            BAD=ConstantInt(-1, width=8, signed=False)))
        with self.assertRaisesRegex(ConstantError,
                r"constant top.BAD = -1 cannot be represented as an unsigned 8-bit integer"):
            info.validate(path=(("top",),))


class ConstantEntryTestCase(unittest.TestCase):
    def test_init(self):
        constant = ConstantInt(255, width=8, signed=False)
        entry = ConstantEntry((("sensor",),), "MASK", constant)
        self.assertEqual(entry.path, (("sensor",),))
        self.assertEqual(entry.name, "MASK")
        self.assertIs(entry.constant, constant)
        self.assertEqual(entry.declaration_path, (("sensor",), "MASK"))

    def test_unpack(self):
        constant = ConstantBool(True)
        path, name, unpacked = ConstantEntry((), "ENABLE", constant)
        self.assertEqual(path, ())
        self.assertEqual(name, "ENABLE")
        self.assertIs(unpacked, constant)

    def test_validate(self):
        entry = ConstantEntry((("sensor",),), "OFFSET",
                              ConstantInt(-1, width=8, signed=False))
        with self.assertRaisesRegex(ConstantError,
                r"constant sensor.OFFSET = -1 cannot be represented as an unsigned 8-bit integer"):
            entry.validate()

    def test_eq_repr(self):
        constant = ConstantInt(255, width=8)
        a = ConstantEntry((("sensor",),), "MASK", constant)
        b = ConstantEntry((("sensor",),), "MASK", constant)
        self.assertEqual(a, b)
        self.assertNotEqual(a, "foo")
        self.assertEqual(repr(a),
            "ConstantEntry((('sensor',),), 'MASK', "
            "ConstantInt(255, width=8, signed=False))")
        self.assertNotEqual(
            a, ConstantEntry((("other",),), "MASK", constant))
        self.assertNotEqual(
            a, ConstantEntry((("sensor",),), "OTHER", constant))


class PeripheralInfoQueryTestCase(unittest.TestCase):
    def setUp(self):
        # Keep the peripheral metadata of subordinate memory maps alive for the duration of the
        # test, just like a real peripheral keeps a reference to its own PeripheralInfo.
        self._infos = []

    def _make_info(self, memory_map, **constants):
        info = PeripheralInfo(memory_map=memory_map,
                              constant_map=ConstantMap(**constants))
        self._infos.append(info)
        return info

    def test_local_constants(self):
        memory_map = MemoryMap(addr_width=1, data_width=8)
        info = self._make_info(
            memory_map,
            LIMIT=ConstantInt(-128, width=8, signed=True),
            MASK=ConstantInt(255, width=8, signed=False),
            ENABLE=ConstantBool(True),
        )
        entries = info.query_constants()
        self.assertEqual([(e.path, e.name) for e in entries], [
            ((), "LIMIT"),
            ((), "MASK"),
            ((), "ENABLE"),
        ])
        limit, mask, enable = (e.constant for e in entries)
        # Same-width opposite-boundary constants keep their declared interpretation.
        self.assertEqual((limit.value, limit.width, limit.signed), (-128, 8, True))
        self.assertEqual((mask.value, mask.width, mask.signed), (255, 8, False))
        self.assertIsInstance(enable, ConstantBool)
        self.assertTrue(enable.value)

    def test_default_width_and_explicit_widths(self):
        memory_map = MemoryMap(addr_width=1, data_width=8)
        info = self._make_info(
            memory_map,
            DEFAULT=ConstantInt(5),
            OCTET=ConstantInt(5, width=8),
            SHORT=ConstantInt(5, width=16, signed=True),
            PLAIN_INT=7,
            PLAIN_BOOL=False,
        )
        entries = {e.name: e.constant for e in info.query_constants()}
        self.assertEqual((entries["DEFAULT"].width, entries["DEFAULT"].signed), (3, False))
        self.assertEqual((entries["OCTET"].width, entries["OCTET"].signed), (8, False))
        self.assertEqual((entries["SHORT"].width, entries["SHORT"].signed), (16, True))
        self.assertEqual((entries["PLAIN_INT"].width, entries["PLAIN_INT"].signed), (3, False))
        self.assertIsInstance(entries["PLAIN_BOOL"], ConstantBool)

    def test_two_layer_windows(self):
        root = MemoryMap(addr_width=32, data_width=8)
        outer = MemoryMap(addr_width=16, data_width=8)
        inner = MemoryMap(addr_width=8, data_width=8)
        outer.add_window(inner, name=("inner",))
        root.add_window(outer, name=("outer",))
        self._make_info(inner, DEEP=ConstantInt(1, width=8))

        info = PeripheralInfo(memory_map=root)
        entries = info.query_constants()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].declaration_path, (("outer",), ("inner",), "DEEP"))
        self.assertEqual(entries[0].constant.value, 1)

    def test_same_named_subperipherals_keep_own_constants(self):
        root = MemoryMap(addr_width=32, data_width=8)
        first = MemoryMap(addr_width=8, data_width=8)
        second = MemoryMap(addr_width=8, data_width=8)
        root.add_window(first, name=("u",))
        root.add_window(second, name=("v",))
        self._make_info(first, X=ConstantInt(255, width=8, signed=False))
        self._make_info(second, X=ConstantInt(-1, width=8, signed=True))

        info = PeripheralInfo(memory_map=root)
        entries = info.query_constants()
        self.assertEqual([e.declaration_path for e in entries], [
            (("u",), "X"),
            (("v",), "X"),
        ])
        # The duplicated short name resolves to each instance's own width and interpretation.
        self.assertEqual((entries[0].constant.value, entries[0].constant.signed), (255, False))
        self.assertEqual((entries[1].constant.value, entries[1].constant.signed), (-1, True))

    def test_branch_without_info_is_skipped(self):
        root = MemoryMap(addr_width=32, data_width=8)
        good = MemoryMap(addr_width=8, data_width=8)
        dumb = MemoryMap(addr_width=8, data_width=8)
        good.add_resource(_MockResource("reg"), name=("reg",), size=1)
        root.add_window(good, name=("good",))
        root.add_window(dumb, name=("dumb",))
        self._make_info(good, OK=ConstantInt(1, width=8))
        # ``dumb`` has neither PeripheralInfo nor constants; it must not block the good branch.

        info = PeripheralInfo(memory_map=root)
        entries = info.query_constants()
        self.assertEqual([e.declaration_path for e in entries], [(("good",), "OK")])

    def test_invalid_branch_does_not_block_other_branch(self):
        root = MemoryMap(addr_width=32, data_width=8)
        good = MemoryMap(addr_width=8, data_width=8)
        bad = MemoryMap(addr_width=8, data_width=8)
        root.add_window(good, name=("good",))
        root.add_window(bad, name=("bad",))
        self._make_info(good, OK=ConstantInt(1, width=8))
        self._make_info(bad, BAD=ConstantInt(-1, width=8, signed=False))

        info = PeripheralInfo(memory_map=root)
        entries, errors = info.query_constants(raise_on_error=False)
        self.assertEqual([e.declaration_path for e in entries], [(("good",), "OK")])
        self.assertEqual(len(errors), 1)
        self.assertRegex(
            str(errors[0]),
            r"constant bad.BAD = -1 cannot be represented as an unsigned 8-bit integer")

    def test_invalid_raises_with_full_path(self):
        root = MemoryMap(addr_width=32, data_width=8)
        bad = MemoryMap(addr_width=8, data_width=8)
        root.add_window(bad, name=("bad",))
        self._make_info(bad, BAD=ConstantInt(200, width=8, signed=True))

        info = PeripheralInfo(memory_map=root)
        with self.assertRaisesRegex(
                ConstantError,
                r"constant bad.BAD = 200 cannot be represented as a signed 8-bit integer "
                r"\(valid range: -128\.\.127\)"):
            info.query_constants()

    def test_select_branch_only(self):
        root = MemoryMap(addr_width=32, data_width=8)
        first = MemoryMap(addr_width=8, data_width=8)
        second = MemoryMap(addr_width=8, data_width=8)
        root.add_window(first, name=("u",))
        root.add_window(second, name=("v",))
        self._make_info(first, X=ConstantInt(1, width=8))
        self._make_info(second, X=ConstantInt(2, width=8))

        info = PeripheralInfo(memory_map=root)
        entries = info.query_constants(path=(("v",),))
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].declaration_path, (("v",), "X"))
        self.assertEqual(entries[0].constant.value, 2)

    def test_select_nested_branch(self):
        root = MemoryMap(addr_width=32, data_width=8)
        outer = MemoryMap(addr_width=16, data_width=8)
        inner = MemoryMap(addr_width=8, data_width=8)
        other = MemoryMap(addr_width=8, data_width=8)
        outer.add_window(inner, name=("inner",))
        root.add_window(outer, name=("outer",))
        root.add_window(other, name=("other",))
        self._make_info(inner, DEEP=ConstantInt(1, width=8))
        self._make_info(other, SIDE=ConstantInt(2, width=8))

        info = PeripheralInfo(memory_map=root)
        entries = info.query_constants(path=(("outer",), ("inner",)))
        self.assertEqual([e.declaration_path for e in entries],
                         [(("outer",), ("inner",), "DEEP")])

    def test_select_branch_missing(self):
        root = MemoryMap(addr_width=32, data_width=8)
        info = PeripheralInfo(memory_map=root)
        with self.assertRaises(KeyError):
            info.query_constants(path=(("nope",),))

    def test_repeated_query_is_stable(self):
        root = MemoryMap(addr_width=32, data_width=8)
        first = MemoryMap(addr_width=8, data_width=8)
        second = MemoryMap(addr_width=8, data_width=8)
        root.add_window(first, name=("u",))
        root.add_window(second, name=("v",))
        self._make_info(first, X=ConstantInt(1, width=8))
        self._make_info(second, X=ConstantInt(2, width=8))

        info = PeripheralInfo(memory_map=root)
        first_result = info.query_constants()
        second_result = info.query_constants()
        self.assertEqual(
            [e.declaration_path for e in first_result],
            [e.declaration_path for e in second_result])
        # Entries still point at the originally declared constant objects.
        self.assertIs(first_result[0].constant, second_result[0].constant)

    def test_duplicate_short_names_stable_order(self):
        root = MemoryMap(addr_width=32, data_width=8)
        for window_name in ("a", "b", "c"):
            window = MemoryMap(addr_width=8, data_width=8)
            root.add_window(window, name=(window_name,))
            self._make_info(window, SAME=ConstantInt(1, width=8))

        info = PeripheralInfo(memory_map=root)
        entries = info.query_constants()
        self.assertEqual([e.path for e in entries], [
            (("a",),), (("b",),), (("c",),),
        ])
        self.assertTrue(all(e.name == "SAME" for e in entries))

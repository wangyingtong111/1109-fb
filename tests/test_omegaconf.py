import pathlib
import platform
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Tuple, Union

from pytest import mark, param, raises

from omegaconf import (
    MISSING,
    BooleanNode,
    BytesNode,
    DictConfig,
    EnumNode,
    FloatNode,
    IntegerNode,
    ListConfig,
    MissingMandatoryValue,
    OmegaConf,
    PathNode,
    StringNode,
    TupleConfig,
    UnionNode,
)
from omegaconf._utils import _is_none
from omegaconf.errors import (
    ConfigKeyError,
    InterpolationKeyError,
    InterpolationResolutionError,
    InterpolationToMissingValueError,
    ReadonlyConfigError,
    UnsupportedInterpolationType,
)
from tests import Color, ConcretePlugin, IllegalType, StructuredWithMissing


@mark.parametrize(
    "cfg, key, expected_is_missing, expectation",
    [
        ({}, "foo", False, raises(ConfigKeyError)),
        ({"foo": True}, "foo", False, nullcontext()),
        ({"foo": "${no_such_key}"}, "foo", False, raises(InterpolationKeyError)),
        ({"foo": MISSING}, "foo", True, raises(MissingMandatoryValue)),
        param(
            {"foo": "${bar}", "bar": DictConfig(content=MISSING)},
            "foo",
            False,
            raises(InterpolationToMissingValueError),
            id="missing_interpolated_dict",
        ),
        param(
            {"foo": ListConfig(content="???")},
            "foo",
            True,
            raises(MissingMandatoryValue),
            id="missing_list",
        ),
        param(
            {"foo": DictConfig(content="???")},
            "foo",
            True,
            raises(MissingMandatoryValue),
            id="missing_dict",
        ),
        param(
            {"foo": ListConfig(content="${missing}"), "missing": "???"},
            "foo",
            False,
            raises(InterpolationToMissingValueError),
            id="missing_list_interpolation",
        ),
        param(
            {"foo": DictConfig(content="${missing}"), "missing": "???"},
            "foo",
            False,
            raises(InterpolationToMissingValueError),
            id="missing_dict_interpolation",
        ),
        (
            {"foo": "${bar}", "bar": MISSING},
            "foo",
            False,
            raises(InterpolationToMissingValueError),
        ),
        (
            {"foo": "foo_${bar}", "bar": MISSING},
            "foo",
            False,
            raises(InterpolationToMissingValueError),
        ),
        (
            {"foo": "${unknown_resolver:foo}"},
            "foo",
            False,
            raises(UnsupportedInterpolationType),
        ),
        ({"foo": StringNode(value="???")}, "foo", True, raises(MissingMandatoryValue)),
        (
            {"foo": StringNode(value="???"), "inter": "${foo}"},
            "inter",
            False,
            raises(InterpolationToMissingValueError),
        ),
        (StructuredWithMissing, "num", True, raises(MissingMandatoryValue)),
        (StructuredWithMissing, "opt_num", True, raises(MissingMandatoryValue)),
        (StructuredWithMissing, "dict", True, raises(MissingMandatoryValue)),
        (StructuredWithMissing, "opt_dict", True, raises(MissingMandatoryValue)),
        (StructuredWithMissing, "list", True, raises(MissingMandatoryValue)),
        (StructuredWithMissing, "opt_list", True, raises(MissingMandatoryValue)),
        (StructuredWithMissing, "user", True, raises(MissingMandatoryValue)),
        (StructuredWithMissing, "opt_user", True, raises(MissingMandatoryValue)),
        (
            StructuredWithMissing,
            "inter_user",
            False,
            raises(InterpolationToMissingValueError),
        ),
        (
            StructuredWithMissing,
            "inter_opt_user",
            False,
            raises(InterpolationToMissingValueError),
        ),
        (
            StructuredWithMissing,
            "inter_num",
            False,
            raises(InterpolationToMissingValueError),
        ),
    ],
)
def test_is_missing(
    cfg: Any, key: str, expected_is_missing: bool, expectation: Any
) -> None:
    cfg_obj: Any = OmegaConf.create(cfg)
    with expectation:
        cfg_obj[key]

    assert OmegaConf.is_missing(cfg_obj, key) == expected_is_missing
    OmegaConf.set_struct(cfg_obj, True)
    assert OmegaConf.is_missing(cfg_obj, key) == expected_is_missing
    OmegaConf.set_readonly(cfg_obj, True)
    assert OmegaConf.is_missing(cfg_obj, key) == expected_is_missing


@mark.filterwarnings("ignore:Implicit conversion from:FutureWarning")
def test_is_missing_resets() -> None:
    cfg = OmegaConf.structured(StructuredWithMissing)
    assert OmegaConf.is_missing(cfg, "dict")
    cfg.dict = {}
    assert not OmegaConf.is_missing(cfg, "dict")

    assert OmegaConf.is_missing(cfg, "list")
    cfg.list = [1, 2, 3]
    assert not OmegaConf.is_missing(cfg, "list")
    cfg.list = "???"
    assert OmegaConf.is_missing(cfg, "list")


@mark.parametrize(
    "cfg, expected",
    [
        (None, False),
        ({}, False),
        ([], False),
        ("aa", False),
        (10, False),
        (True, False),
        (bool, False),
        (Path, False),
        (Path("hello.txt"), False),
        (StringNode("foo"), False),
        (ConcretePlugin, False),
        (ConcretePlugin(), False),
        (OmegaConf.create({}), True),
        (OmegaConf.create([]), True),
        (OmegaConf.structured(ConcretePlugin), True),
        (OmegaConf.structured(ConcretePlugin()), True),
    ],
)
def test_is_config(cfg: Any, expected: bool) -> None:
    assert OmegaConf.is_config(cfg) == expected


@mark.parametrize(
    "cfg, expected",
    [
        (None, False),
        ({}, False),
        ([], False),
        ("aa", False),
        (10, False),
        (True, False),
        (bool, False),
        (Path, False),
        (Path("hello.txt"), False),
        (StringNode("foo"), False),
        (ConcretePlugin, False),
        (ConcretePlugin(), False),
        (OmegaConf.create({}), False),
        (OmegaConf.create([]), True),
        (OmegaConf.structured(ConcretePlugin), False),
        (OmegaConf.structured(ConcretePlugin()), False),
    ],
)
def test_is_list(cfg: Any, expected: bool) -> None:
    assert OmegaConf.is_list(cfg) == expected


@mark.parametrize(
    "cfg, expected",
    [
        (None, False),
        ({}, False),
        ([], False),
        ("aa", False),
        (10, False),
        (True, False),
        (bool, False),
        (Path, False),
        (Path("hello.txt"), False),
        (StringNode("foo"), False),
        (ConcretePlugin, False),
        (ConcretePlugin(), False),
        (OmegaConf.create({}), True),
        (OmegaConf.create([]), False),
        (OmegaConf.structured(ConcretePlugin), True),
        (OmegaConf.structured(ConcretePlugin()), True),
    ],
)
def test_is_dict(cfg: Any, expected: bool) -> None:
    assert OmegaConf.is_dict(cfg) == expected


@mark.parametrize("is_none", [True, False])
@mark.parametrize(
    "fac",
    [
        (lambda none: StringNode(value="foo" if not none else None, is_optional=True)),
        (lambda none: IntegerNode(value=10 if not none else None, is_optional=True)),
        (lambda none: FloatNode(value=10.0 if not none else None, is_optional=True)),
        (lambda none: BooleanNode(value=True if not none else None, is_optional=True)),
        (lambda none: BytesNode(value=b"123" if not none else None, is_optional=True)),
        (
            lambda none: PathNode(
                value=Path("hello.txt") if not none else None, is_optional=True
            )
        ),
        (
            lambda none: EnumNode(
                enum_type=Color,
                value=Color.RED if not none else None,
                is_optional=True,
            )
        ),
        (
            lambda none: ListConfig(
                content=[1, 2, 3] if not none else None, is_optional=True
            )
        ),
        (
            lambda none: DictConfig(
                content={"foo": "bar"} if not none else None, is_optional=True
            )
        ),
        (
            lambda none: DictConfig(
                ref_type=ConcretePlugin,
                content=ConcretePlugin() if not none else None,
                is_optional=True,
            )
        ),
    ],
)
def test_is_none(fac: Any, is_none: bool) -> None:
    obj = fac(is_none)
    assert obj._is_none() == is_none

    cfg = OmegaConf.create({"node": obj})
    assert (cfg.node is None) == is_none


@mark.parametrize(
    ("cfg", "key", "is_none"),
    [
        ({"foo": "${none}", "none": None}, "foo", True),
        ({"foo": "${missing_node}"}, "foo", False),
        ({"foo": "${missing_resolver:}"}, "foo", False),
        ({"foo": "${oc.decode:'[1, '}"}, "foo", False),
    ],
)
def test_is_none_interpolation(cfg: Any, key: str, is_none: bool) -> None:
    cfg_obj: Any = OmegaConf.create(cfg)
    check = _is_none(
        cfg_obj._get_node(key), resolve=True, throw_on_resolution_failure=False
    )
    assert check == is_none


@mark.parametrize(
    "fac",
    [
        (
            lambda inter: StringNode(
                value="foo" if inter is None else inter, is_optional=True
            )
        ),
        (
            lambda inter: IntegerNode(
                value=10 if inter is None else inter, is_optional=True
            )
        ),
        (
            lambda inter: FloatNode(
                value=10 if inter is None else inter, is_optional=True
            )
        ),
        (
            lambda inter: BooleanNode(
                value=True if inter is None else inter, is_optional=True
            )
        ),
        (
            lambda inter: BytesNode(
                value=b"123" if inter is None else inter, is_optional=True
            )
        ),
        (
            lambda inter: PathNode(
                value="hello.txt" if inter is None else inter, is_optional=True
            )
        ),
        (
            lambda inter: EnumNode(
                enum_type=Color,
                value=Color.RED if inter is None else inter,
                is_optional=True,
            )
        ),
        (
            lambda inter: ListConfig(
                content=[1, 2, 3] if inter is None else inter, is_optional=True
            )
        ),
        (
            lambda inter: DictConfig(
                content={"foo": "bar"} if inter is None else inter, is_optional=True
            )
        ),
        (
            lambda inter: DictConfig(
                ref_type=ConcretePlugin,
                content=ConcretePlugin() if inter is None else inter,
                is_optional=True,
            )
        ),
    ],
    ids=[
        "StringNode",
        "IntegerNode",
        "FloatNode",
        "BooleanNode",
        "BytesNode",
        "PathNode",
        "EnumNode",
        "ListConfig",
        "DictConfig",
        "ConcretePlugin",
    ],
)
def test_is_interpolation(fac: Any) -> Any:
    obj = fac(inter=None)
    assert not OmegaConf.is_interpolation(obj)
    cfg = OmegaConf.create({"node": obj})
    assert not OmegaConf.is_interpolation(cfg, "node")

    assert not OmegaConf.is_interpolation(cfg, "missing")

    for inter in ["${foo}", "http://${url}", "${resolver:value}"]:
        obj = fac(inter=inter)
        assert OmegaConf.is_interpolation(obj)
        cfg = OmegaConf.create({"node": obj})
        assert OmegaConf.is_interpolation(cfg, "node")


@mark.parametrize(
    "cfg, type_",
    [
        ({"foo": 10}, int),
        ({"foo": 10.0}, float),
        ({"foo": True}, bool),
        ({"foo": b"123"}, bytes),
        ({"foo": UnionNode(10.0, Union[float, bytes])}, float),
        ({"foo": UnionNode(None, Union[float, bytes])}, type(None)),
        ({"foo": FloatNode(10.0)}, float),
        ({"foo": FloatNode(None)}, type(None)),
        (
            {"foo": Path("hello.txt")},
            (
                pathlib.WindowsPath
                if platform.system() == "Windows"
                else pathlib.PosixPath
            ),
        ),
        ({"foo": "bar"}, str),
        ({"foo": None}, type(None)),
        ({"foo": ConcretePlugin()}, ConcretePlugin),
        ({"foo": ConcretePlugin}, ConcretePlugin),
        ({"foo": {}}, dict),
        ({"foo": OmegaConf.create()}, dict),
        ({"foo": []}, list),
        ({"foo": OmegaConf.create([])}, list),
    ],
)
def test_get_type(cfg: Any, type_: Any) -> None:
    cfg = OmegaConf.create(cfg)
    assert OmegaConf.get_type(cfg, "foo") == type_


@mark.parametrize(
    "obj, type_",
    [
        (10, int),
        (10.0, float),
        (True, bool),
        (b"123", bytes),
        (
            Path("hello.txt"),
            (
                pathlib.WindowsPath
                if platform.system() == "Windows"
                else pathlib.PosixPath
            ),
        ),
        ("foo", str),
        (None, None),
        (DictConfig(content=None), type(None)),
        (ListConfig(content=None), type(None)),
        (TupleConfig(content=None), type(None)),
        (DictConfig(content={}), dict),
        (ListConfig(content=[]), list),
        (IllegalType, IllegalType),
        (IllegalType(), IllegalType),
    ],
)
def test_get_type_on_raw(obj: Any, type_: Any) -> None:
    assert OmegaConf.get_type(obj) == type_


def test_is_issubclass() -> None:
    cfg = OmegaConf.structured(ConcretePlugin)
    t = OmegaConf.get_type(cfg)
    assert t is not None and issubclass(t, ConcretePlugin)


@mark.parametrize(
    ("cfg", "expected"),
    [
        # dict
        param(OmegaConf.create(), {}, id="dict"),
        param(OmegaConf.create({"a": 10, "b": "${a}"}), {"a": 10, "b": 10}, id="dict"),
        param(
            OmegaConf.create({"a": 10, "b": {"a": "${a}"}}),
            {"a": 10, "b": {"a": 10}},
            id="dict",
        ),
        param(
            OmegaConf.create({"a": "${b.a}", "b": {"a": 10}}),
            {"a": 10, "b": {"a": 10}},
            id="dict",
        ),
        param(OmegaConf.create({"a": "???"}), {"a": "???"}, id="dict:missing"),
        param(
            OmegaConf.create({"a": 10, "b": "a_${a}"}),
            {"a": 10, "b": "a_10"},
            id="dict:str_inter",
        ),
        param(
            DictConfig("${a}", parent=OmegaConf.create({"a": {"b": 10}})),
            {"b": 10},
            id="inter_dict",
        ),
        param(
            OmegaConf.create({"x": "${y}", "y": {"z": "${foo}"}, "foo": 0}),
            {"x": {"z": 0}, "y": {"z": 0}, "foo": 0},
            id="dict_nested_interpolation",
        ),
        param(DictConfig(None), None, id="none_dict"),
        # comparing to ??? because to_container returns it.
        param(DictConfig("???"), "???", id="missing_dict"),
        # lists
        param(OmegaConf.create([]), [], id="list"),
        param(OmegaConf.create([10, "${0}"]), [10, 10], id="list"),
        param(OmegaConf.create(["???"]), ["???"], id="list:missing"),
        param(
            ListConfig("${a}", parent=OmegaConf.create({"a": [1, 2]})),
            [1, 2],
            id="inter_list",
        ),
        param(ListConfig(None), None, id="none_list"),
        # comparing to ??? because to_container returns it.
        param(ListConfig("???"), "???", id="missing_list"),
        # Tests for cases where an AnyNode with interpolation is promoted to a DictConfig/ListConfig node
        param(
            OmegaConf.create({"a": "${z}", "z": {"y": 1}}),
            {"a": {"y": 1}, "z": {"y": 1}},
            id="any_in_dict_to_dict",
        ),
        param(
            OmegaConf.create({"a": "${z}", "z": [1, 2]}),
            {"a": [1, 2], "z": [1, 2]},
            id="any_in_dict_to_list",
        ),
        param(
            OmegaConf.create(["${1}", {"z": {"y": 1}}]),
            [{"z": {"y": 1}}, {"z": {"y": 1}}],
            id="any_in_list_to_dict",
        ),
        param(
            OmegaConf.create(["${1}", [1, 2]]),
            [[1, 2], [1, 2]],
            id="any_in_list_to_list",
        ),
    ],
)
def test_resolve(cfg: Any, expected: Any) -> None:
    OmegaConf.resolve(cfg)
    # convert output to plain dict to avoid smart OmegaConf eq logic
    resolved_plain = OmegaConf.to_container(cfg, resolve=False)
    assert resolved_plain == expected


def test_resolve_invalid_input() -> None:
    with raises(ValueError):
        OmegaConf.resolve("aaa")  # type: ignore


@mark.parametrize(
    "cfg",
    [
        param(
            OmegaConf.create({"a": "???", "b": "${a}"}),
            id="dict:node_inter_to_missing",
        ),
        param(
            OmegaConf.create({"a": "???", "b": "a_${a}"}),
            id="dict:str_inter_to_missing",
        ),
        param(
            DictConfig("${a}", parent=OmegaConf.create({"a": "???"})),
            id="inter_dict_to_missing",
        ),
        param(
            OmegaConf.create(["${1}", "???"]),
            id="list:node_inter_to_missing",
        ),
        param(
            ListConfig("${a}", parent=OmegaConf.create({"a": "???"})),
            id="inter_list_to_missing",
        ),
    ],
)
def test_resolve_raises_on_interpolation_to_missing(cfg: Any) -> None:
    with raises(InterpolationToMissingValueError):
        OmegaConf.resolve(cfg)


def test_resolve_raises_on_resolver_arg_to_missing(restore_resolvers: Any) -> None:
    """https://github.com/omry/omegaconf/issues/1131"""
    OmegaConf.register_resolver("no_op", lambda x: x)
    cfg = OmegaConf.create({"a": "${no_op:${b}}", "b": "???"})
    assert not OmegaConf.is_missing(cfg, "a")
    with raises(InterpolationToMissingValueError):
        OmegaConf.resolve(cfg)


def test_resolve_error_keeps_key_and_object_type() -> None:
    """https://github.com/omry/omegaconf/issues/1330"""
    cfg = OmegaConf.structured(StructuredWithMissing)
    cfg.num = "${no_such_key}"

    with raises(InterpolationKeyError) as direct:
        cfg.num
    with raises(InterpolationKeyError) as resolved:
        OmegaConf.resolve(cfg)

    assert resolved.value.full_key == direct.value.full_key == "num"
    assert direct.value.object_type is StructuredWithMissing
    assert resolved.value.object_type is StructuredWithMissing


def test_resolve_does_not_raise_when_resolver_returns_dict_config(
    restore_resolvers: Any,
) -> None:
    OmegaConf.register_resolver(
        "merge_test",
        lambda a, b: OmegaConf.merge(a, b),
        replace=True,
    )
    cfg = OmegaConf.create(
        {
            "base": {"x": 1, "y": 2},
            "extra": {"z": 3},
            "merged": "${merge_test:${base},${extra}}",
        }
    )

    OmegaConf.resolve(cfg)
    result = OmegaConf.to_container(cfg, resolve=False)
    assert isinstance(result, dict)
    assert result["merged"] == {"x": 1, "y": 2, "z": 3}


def test_atomic_resolve_commits_only_after_full_success(
    restore_resolvers: Any,
) -> None:
    calls: list[object] = []

    def plus(a: object, b: object) -> object:
        calls.append((a, b))
        return int(a) + int(b)

    OmegaConf.register_resolver("plus", plus)

    cfg = OmegaConf.create(
        {"left": "${plus:1,2}", "right": "${plus:${missing_input},1}"}
    )
    left_node = cfg._get_node("left")
    assert left_node._is_interpolation()
    assert left_node._value() == "${plus:1,2}"

    # The right interpolation cannot resolve yet: the whole transaction fails
    # and the left node must keep its original interpolation expression.
    with raises(InterpolationKeyError) as exc_info:
        OmegaConf.resolve(cfg, atomic=True)
    assert exc_info.value.full_key == "right"

    assert cfg._get_node("left") is left_node
    assert left_node._is_interpolation()
    assert left_node._value() == "${plus:1,2}"
    assert cfg._get_node("right")._is_interpolation()
    # Only the left resolver was attempted; the right one never ran.
    assert calls == [(1, 2)]

    # Provide the missing input and retry: the same node reference now reads
    # the resolved value and reports a settled (non-interpolation) state.
    cfg.missing_input = 10
    OmegaConf.resolve(cfg, atomic=True)

    assert cfg._get_node("left") is left_node
    assert not left_node._is_interpolation()
    assert left_node._value() == 3
    assert cfg.left == 3
    assert cfg.right == 11
    assert OmegaConf.to_container(cfg, resolve=False) == {
        "left": 3,
        "right": 11,
        "missing_input": 10,
    }
    # The left resolver ran once per attempt; the right one ran only on success.
    assert calls == [(1, 2), (1, 2), (10, 1)]

    # Re-resolving an already settled config does not re-run a resolver just to
    # check it again.
    OmegaConf.resolve(cfg, atomic=True)
    assert calls == [(1, 2), (1, 2), (10, 1)]


def test_atomic_resolve_failure_does_not_populate_resolver_cache(
    restore_resolvers: Any,
) -> None:
    calls: list[int] = []

    def cached_add(value: int) -> int:
        calls.append(value)
        return value + 1

    OmegaConf.register_resolver("cadd", cached_add, use_cache=True)

    cfg = OmegaConf.create({"a": "${cadd:1}", "b": "${cadd:1}", "c": "${cadd:2}"})
    OmegaConf.resolve(cfg, atomic=True)
    assert calls == [1, 2]
    assert (cfg.a, cfg.b, cfg.c) == (2, 2, 3)

    # A later lazy read reuses the cache committed with the transaction.
    assert cfg.a == 2
    assert calls == [1, 2]

    failing = OmegaConf.create({"a": "${cadd:5}", "b": "${cadd:${nope}}"})
    with raises(InterpolationKeyError):
        OmegaConf.resolve(failing, atomic=True)
    # The resolver ran in the working copy, but the original cache stays empty
    # and the original nodes keep their interpolation expressions.
    assert calls == [1, 2, 5]
    assert OmegaConf.get_cache(failing) == {}
    assert failing._get_node("a")._is_interpolation()
    assert failing._get_node("b")._is_interpolation()


def test_atomic_resolve_keeps_missing_error_location() -> None:
    cfg = OmegaConf.create({"a": "???", "b": "${a}"})
    with raises(InterpolationToMissingValueError) as exc_info:
        OmegaConf.resolve(cfg, atomic=True)
    assert exc_info.value.full_key == "b"
    assert OmegaConf.is_missing(cfg, "a")
    assert cfg._get_node("b")._is_interpolation()


def test_atomic_resolve_preserves_container_identities() -> None:
    cfg = OmegaConf.create(
        {
            "a": 1,
            "nested": {"b": "${a}", "c": "deep-${a}"},
            "lst": ["${a}", {"k": "${a}"}],
        }
    )
    nested_ref = cfg._get_node("nested")
    nested_b_ref = cfg.nested._get_node("b")
    list_ref = cfg._get_node("lst")

    OmegaConf.resolve(cfg, atomic=True)

    assert cfg._get_node("nested") is nested_ref
    assert cfg.nested._get_node("b") is nested_b_ref
    assert cfg._get_node("lst") is list_ref
    assert nested_b_ref._value() == 1
    assert not nested_b_ref._is_interpolation()
    assert cfg.nested.c == "deep-1"
    assert OmegaConf.to_container(cfg, resolve=False) == {
        "a": 1,
        "nested": {"b": 1, "c": "deep-1"},
        "lst": [1, {"k": 1}],
    }


def test_atomic_resolve_nested_failure_keeps_nested_references() -> None:
    cfg = OmegaConf.create(
        {"outer": {"good": "${x}", "bad": "${y}"}, "x": 7}
    )
    outer_ref = cfg._get_node("outer")
    good_ref = cfg.outer._get_node("good")
    with raises(InterpolationKeyError) as exc_info:
        OmegaConf.resolve(cfg, atomic=True)
    assert exc_info.value.full_key == "outer.bad"
    assert cfg._get_node("outer") is outer_ref
    assert cfg.outer._get_node("good") is good_ref
    assert good_ref._value() == "${x}"
    assert good_ref._is_interpolation()


def test_atomic_resolve_materializes_resolver_container(
    restore_resolvers: Any,
) -> None:
    OmegaConf.register_resolver("make", lambda: {"k": 1}, replace=True)
    cfg = OmegaConf.create({"got": "${make:}", "plain": 2})
    OmegaConf.resolve(cfg, atomic=True)
    got = cfg._get_node("got")
    assert isinstance(got, DictConfig)
    assert got.k == 1
    assert OmegaConf.to_container(cfg, resolve=False) == {
        "got": {"k": 1},
        "plain": 2,
    }


def test_atomic_resolve_tuple(restore_resolvers: Any) -> None:
    cfg = OmegaConf.create(
        {
            "x": 10,
            "t": OmegaConf.typed_tuple(
                ["${x}", 2, "${x}"], Tuple[int, int, int]
            ),
        }
    )
    tuple_ref = cfg._get_node("t")
    OmegaConf.resolve(cfg, atomic=True)
    assert cfg._get_node("t") is tuple_ref
    assert OmegaConf.to_container(cfg, resolve=False)["t"] == (10, 2, 10)

    failing = OmegaConf.create(
        {
            "src": 5,
            "t": OmegaConf.typed_tuple(
                ["${src}", "${missing_thing}"], Tuple[int, int]
            ),
        }
    )
    first = failing.t._get_node(0)
    with raises(InterpolationResolutionError):
        OmegaConf.resolve(failing, atomic=True)
    assert failing.t._get_node(0) is first
    assert first._is_interpolation()
    assert failing.t._get_node(1)._is_interpolation()


def test_immediate_resolve_still_mutates_in_place(
    restore_resolvers: Any,
) -> None:
    OmegaConf.register_resolver("plus", lambda a, b: int(a) + int(b))
    cfg = OmegaConf.create(
        {"left": "${plus:1,2}", "right": "${plus:${x},1}"}
    )
    left_node = cfg._get_node("left")
    with raises(InterpolationKeyError):
        OmegaConf.resolve(cfg)
    # The legacy entry point still applies resolutions as they succeed.
    assert cfg._get_node("left") is left_node
    assert not left_node._is_interpolation()
    assert left_node._value() == 3
    assert cfg._get_node("right")._is_interpolation()


def test_atomic_resolve_readonly_commit_failure_rolls_back() -> None:
    cfg = OmegaConf.create({"a": 1, "b": "${a}", "c": {"d": "${a}"}})
    OmegaConf.set_readonly(cfg.c, True)
    c_ref = cfg._get_node("c")
    b_node = cfg._get_node("b")

    with raises(ReadonlyConfigError):
        OmegaConf.resolve(cfg, atomic=True)

    # Nothing was committed: every node keeps its original expression and
    # identity, and the read-only flag is still in effect.
    assert cfg._get_node("c") is c_ref
    assert OmegaConf.is_readonly(cfg.c)
    assert cfg.c._get_node("d")._is_interpolation()
    assert cfg._get_node("b") is b_node
    assert b_node._is_interpolation()
    assert b_node._value() == "${a}"


def test_atomic_resolve_preserves_struct_flag() -> None:
    cfg = OmegaConf.create({"a": 1, "b": "${a}"})
    OmegaConf.set_struct(cfg, True)
    b_node = cfg._get_node("b")
    OmegaConf.resolve(cfg, atomic=True)
    assert OmegaConf.is_struct(cfg)
    assert cfg._get_node("b") is b_node
    assert cfg.b == 1
    with raises(ConfigKeyError):
        cfg["unknown"] = 3


@mark.parametrize(
    "cfg, expected",
    [
        # dict:
        ({"a": 10, "b": {"c": "???", "d": "..."}}, {"b.c"}),
        (
            {
                "a": "???",
                "b": {
                    "foo": "bar",
                    "bar": "???",
                    "more": {"missing": "???", "available": "yes"},
                },
                Color.GREEN: {"tint": "???", "default": Color.BLUE},
            },
            {"a", "b.bar", "b.more.missing", "GREEN.tint"},
        ),
        (
            {"a": "a", "b": {"foo": "bar", "bar": "foo"}},
            set(),
        ),
        (
            {"foo": "bar", "bar": "???", "more": {"foo": "???", "bar": "foo"}},
            {"bar", "more.foo"},
        ),
        # list:
        (["???", "foo", "bar", "???", 77], {"[0]", "[3]"}),
        (["", "foo", "bar"], set()),
        (["foo", "bar", "???"], {"[2]"}),
        (["foo", "???", ["???", "bar"]], {"[1]", "[2][0]"}),
        # mixing:
        (
            [
                "???",
                "foo",
                {
                    "a": True,
                    "b": "???",
                    "c": ["???", None],
                    "d": {"e": "???", "f": "fff", "g": [True, "???"]},
                },
                "???",
                77,
            ],
            {"[0]", "[2].b", "[2].c[0]", "[2].d.e", "[2].d.g[1]", "[3]"},
        ),
        (
            {
                "list": [
                    0,
                    DictConfig({"foo": "???", "bar": None}),
                    "???",
                    ["???", 3, False],
                ],
                "x": "y",
                "y": "???",
            },
            {"list[1].foo", "list[2]", "list[3][0]", "y"},
        ),
        ({Color.RED: ["???", {"missing": "???"}]}, {"RED[0]", "RED[1].missing"}),
        # with DictConfig and ListConfig:
        (
            DictConfig(
                {
                    "foo": "???",
                    "list": ["???", 1],
                    "bar": {"missing": "???", "more": "yes"},
                }
            ),
            {"foo", "list[0]", "bar.missing"},
        ),
        (
            ListConfig(
                ["???", "yes", "???", [0, 1, "???"], {"missing": "???", "more": ""}],
            ),
            {"[0]", "[2]", "[3][2]", "[4].missing"},
        ),
    ],
)
def test_missing_keys(cfg: Any, expected: Any) -> None:
    assert OmegaConf.missing_keys(cfg) == expected


@mark.parametrize(
    ("cfg", "expected"),
    [
        param({"a": "???", "b": "${.a}"}, {"a", "b"}, id="node-interpolation"),
        param(
            {"a": "???", "b": "prefix_${.a}"},
            {"a", "b"},
            id="string-node-interpolation",
        ),
        param(
            ["???", "${0}"],
            {"[0]", "[1]"},
            id="list-node-interpolation",
        ),
        param(
            ["???", "prefix_${0}"],
            {"[0]", "[1]"},
            id="list-string-node-interpolation",
        ),
    ],
)
def test_missing_keys_interpolation_to_missing(cfg: Any, expected: Any) -> None:
    assert OmegaConf.missing_keys(cfg) == expected
    assert OmegaConf.missing_keys(cfg, resolve_custom_resolvers=False) == expected


def test_missing_keys_custom_resolver_interpolation_to_missing(
    restore_resolvers: Any,
) -> None:
    OmegaConf.register_resolver("add", lambda a, b: a + b)
    cfg = OmegaConf.create(
        {
            "a": "???",
            "b": "???",
            "c": "${add:${a},${b}}",
            "d": "prefix_${add:${a},${b}}",
        }
    )
    assert OmegaConf.missing_keys(cfg) == {"a", "b"}
    assert OmegaConf.missing_keys(cfg, resolve_custom_resolvers=True) == {
        "a",
        "b",
        "c",
        "d",
    }
    assert OmegaConf.missing_keys(cfg, resolve_custom_resolvers=False) == {"a", "b"}


def test_missing_keys_custom_resolver_body_dereferences_missing(
    restore_resolvers: Any,
) -> None:
    OmegaConf.register_resolver("read", lambda *, _root_: _root_.a)
    cfg = OmegaConf.create({"a": "???", "b": "${read:}"})
    assert OmegaConf.missing_keys(cfg) == {"a"}
    assert OmegaConf.missing_keys(cfg, resolve_custom_resolvers=True) == {"a", "b"}
    assert OmegaConf.missing_keys(cfg, resolve_custom_resolvers=False) == {"a"}


def test_missing_keys_custom_resolver_non_missing_error(
    restore_resolvers: Any,
) -> None:
    def boom() -> None:
        raise ValueError("boom")

    OmegaConf.register_resolver("boom", boom)
    cfg = OmegaConf.create({"missing": "???", "err": "${boom:}"})
    assert OmegaConf.missing_keys(cfg) == {"missing"}
    assert OmegaConf.missing_keys(cfg, resolve_custom_resolvers=False) == {"missing"}
    with raises(InterpolationResolutionError, match="ValueError raised"):
        OmegaConf.missing_keys(cfg, resolve_custom_resolvers=True)


@mark.parametrize("cfg", [float, int])
def test_missing_keys_invalid_input(cfg: Any) -> None:
    with raises(ValueError):
        OmegaConf.missing_keys(cfg)


@mark.parametrize(
    ("register_resolver_params", "name", "expected"),
    [
        param(
            dict(
                name="iamnew",
                resolver=lambda x: str(x).lower(),
                use_cache=False,
                replace=False,
            ),
            "iamnew",
            dict(pre_clear=True, result=True),
            id="remove-new-custom-resolver",
        ),
        param(
            dict(),
            "oc.env",
            dict(pre_clear=True, result=True),
            id="remove-default-resolver",
        ),
        param(
            dict(),
            "idonotexist",
            dict(pre_clear=False, result=False),
            id="remove-nonexistent-resolver",
        ),
    ],
)
def test_clear_resolver(
    restore_resolvers: Any, register_resolver_params: Any, name: str, expected: Any
) -> None:
    if register_resolver_params:
        OmegaConf.register_resolver(**register_resolver_params)
    assert expected["pre_clear"] == OmegaConf.has_resolver(name)

    assert OmegaConf.clear_resolver(name) == expected["result"]
    assert not OmegaConf.has_resolver(name)

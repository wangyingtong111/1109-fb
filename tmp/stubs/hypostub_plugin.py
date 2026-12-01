"""Pytest plugin bundled with the offline hypothesis stub.

Makes the stubbed `hypothesis.given` cooperate with pytest: the arguments
filled by `given` are parametrized with concrete values, so pytest never tries
to resolve them as fixtures and the test runs once.
"""

import inspect

from hypothesis import _MISSING, _value_of


def _concrete(name, strategy, func):
    val = _value_of(strategy)
    if val is _MISSING:
        param = inspect.signature(func).parameters.get(name)
        if param is not None and param.default is not inspect._empty:
            val = param.default
        elif name == "detailed_validation":
            val = True
        elif name in ("prefer_attrib", "prefer_attrib_converters"):
            val = False
        elif name in ("required", "frozen", "kw_only", "slots"):
            val = False
        else:
            val = None
    return val


def pytest_generate_tests(metafunc):
    func = metafunc.function
    given_kwargs = getattr(func, "_hypothesis_given_kwargs", None)
    if not given_kwargs:
        return

    wrapped = getattr(func, "__wrapped__", func)
    argnames = []
    argvalues = []
    for name, strategy in given_kwargs.items():
        if name in metafunc.fixturenames:
            argnames.append(name)
            argvalues.append(_concrete(name, strategy, wrapped))

    if argnames:
        metafunc.parametrize(argnames, [argvalues], indirect=False)


def pytest_collection_modifyitems(config, items):
    # Restore the original (un-wrapped) callable so the injected parameters are
    # passed straight through to the real test body.
    for item in items:
        wrapped = getattr(item.obj, "__wrapped__", None)
        if wrapped is not None:
            item.obj = wrapped

"""Minimal offline stub of hypothesis exposing the API surface cattrs tests use.

`given` records its keyword strategies; a bundled pytest plugin
(`tmp/stubs/conftest.py`) supplies concrete values and hides those names from
pytest fixture resolution.
"""

_MISSING = object()


class _HealthCheck:
    too_slow = object()
    data_too_large = object()
    filter_too_much = object()
    return_value = object()
    large_base_example = object()
    not_a_test_method = object()


HealthCheck = _HealthCheck()


class _Settings:
    def __init__(self, *args, **kwargs):
        self.suppress_health_check = kwargs.get("suppress_health_check", ())
        self.deadline = kwargs.get("deadline", None)

    def __call__(self, func):
        # Used as a decorator: `@settings(...)`.
        return func


class _SettingsRegistry:
    def __init__(self):
        self._profiles = {}

    def __call__(self, *args, **kwargs):
        return _Settings(*args, **kwargs)

    def register_profile(self, name, *args, **kwargs):
        self._profiles[name] = (args, kwargs)

    def load_profile(self, name):
        pass

    def get_profile(self, name):
        return _Settings()


settings = _SettingsRegistry()


def _value_of(strategy):
    from . import strategies as _st

    if isinstance(strategy, _st.SearchStrategy):
        return getattr(strategy, "_value", _MISSING)
    return strategy


def given(*given_args, **given_kwargs):
    def decorator(func):
        def wrapper(*args, **kwargs):
            return func(*args, **kwargs)

        wrapper.__wrapped__ = func
        wrapper._hypothesis_given_kwargs = dict(given_kwargs)
        wrapper.__name__ = getattr(func, "__name__", "wrapped")
        return wrapper

    return decorator


def example(func):
    return func


def assume(condition):
    if not condition:
        raise _AssumeFailed()


class _AssumeFailed(Exception):
    pass


def note(msg):
    return None


def event(msg):
    return None


from . import strategies  # noqa: E402,F401
from . import strategies as st  # noqa: E402,F401

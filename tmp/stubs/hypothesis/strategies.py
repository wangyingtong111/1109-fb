"""Minimal offline stub of hypothesis.strategies for collection only."""

_MISSING = object()


class SearchStrategy:
    def __class_getitem__(cls, item):
        return cls

    def __call__(self, *args, **kwargs):
        return self

    def flatmap(self, *args, **kwargs):
        return self

    def map(self, *args, **kwargs):
        return self

    def filter(self, *args, **kwargs):
        return self

    def filter(self, *args, **kwargs):
        return self

    def example(self, *args, **kwargs):
        raise RuntimeError("hypothesis stub: example generation unavailable offline")

    def __or__(self, other):
        return self


def _stub(*args, **kwargs):
    return SearchStrategy()


def just(value):
    s = SearchStrategy()
    s._value = value
    return s


def one_of(*args, **kwargs):
    # Preserve a concrete value when given a single `just(...)` (or a
    # generator of them), so property tests receive a real enum/value.
    candidates = []
    for arg in args:
        if not isinstance(arg, SearchStrategy):
            # Support generators/iterables of strategies, e.g.
            # one_of(just(x) for x in values).
            try:
                iterable = list(arg)
            except TypeError:
                iterable = None
            if iterable is not None:
                for sub in iterable:
                    val = getattr(sub, "_value", _MISSING)
                    if val is not _MISSING:
                        candidates.append(val)
                continue
        if isinstance(arg, SearchStrategy):
            val = getattr(arg, "_value", _MISSING)
            if val is not _MISSING:
                candidates.append(val)
    if candidates:
        return just(candidates[0])
    return SearchStrategy()


def __getattr__(name):
    return _stub



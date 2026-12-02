"""Explainable, probe-based disambiguation for unions without a stable tag.

The default union structuring in ``cattrs`` picks a member from the *shape* of the
payload (unique field names or literal values). Historical records produced before a
stable type tag existed cannot always be decided that way: when several members match
the payload, the shape-based rule silently picks one based on declaration order.

This module instead makes a single pass over the union members and *probes* each
registered structure hook exactly once, letting the actual content decide. Every hook
runs at most once and the winning result is returned directly, so hooks with counters
or external side effects never observe a dry run followed by a real run. When more
than one member accepts the payload the original payload is retained and an
explainable error lists the legal candidates instead of guessing.
"""

from __future__ import annotations

from typing import Any

from .._compat import NoneType, is_union_type
from ..converters import BaseConverter
from ..dispatch import StructureHook
from ..errors import StructureAmbiguityError

__all__ = [
    "PROBEABLE_HOOK_ATTR",
    "configure_probing_union",
    "is_probeable_hook",
    "mark_probeable",
]

#: Attribute set on structure hooks that are allowed to be used as probes.
PROBEABLE_HOOK_ATTR = "_cattrs_probeable"


def mark_probeable(hook: StructureHook) -> StructureHook:
    """Mark a structure hook as safe to use while probing union candidates.

    Marking is opt-in: a hook is only considered a probe if it explicitly carries the
    marker, so dynamically registered hooks that have not been audited for probing
    cannot be run speculatively. The same hook object is returned with the marker
    attached, so it can also be used as a decorator. Built-in bound-method hooks
    (such as the default ``BaseConverter`` attrs hook) cannot carry attributes; wrap
    such a hook in a plain function before marking it.
    """
    try:
        setattr(hook, PROBEABLE_HOOK_ATTR, True)
    except AttributeError as exc:
        raise TypeError(
            f"Hook {hook!r} cannot be marked as probeable because it does not "
            "support attributes. Wrap it in a plain function and register that "
            "instead."
        ) from exc
    return hook


def is_probeable_hook(hook: Any) -> bool:
    """Whether a structure hook has been marked as a probe."""
    return bool(getattr(hook, PROBEABLE_HOOK_ATTR, False))


def _member_names(union: Any) -> list[str]:
    return [getattr(member, "__name__", repr(member)) for member in union.__args__]


def configure_probing_union(
    union: Any,
    converter: BaseConverter,
    *,
    require_probeable: bool = False,
) -> None:
    """Configure explainable, probe-based structuring for an untagged union.

    Each union member is structured from the actual payload content by invoking its
    registered structure hook as a probe:

    * if exactly one member's hook accepts the payload, that result is returned;
    * if several members accept the payload, a :class:`StructureAmbiguityError` is
      raised. It carries the original payload and every legal candidate, and never
      guesses based on declaration order;
    * if no member accepts the payload, a :class:`StructureAmbiguityError` is raised
      carrying one exception per candidate. The per-candidate exceptions preserve
      their own field input locations, so each side can be explained separately.

    Every hook is invoked at most once per structuring call. The winning hook's result
    is the value that gets returned; there is no separate dry run followed by a real
    run, which makes hooks with counters or external preparation actions safe.

    :param union: The union of candidate member types.
    :param converter: The converter to register the strategy on.
    :param require_probeable: When ``True``, only hooks explicitly marked with
        :func:`mark_probeable` are probed. A member without a marked hook fails the
        configuration with a clear error instead of being run speculatively. When
        ``False`` (the default), every registered hook is considered probeable.

    .. versionadded:: NEXT
    """
    if not is_union_type(union):
        raise TypeError(f"{union!r} is not a union type.")

    members = tuple(union.__args__)
    if NoneType in members:
        raise TypeError(
            "Optional unions are handled natively by the converter and cannot be "
            "configured for probing."
        )

    hooks: list[StructureHook] = []
    for member in members:
        hook = converter.get_structure_hook(member)
        if require_probeable and not is_probeable_hook(hook):
            raise TypeError(
                f"The structure hook for {member!r} is not marked as probeable. "
                "Mark it with cattrs.strategies.mark_probeable, or register a "
                "probeable hook for the type."
            )
        hooks.append(hook)

    def structure_probing_union(
        payload: Any,
        _: Any = None,
        _members=members,
        _hooks=hooks,
        _union=union,
    ) -> union:
        successes: list[Any] = []
        success_members: list[type] = []
        failures: list[Exception] = []

        # A single pass: each hook runs at most once. A success is retained as a
        # candidate and a failure is retained for explanation; nothing is re-run.
        for member, hook in zip(_members, _hooks):
            try:
                result = hook(payload, member)
            except Exception as exc:  # noqa: BLE001 - surfaced per candidate
                failures.append(exc)
            else:
                successes.append(result)
                success_members.append(member)

        if len(successes) == 1:
            return successes[0]

        names = _member_names(_union)
        if len(successes) > 1:
            legal = ", ".join(names)
            raise StructureAmbiguityError(
                f"Ambiguous payload for {_union!r}: {len(successes)} candidates "
                f"({legal}) accept it; an explicit adjudication is required.",
                union=_union,
                payload=payload,
                candidates=success_members,
            )

        details = "; ".join(
            f"{name} rejected: {exc}" for name, exc in zip(names, failures)
        )
        raise StructureAmbiguityError(
            f"No candidate of {_union!r} accepts the payload ({details}).",
            union=_union,
            payload=payload,
            candidates=[],
            candidate_errors=failures,
        )

    converter.register_structure_hook(union, structure_probing_union)

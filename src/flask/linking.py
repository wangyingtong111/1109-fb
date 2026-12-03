"""Target-aware link resolution with field provenance and route fallbacks.

Flask's classic :meth:`~flask.Flask.url_for` builds a URL from the values
passed by the caller and the ``url_defaults`` hooks registered on the app
and blueprints.  That is enough when a link stays inside the blueprint that
is currently handling the request.  It is not enough when a preview screen
generates a link to a *different* published target: the current request may
carry a same-named field (for example ``region``) whose business meaning
belongs to the source module, while the target declares its own business
default for that field.

This module adds an opt-in contract on top of the existing machinery:

- a :class:`LinkPolicy` declares, for a target endpoint or blueprint group,
  which fields may be inherited from the active request context and which
  are supplied by the target's own business defaults;
- values explicitly passed by the caller always win;
- every selected field records its origin (``explicit``, ``request``,
  ``target``, ``hook`` or ``rule_default``) and request-derived values keep
  the identity of the request endpoint/blueprint/rule they came from, so a
  shared field name is never treated as a reliable cross-module key;
- a logical target may declare several concrete :class:`LinkCandidate`
  routes (for example a legacy numeric route and a new short-code route).
  Candidates are tried in order and a route that cannot be built is skipped
  in favour of another actually available declared route, without mutating
  or consuming the caller's explicit values;
- a :class:`LinkResolution` is the readback for one call: the selected rule,
  the final URL, every field choice and every candidate attempt.

The resolution is per call.  Nothing resolved here is written back to the
application, blueprint or request, so generating a special link never changes
the defaults used by the next classic link generation.
"""

from __future__ import annotations

import dataclasses
import typing as t
from collections.abc import Collection

from werkzeug.routing import BuildError

if t.TYPE_CHECKING:  # pragma: no cover
    from werkzeug.routing import MapAdapter
    from werkzeug.routing import Rule

    from .app import Flask

#: The value was passed explicitly by the caller of ``url_for`` /
#: :meth:`~flask.Flask.resolve_link`.  This has the highest priority.
ORIGIN_EXPLICIT = "explicit"

#: The value was inherited from the active request context.  The selection
#: keeps the source request identity for traceability.
ORIGIN_REQUEST = "request"

#: The value was provided by the target's business default contract
#: (:class:`LinkField.default` or :attr:`LinkField.factory`).
ORIGIN_TARGET = "target"

#: The value was supplied by a registered ``url_defaults`` hook.
ORIGIN_HOOK = "hook"

#: The value came from the defaults stored on the matching URL rule
#: (including blueprint ``url_defaults`` baked into the rule at registration).
ORIGIN_RULE_DEFAULT = "rule_default"

#: Sentinel for "no default configured", distinct from a legitimate ``None``.
_UNSET = object()


@dataclasses.dataclass
class FieldSelection:
    """The final choice made for one link field."""

    #: Field name as used by the URL rule / caller.
    name: str

    #: The value actually used while building the URL (after transforms).
    value: t.Any

    #: One of the ``ORIGIN_*`` constants.
    origin: str

    #: Provenance details.  For request values this contains the source
    #: request ``endpoint``, ``blueprint``, ``rule`` and the lookup ``via``.
    source: dict[str, t.Any] | None = None

    #: Value before the target :attr:`LinkField.transform` ran.
    raw_value: t.Any = _UNSET

    #: Whether a target transform changed the value.
    transformed: bool = False

    #: Whether an ``url_defaults`` hook also touched this field.
    hook_touched: bool = False

    #: Optional human-readable note about the choice.
    note: str | None = None

    def to_dict(self) -> dict[str, t.Any]:
        """Return a JSON-friendly mapping (values may still need ``default=str``)."""
        return {
            "name": self.name,
            "value": self.value,
            "origin": self.origin,
            "source": self.source,
            "transformed": self.transformed,
            "hook_touched": self.hook_touched,
            "note": self.note,
        }


@dataclasses.dataclass
class LinkField:
    """Contract for a single field of a target link.

    :param default: Static target business default.  Used when the caller
        did not pass the field and request inheritance did not supply it.
    :param factory: Zero-argument callable producing the target business
        default (for example a lookup in a business registry).  Returning
        ``None`` means the target cannot currently supply the field.
    :param inherit: Whether the field may be inherited from the active
        request context.  ``False`` (the default) means the field is only
        ever filled by the caller or the target itself.  ``True`` /
        ``"any"`` allows any request source.  ``"same_blueprint"`` allows
        only a request whose blueprint identity is the target blueprint or
        one of its nested scopes.  A string naming a blueprint or dotted
        prefix, or a collection of such identities, restricts inheritance
        to those source scopes.
    :param transform: Optional callable applied to the resolved value before
        building the rule (the target's conversion step).
    :param required: Reserved for contracts that want to mark the field as a
        required business input.  Missing rule arguments are reported on
        failed candidate attempts regardless of this flag.
    """

    default: t.Any = _UNSET
    factory: t.Callable[[], t.Any] | None = None
    inherit: bool | str | Collection[str] = False
    transform: t.Callable[[t.Any], t.Any] | None = None
    required: bool = True


@dataclasses.dataclass
class LinkCandidate:
    """One concrete route that can satisfy a logical link target.

    A formal address may have several route generations (legacy numeric
    numbering and a new external short code).  Each candidate names its own
    endpoint and may override the field contract inherited from the policy.
    """

    endpoint: str
    fields: dict[str, LinkField] | None = None
    label: str | None = None


@dataclasses.dataclass
class LinkPolicy:
    """Declares the field sources and optional route candidates for a target.

    :param target: Exact endpoint name (``"live.detail"``), a blueprint group
        pattern ending in ``".*"`` (``"live.*"`` matches ``"live.detail"``
        and ``"live"``), or a callable ``(endpoint) -> bool``.
    :param fields: Mapping of field name to :class:`LinkField`.
    :param candidates: Optional ordered list of concrete routes.  When set,
        :func:`resolve_link` tries each candidate and uses the first that
        builds; a failure of an earlier candidate is recorded and the next
        actually available route becomes the declared alternative.
    :param name: Optional policy name used in readback output.
    """

    target: str | t.Callable[[str], bool]
    fields: dict[str, LinkField] = dataclasses.field(default_factory=dict)
    candidates: list[LinkCandidate] | None = None
    name: str | None = None

    def matches(self, endpoint: str) -> bool:
        """Return whether this policy applies to ``endpoint``."""
        target = self.target
        if callable(target):
            return bool(target(endpoint))
        if target == endpoint:
            return True
        if target.endswith(".*"):
            base = target[:-2]
            return endpoint == base or endpoint.startswith(base + ".")
        return False


@dataclasses.dataclass
class CandidateAttempt:
    """The result of trying one :class:`LinkCandidate`."""

    endpoint: str
    index: int
    ok: bool
    url: str | None = None
    label: str | None = None
    rule_path: str | None = None
    error_type: str | None = None
    error: str | None = None
    missing: list[str] = dataclasses.field(default_factory=list)
    fields: dict[str, FieldSelection] = dataclasses.field(default_factory=dict)

    def to_dict(self) -> dict[str, t.Any]:
        return {
            "index": self.index,
            "label": self.label,
            "endpoint": self.endpoint,
            "ok": self.ok,
            "url": self.url,
            "rule": self.rule_path,
            "error_type": self.error_type,
            "error": self.error,
            "missing": self.missing,
            "fields": {
                name: selection.to_dict()
                for name, selection in self.fields.items()
            },
        }


class LinkBuildError(BuildError):
    """Raised by :meth:`LinkResolution.require_url` when no candidate built.

    The attached :attr:`resolution` carries every candidate attempt and the
    target's real registered locations, which lets callers report the target
    position even when a required business field is missing.
    """

    def __init__(self, resolution: LinkResolution) -> None:
        self.resolution = resolution
        values = {
            name: selection.value for name, selection in resolution.fields.items()
        }
        super().__init__(resolution.endpoint, values, None)


@dataclasses.dataclass
class LinkResolution:
    """Readback for one :func:`resolve_link` call."""

    #: The logical target that was requested.
    target: str

    #: Whether at least one candidate produced a URL.
    ok: bool

    #: Endpoint of the selected route (or the requested target on failure).
    endpoint: str

    #: Generated URL for the selected candidate, or ``None`` on failure.
    url: str | None = None

    #: Pattern of the selected rule, e.g. ``"/live/<region>"``.
    rule_path: str | None = None

    #: Name of the policy that was applied, if any.
    policy: str | None = None

    #: True when an earlier declared candidate failed and a later one was used.
    fallback: bool = False

    #: Index of the selected candidate in :attr:`attempts`.
    selected_index: int | None = None

    #: Field selections for the selected candidate.
    fields: dict[str, FieldSelection] = dataclasses.field(default_factory=dict)

    #: Every candidate attempt in declared order.
    attempts: list[CandidateAttempt] = dataclasses.field(default_factory=list)

    #: A copy of the caller's explicit values (never mutated by resolution).
    explicit: dict[str, t.Any] = dataclasses.field(default_factory=dict)

    def require_url(self) -> str:
        """Return the generated URL or raise :class:`LinkBuildError`."""
        if not self.ok or self.url is None:
            raise LinkBuildError(self)
        return self.url

    def explain(self) -> dict[str, t.Any]:
        """Return a JSON-serializable description of the whole decision."""
        return {
            "target": self.target,
            "policy": self.policy,
            "ok": self.ok,
            "url": self.url,
            "selected_endpoint": self.endpoint,
            "selected_rule": self.rule_path,
            "fallback": self.fallback,
            "selected_index": self.selected_index,
            "fields": {
                name: selection.to_dict()
                for name, selection in self.fields.items()
            },
            "candidates": [attempt.to_dict() for attempt in self.attempts],
        }

    def to_dict(self) -> dict[str, t.Any]:
        return self.explain()

    def __str__(self) -> str:
        if self.ok:
            sources = ", ".join(
                f"{name}={selection.value!r}<-{selection.origin}"
                for name, selection in self.fields.items()
            )
            suffix = " (declared alternative)" if self.fallback else ""
            return (
                f"LinkResolution({self.url!r} via {self.endpoint} "
                f"rule {self.rule_path!r}{suffix}; {sources})"
            )
        locations = ", ".join(
            f"{attempt.endpoint}[{attempt.rule_path or '?'}]"
            for attempt in self.attempts
        )
        return (
            f"LinkResolution(failed for target {self.target!r}; "
            f"declared routes: {locations})"
        )


@dataclasses.dataclass
class ResolvedValues:
    """Intermediate result of :func:`resolve_values`."""

    values: dict[str, t.Any]
    selections: dict[str, FieldSelection]
    trace: list[dict[str, t.Any]]


def get_link_policy(app: Flask, endpoint: str) -> LinkPolicy | None:
    """Return the first registered :class:`LinkPolicy` matching ``endpoint``."""
    for policy in getattr(app, "link_policies", []):
        if policy.matches(endpoint):
            return policy
    return None


def _request_info() -> dict[str, t.Any] | None:
    """Return identity/value information for the active request, if any."""
    from .globals import _cv_app

    ctx = _cv_app.get(None)
    if ctx is None or not getattr(ctx, "has_request", False):
        return None

    request = ctx.request
    url_rule = getattr(request, "url_rule", None)
    return {
        "endpoint": getattr(request, "endpoint", None),
        "blueprint": getattr(request, "blueprint", None),
        "rule": getattr(url_rule, "rule", None),
        "view_args": dict(getattr(request, "view_args", None) or {}),
    }


def _inheritance_allowed(
    mode: bool | str | Collection[str],
    request_info: dict[str, t.Any],
    target_blueprint: str,
) -> bool:
    """Check whether the source request identity is an allowed inheritance scope."""
    request_blueprint = request_info.get("blueprint") or ""

    if mode is True or mode == "any":
        return True
    if mode is False:
        return False
    if mode == "same_blueprint":
        # Identity is the registered (possibly dotted) blueprint name.  A
        # nested module such as ``archive.preview`` is a distinct identity
        # from ``archive`` even when both expose a field called ``region``;
        # same-named values must not be merged across those scopes.
        return request_blueprint == target_blueprint
    if isinstance(mode, str):
        return request_blueprint == mode or request_blueprint.startswith(mode + ".")
    if isinstance(mode, Collection):
        scopes = [str(scope) for scope in mode]
        return request_blueprint in scopes or any(
            request_blueprint.startswith(scope + ".") for scope in scopes
        )
    return False


def _rules_for(app: Flask, endpoint: str) -> list[Rule]:
    try:
        return list(app.url_map.iter_rules(endpoint=endpoint))
    except TypeError:  # pragma: no cover - older Werkzeug signature
        return [rule for rule in app.url_map.iter_rules() if rule.endpoint == endpoint]


def _choose_rule(rules: list[Rule], values: dict[str, t.Any]) -> Rule | None:
    """Pick the rule whose arguments best match the values being built."""
    if not rules:
        return None

    def score(rule: Rule) -> int:
        return len(rule.arguments.intersection(values.keys()))

    return max(rules, key=score)


def _resolve_declared_field(
    name: str,
    field: LinkField,
    request_info: dict[str, t.Any] | None,
    target_blueprint: str,
) -> FieldSelection | None:
    """Resolve one policy field from request inheritance or target defaults."""
    if field.inherit and request_info is not None and _inheritance_allowed(
        field.inherit, request_info, target_blueprint
    ):
        view_args = request_info.get("view_args") or {}
        if name in view_args:
            return FieldSelection(
                name=name,
                value=view_args[name],
                origin=ORIGIN_REQUEST,
                source={
                    "endpoint": request_info.get("endpoint"),
                    "blueprint": request_info.get("blueprint"),
                    "rule": request_info.get("rule"),
                    "via": "view_args",
                    "field": name,
                },
            )

    if field.factory is not None:
        value = field.factory()
        if value is not _UNSET and value is not None:
            return FieldSelection(
                name=name, value=value, origin=ORIGIN_TARGET, source={"kind": "factory"}
            )

    if field.default is not _UNSET:
        return FieldSelection(
            name=name,
            value=field.default,
            origin=ORIGIN_TARGET,
            source={"kind": "default"},
        )

    return None


def resolve_values(
    app: Flask,
    endpoint: str,
    values: dict[str, t.Any],
    policy: LinkPolicy | None = None,
) -> ResolvedValues:
    """Resolve the final build values for one endpoint.

    The caller's mapping is copied and never mutated.  The classic
    ``url_defaults`` hook chain runs exactly once (with tracing) so hook
    contributions stay compatible and attributable.
    """
    explicit = dict(values)
    fields = dict(policy.fields) if policy is not None else {}

    work: dict[str, t.Any] = {}
    selections: dict[str, FieldSelection] = {}
    for key, value in explicit.items():
        work[key] = value
        selections[key] = FieldSelection(
            name=key, value=value, origin=ORIGIN_EXPLICIT
        )

    rule = _choose_rule(_rules_for(app, endpoint), work)
    rule_defaults = dict(rule.defaults or {}) if rule is not None else {}
    target_blueprint = endpoint.rpartition(".")[0]
    request_info = _request_info()

    for name, field in fields.items():
        if name in explicit:
            continue
        selection = _resolve_declared_field(name, field, request_info, target_blueprint)
        if selection is not None:
            work[name] = selection.value
            selections[name] = selection

    trace: list[dict[str, t.Any]] = []
    app.inject_url_defaults(endpoint, work, _trace=trace)
    for event in trace:
        key = event["key"]
        if key in selections:
            selections[key].hook_touched = True
        else:
            selections[key] = FieldSelection(
                name=key,
                value=event["new"],
                origin=ORIGIN_HOOK,
                source={"scope": event["scope"], "hook": event["func"]},
            )

    # Rule/blueprint defaults are applied by Werkzeug at build time; record
    # them as target provenance for fields that nothing else supplied.
    for key, default_value in rule_defaults.items():
        if key not in work and key not in selections:
            selections[key] = FieldSelection(
                name=key,
                value=default_value,
                origin=ORIGIN_RULE_DEFAULT,
                source={"rule": rule.rule if rule is not None else None},
            )

    # The contract guarantees caller-explicit values stay authoritative even
    # if a hook assigns the same key unconditionally.
    for key, value in explicit.items():
        work[key] = value
        current = selections.get(key)
        if current is None or current.origin != ORIGIN_EXPLICIT:
            selections[key] = FieldSelection(name=key, value=value, origin=ORIGIN_EXPLICIT)

    # Apply target transformations after all sources have agreed on a value.
    for name, field in fields.items():
        transform = field.transform
        if transform is None or name not in work:
            continue
        raw_value = work[name]
        transformed = transform(raw_value)
        work[name] = transformed
        selection = selections.get(name)
        if selection is not None:
            selection.raw_value = raw_value
            selection.value = transformed
            selection.transformed = True

    return ResolvedValues(values=work, selections=selections, trace=trace)


def _missing_arguments(
    rule: Rule | None,
    values: dict[str, t.Any],
    rule_defaults: dict[str, t.Any] | None,
) -> list[str]:
    if rule is None:
        return []
    defaults = set(rule_defaults or {})
    return sorted(key for key in rule.arguments - defaults if key not in values)


def _build_candidate(
    app: Flask,
    adapter: MapAdapter,
    endpoint: str,
    explicit: dict[str, t.Any],
    fields: dict[str, LinkField],
    *,
    method: str | None,
    url_scheme: str | None,
    force_external: bool,
    index: int,
    label: str | None,
) -> CandidateAttempt:
    policy = LinkPolicy(target=endpoint, fields=fields) if fields else None
    resolved = resolve_values(app, endpoint, explicit, policy=policy)
    rule = _choose_rule(_rules_for(app, endpoint), resolved.values)
    rule_path = rule.rule if rule is not None else None

    error: Exception | None = None
    url: str | None = None
    try:
        url = adapter.build(
            endpoint,
            resolved.values,
            method=method,
            url_scheme=url_scheme,
            force_external=force_external,
        )
    except BuildError as exc:  # pragma: no cover - exercised by tests
        error = exc

    return CandidateAttempt(
        endpoint=endpoint,
        index=index,
        ok=error is None,
        url=url,
        label=label,
        rule_path=rule_path,
        error_type=type(error).__name__ if error is not None else None,
        error=str(error) if error is not None else None,
        missing=_missing_arguments(
            rule,
            resolved.values,
            dict(rule.defaults or {}) if rule is not None else None,
        ),
        fields=resolved.selections,
    )


def resolve_link(
    app: Flask,
    adapter: MapAdapter,
    target: str,
    values: dict[str, t.Any],
    *,
    method: str | None = None,
    url_scheme: str | None = None,
    force_external: bool = False,
) -> LinkResolution:
    """Resolve ``target`` and build its URL with full provenance.

    See :class:`LinkPolicy` for the declaration contract.  When the matching
    policy declares candidates they are tried in order; the first buildable
    candidate wins and later candidates are not attempted once one succeeds.
    """
    explicit = dict(values)
    policy = get_link_policy(app, target)

    if policy is not None and policy.candidates:
        specs: list[tuple[str, dict[str, LinkField], str | None]] = []
        for candidate in policy.candidates:
            merged_fields = dict(policy.fields)
            if candidate.fields:
                merged_fields.update(candidate.fields)
            specs.append(
                (
                    candidate.endpoint,
                    merged_fields,
                    candidate.label or candidate.endpoint,
                )
            )
    else:
        fields = dict(policy.fields) if policy is not None else {}
        specs = [(target, fields, target)]

    attempts = [
        _build_candidate(
            app,
            adapter,
            endpoint,
            explicit,
            fields,
            method=method,
            url_scheme=url_scheme,
            force_external=force_external,
            index=index,
            label=label,
        )
        for index, (endpoint, fields, label) in enumerate(specs)
    ]

    selected_index = next((attempt.index for attempt in attempts if attempt.ok), None)
    selected = attempts[selected_index] if selected_index is not None else None

    return LinkResolution(
        target=target,
        ok=selected is not None,
        endpoint=selected.endpoint if selected is not None else target,
        url=selected.url if selected is not None else None,
        rule_path=selected.rule_path if selected is not None else None,
        policy=policy.name if policy is not None else None,
        fallback=selected_index is not None and selected_index > 0,
        selected_index=selected_index,
        fields=dict(selected.fields) if selected is not None else {},
        attempts=attempts,
        explicit=explicit,
    )

"""Helpers for business visibility rules layered on top of a tree.

Treebeard normally treats every stored node as a physical member of the tree.
Applications often need a narrower view: a chapter may be disabled, all of its
descendants inherit that state, and a node may explicitly reopen itself (and
therefore its descendants) even below a disabled ancestor.

The helpers in this module keep that business view separate from the physical
tree.  They never drop a closed branch while walking it: descendants below a
closed node must still be inspected because one of them may explicitly reopen.
"""

from dataclasses import dataclass

OPEN = "open"
CLOSED = "closed"
REOPEN = "reopen"
INHERIT = "inherit"

_CLOSED_VALUES = frozenset(
    {
        "closed",
        "close",
        "disabled",
        "disable",
        "inactive",
        "deactivated",
        "hidden",
        "blocked",
        "archived",
        "off",
        "no",
        "false",
        "0",
    }
)
_REOPEN_VALUES = frozenset(
    {
        "reopen",
        "reopened",
        "re-open",
        "re-opened",
        "approved",
        "approved-reopen",
        "approved_reopen",
        "reinstated",
        "restored",
        "force-open",
        "force_open",
        "forceopen",
    }
)
_INHERIT_VALUES = frozenset(
    {
        "",
        "open",
        "normal",
        "default",
        "inherit",
        "inherited",
        "auto",
        "automatic",
        "none",
        "null",
        "yes",
        "true",
        "1",
    }
)

_STATUS_FIELD_CANDIDATES = ("disposition", "visibility", "display_status", "status")
_REOPEN_FIELD_CANDIDATES = ("reopen", "reopened", "is_reopened")
_CLOSED_FIELD_CANDIDATES = ("is_closed", "closed", "is_disabled", "disabled")
_ACTIVE_FIELD_CANDIDATES = (
    "is_active",
    "active",
    "is_enabled",
    "enabled",
    "is_visible",
    "visible",
)
_SELECTABLE_FIELD_CANDIDATES = (
    "selectable",
    "is_selectable",
    "countable",
    "is_countable",
)
_PLACEHOLDER_FIELD_CANDIDATES = (
    "placeholder",
    "is_placeholder",
    "internal",
    "is_internal",
)


class _AttrDict(dict):
    """A small dict with attribute access, useful for summaries and entries."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:  # pragma: no cover - normal Python attribute semantics
            raise AttributeError(name) from exc

    def __setattr__(self, name, value):
        self[name] = value


@dataclass(frozen=True)
class Disposition:
    """The business instruction carried by one node."""

    action: str = INHERIT
    value: object = None


@dataclass(frozen=True)
class ResolvedState:
    """The effective state after applying all explicit overrides on a path."""

    state: str = OPEN
    basis: str = "default"
    source: object = None
    inherited: bool = False


def _model_attr(model, *names, default=None):
    for name in names:
        value = getattr(model, name, None)
        if value is not None:
            return value
    return default


def _concrete_field_names(model):
    return {
        field.name
        for field in model._meta.get_fields()
        if getattr(field, "concrete", False) and getattr(field, "name", None)
    }


def _classify(value, field_name=None):
    if isinstance(value, Disposition):
        return value.action
    if value is None:
        return INHERIT

    if not isinstance(value, (bool, str, bytes)) and hasattr(value, "value"):
        value = value.value

    if isinstance(value, bool):
        if field_name in _REOPEN_FIELD_CANDIDATES:
            return REOPEN if value else INHERIT
        if field_name in _CLOSED_FIELD_CANDIDATES:
            return CLOSED if value else INHERIT
        if field_name in _ACTIVE_FIELD_CANDIDATES:
            return INHERIT if value else CLOSED
        return INHERIT if value else CLOSED

    if isinstance(value, bytes):
        value = value.decode(errors="ignore")

    text = str(value).strip().lower()
    if text in _CLOSED_VALUES:
        return CLOSED
    if text in _REOPEN_VALUES:
        return REOPEN
    return INHERIT


def _selectable_from_model(model):
    fields = _concrete_field_names(model)
    selectable_fields = [name for name in _SELECTABLE_FIELD_CANDIDATES if name in fields]
    placeholder_fields = [name for name in _PLACEHOLDER_FIELD_CANDIDATES if name in fields]
    if not selectable_fields and not placeholder_fields:
        return None

    def selectable(node):
        for name in selectable_fields:
            if getattr(node, name, None) is False:
                return False
        for name in placeholder_fields:
            if getattr(node, name, None) is True:
                return False
        return True

    return selectable


class CoveragePolicy:
    """Resolve how each node changes the effective visibility of its branch.

    ``action`` returns one of:

    * ``"closed"`` - this node is explicitly disabled;
    * ``"reopen"`` - this node is explicitly reopened;
    * ``"inherit"`` - no explicit instruction, use the parent's state.
    """

    def __init__(
        self,
        resolver=None,
        *,
        field=None,
        reopen_field=None,
        selectable=None,
        closed_values=None,
        reopen_values=None,
    ):
        self.resolver = resolver
        self.field = field
        self.reopen_field = reopen_field
        self.selectable_resolver = selectable
        self.closed_values = frozenset(closed_values) if closed_values is not None else _CLOSED_VALUES
        self.reopen_values = frozenset(reopen_values) if reopen_values is not None else _REOPEN_VALUES

    @classmethod
    def from_field(cls, field, *, reopen_field=None, selectable=None, **kwargs):
        return cls(field=field, reopen_field=reopen_field, selectable=selectable, **kwargs)

    @classmethod
    def from_callable(cls, resolver, *, selectable=None, **kwargs):
        return cls(resolver=resolver, selectable=selectable, **kwargs)

    @classmethod
    def for_model(cls, model):
        """Build a policy from explicit model settings or common field names.

        A model can set ``effective_status_resolver``, ``effective_status_field``,
        ``effective_reopen_field`` or ``effective_selectable``.  When these are
        absent, a ``disposition`` field is picked up automatically.  Models
        without any such field simply have an all-open policy, so their
        effective numbers are identical to the physical numbers.
        """

        resolver = _model_attr(model, "effective_status_resolver", "TREEBEARD_EFFECTIVE_STATUS_RESOLVER")
        field = _model_attr(model, "effective_status_field", "TREEBEARD_EFFECTIVE_STATUS_FIELD")
        reopen_field = _model_attr(model, "effective_reopen_field", "TREEBEARD_EFFECTIVE_REOPEN_FIELD")
        selectable = _model_attr(model, "effective_selectable", "TREEBEARD_EFFECTIVE_SELECTABLE")

        if isinstance(resolver, str):
            field = resolver
            resolver = None
        if isinstance(field, str) and not isinstance(field, bool):
            field_name = field
        else:
            field_name = None

        fields = _concrete_field_names(model)
        if field_name is None:
            for candidate in _STATUS_FIELD_CANDIDATES:
                if candidate in fields:
                    field_name = candidate
                    break

        if reopen_field is None:
            for candidate in _REOPEN_FIELD_CANDIDATES:
                if candidate in fields:
                    reopen_field = candidate
                    break

        closed_fields = [name for name in _CLOSED_FIELD_CANDIDATES if name in fields]
        active_fields = [name for name in _ACTIVE_FIELD_CANDIDATES if name in fields]

        if selectable is None:
            selectable = _selectable_from_model(model)

        if resolver is not None:
            return cls(resolver=resolver, selectable=selectable)

        def resolve(node):
            for name in closed_fields:
                if _classify(getattr(node, name, None), name) == CLOSED:
                    return CLOSED

            action = INHERIT
            if field_name:
                action = _classify(getattr(node, field_name, None), field_name)
                if action == CLOSED:
                    return CLOSED
            if reopen_field:
                reopen_action = _classify(getattr(node, reopen_field, None), reopen_field)
                if reopen_action == REOPEN:
                    action = REOPEN
            for name in active_fields:
                if _classify(getattr(node, name, None), name) == CLOSED:
                    return CLOSED
            return action

        return cls(resolver=resolve, field=field_name, reopen_field=reopen_field, selectable=selectable)

    @classmethod
    def always_open(cls):
        return cls(resolver=lambda node: INHERIT)

    def action(self, node):
        if self.resolver is not None:
            raw = self.resolver(node)
        elif self.field is not None:
            raw = getattr(node, self.field, None)
        else:
            raw = None
        action = _classify(raw, self.field)
        if action == INHERIT and self.reopen_field:
            action = _classify(getattr(node, self.reopen_field, None), self.reopen_field)
        return action

    def is_selectable(self, node):
        if self.selectable_resolver is None:
            return True
        return bool(self.selectable_resolver(node))


def apply_state(parent_state, action, node):
    """Apply one node's explicit instruction to its inherited state."""

    if action == CLOSED:
        return ResolvedState(state=CLOSED, basis="closed", source=node, inherited=False)
    if action == REOPEN:
        return ResolvedState(state=OPEN, basis="reopen", source=node, inherited=False)

    source = parent_state.source
    if source is None:
        source = node
    return ResolvedState(
        state=parent_state.state,
        basis=parent_state.basis,
        source=source,
        inherited=source is not node,
    )


def _node_depth(node, fallback=0):
    try:
        return node.get_depth()
    except Exception:  # pragma: no cover - defensive for unsaved/custom nodes
        return fallback


def _fresh_node(manager, node):
    if node is None or getattr(node, "pk", None) is None:
        return node
    fresh = manager.filter(pk=node.pk).first()
    return fresh if fresh is not None else node


def resolve_node_state(manager, node, policy, parent_state=None):
    """Resolve one node's state using the current database ancestry."""

    node = _fresh_node(manager, node)
    if parent_state is None:
        if node.is_root():
            parent_state = ResolvedState()
        else:
            ancestors = sorted(manager.get_ancestors(node), key=_node_depth)
            parent_state = ResolvedState()
            for ancestor in ancestors:
                parent_state = apply_state(parent_state, policy.action(ancestor), ancestor)
    return apply_state(parent_state, policy.action(node), node)


def _label(node):
    if node is None:
        return None
    for name in ("label", "desc", "name", "title", "slug"):
        value = getattr(node, name, None)
        if value not in (None, ""):
            return str(value)
    return f"{node.__class__.__name__}#{getattr(node, 'pk', None)}"


def _make_entry(node, state, *, policy, depth, base_depth):
    selectable = policy.is_selectable(node)
    included = selectable and state.state == OPEN

    if not selectable:
        reason = "not_selectable"
    elif included:
        if state.basis == "reopen":
            reason = "inherited_reopen" if state.inherited else "reopen"
        elif state.basis == "default":
            reason = "inherited_open" if state.inherited else "default_open"
        else:
            reason = "open"
    elif state.state == CLOSED:
        if state.basis == "closed":
            reason = "inherited_closed" if state.inherited else "explicit_closed"
        else:
            reason = "closed"
    else:
        reason = "excluded"

    source = state.source
    if reason == "explicit_closed":
        explanation = "explicitly closed"
    elif reason == "inherited_closed":
        explanation = f"inherits a closed state from {_label(source)}"
    elif reason == "reopen":
        explanation = "explicitly reopened"
    elif reason == "inherited_reopen":
        explanation = f"inherits a reopened state from {_label(source)}"
    elif reason == "not_selectable":
        explanation = "not selectable for this summary"
    elif reason == "inherited_open":
        explanation = f"inherits an open state from {_label(source)}"
    elif reason == "default_open":
        explanation = "open by default"
    else:
        explanation = reason

    relative_depth = depth - base_depth if depth is not None and base_depth is not None else None
    entry = _AttrDict(
        node=node,
        included=included,
        counted=included,
        state=state.state,
        basis=state.basis,
        source=source,
        source_node=source,
        source_label=_label(source),
        source_pk=getattr(source, "pk", None),
        decided_by=source,
        inherited_from=source,
        inherited=state.inherited,
        explicit=state.basis in ("closed", "reopen") and not state.inherited,
        selectable=selectable,
        depth=relative_depth,
        reason=reason,
        explanation=explanation,
        inherited_closed=reason == "inherited_closed",
    )
    _annotate_node(
        node,
        effective_included=included,
        effective_state=state.state,
        effective_basis=state.basis,
        effective_source=source,
        effective_inherited=state.inherited,
        effective_reason=reason,
        effective_selectable=selectable,
        effective_depth=relative_depth,
        effective_explanation=explanation,
    )
    return entry


def _annotate_node(node, **attrs):
    for name, value in attrs.items():
        setattr(node, name, value)


def _resolve_entries(manager, parent, nodes, policy, *, origin_depth=None, parent_state=None):
    """Resolve a flat DFS sequence.

    ``parent`` is the node whose state is the baseline.  When it is ``None``,
    the sequence contains root nodes (possibly several roots).
    """

    entries = []
    if parent is None:
        stack = []
        for node in nodes:
            depth = _node_depth(node)
            while stack and stack[-1][0] >= depth:
                stack.pop()
            base = stack[-1][1] if stack else ResolvedState()
            state = apply_state(base, policy.action(node), node)
            entry = _make_entry(
                node,
                state,
                policy=policy,
                depth=depth,
                base_depth=(origin_depth if origin_depth is not None else depth - 1),
            )
            entries.append(entry)
            stack.append((depth, state))
        return entries

    parent = _fresh_node(manager, parent)
    parent_depth = _node_depth(parent)
    if parent_state is None:
        parent_state = resolve_node_state(manager, parent, policy)

    stack = [(parent_depth, parent_state)]
    for node in nodes:
        depth = _node_depth(node)
        if node.pk == parent.pk:
            entry = _make_entry(
                node,
                parent_state,
                policy=policy,
                depth=depth,
                base_depth=(origin_depth if origin_depth is not None else parent_depth),
            )
            entries.append(entry)
            continue
        while stack and stack[-1][0] >= depth:
            stack.pop()
        base = stack[-1][1] if stack else parent_state
        state = apply_state(base, policy.action(node), node)
        entry = _make_entry(
            node,
            state,
            policy=policy,
            depth=depth,
            base_depth=(origin_depth if origin_depth is not None else parent_depth),
        )
        entries.append(entry)
        stack.append((depth, state))
    return entries


def _make_summary(node, entries, node_entry, *, max_depth, policy, roots=None):
    included = [entry for entry in entries if entry["included"]]
    excluded = [entry for entry in entries if not entry["included"]]
    inherited_closed = [entry for entry in excluded if entry["reason"] == "inherited_closed"]
    summary = _AttrDict(
        node=node,
        node_entry=node_entry,
        entries=entries,
        included=included,
        excluded=excluded,
        members=[entry["node"] for entry in included],
        excluded_nodes=[entry["node"] for entry in excluded],
        inherited_closed=inherited_closed,
        inherited_closed_nodes=[entry["node"] for entry in inherited_closed],
        inherited_closed_members=[entry["node"] for entry in inherited_closed],
        excluded_members=[entry["node"] for entry in excluded],
        included_members=[entry["node"] for entry in included],
        count=len(included),
        effective_count=len(included),
        physical_count=len(entries),
        excluded_count=len(excluded),
        inherited_closed_count=len(inherited_closed),
        max_depth=max_depth,
        policy=policy,
        roots=list(roots or []),
    )
    return summary


def summarize_node(manager, node, *, max_depth=None, policy=None, parent_state=None):
    """Summarize effective descendants below one node."""

    node = _fresh_node(manager, node)
    if parent_state is None:
        node_state = resolve_node_state(manager, node, policy)
    else:
        node_state = apply_state(parent_state, policy.action(node), node)

    nodes = list(manager.get_tree(node, max_depth=max_depth))
    entries = _resolve_entries(
        manager,
        node,
        nodes,
        policy,
        origin_depth=_node_depth(node),
        parent_state=node_state,
    )
    node_entry = next((entry for entry in entries if entry["node"].pk == node.pk), None)
    descendants = [entry for entry in entries if entry["node"].pk != node.pk]
    return _make_summary(
        node,
        descendants,
        node_entry,
        max_depth=max_depth,
        policy=policy,
    )


def summarize_scope(manager, parent=None, *, max_depth=None, policy=None):
    """Summarize a group of roots, or the children of one parent.

    ``max_depth`` is relative to each returned root/child, matching
    ``get_descendant_count(node, max_depth=...)`` rather than mixing levels
    from adjacent branches.
    """

    if parent is None:
        siblings = list(manager.get_root_nodes())
        parent_state = None
    else:
        parent = _fresh_node(manager, parent)
        siblings = list(manager.get_children(parent))
        parent_state = resolve_node_state(manager, parent, policy)

    summaries = [
        summarize_node(manager, sibling, max_depth=max_depth, policy=policy, parent_state=parent_state)
        for sibling in siblings
    ]
    entries = [entry for summary in summaries for entry in summary["entries"]]
    return _make_summary(
        parent,
        entries,
        None,
        max_depth=max_depth,
        policy=policy,
        roots=summaries,
    )


def resolve_descendants(manager, node, nodes, *, max_depth=None, policy=None, parent_state=None):
    """Resolve a sequence returned by the physical descendant API."""

    node = _fresh_node(manager, node)
    if parent_state is None:
        parent_state = resolve_node_state(manager, node, policy)
    nodes = list(nodes)
    return _resolve_entries(
        manager,
        node,
        nodes,
        policy,
        origin_depth=_node_depth(node),
        parent_state=parent_state,
    )


def annotate_group(summaries):
    """Attach summary attributes to the root/child nodes of a group."""

    nodes = []
    for summary in summaries:
        node = summary["node"]
        node_entry = summary["node_entry"] or _AttrDict(included=True, state=OPEN, reason="default_open")
        _annotate_node(
            node,
            effective_included=node_entry.get("included", True),
            effective_state=node_entry.get("state", OPEN),
            effective_basis=node_entry.get("basis", "default"),
            effective_source=node_entry.get("source"),
            effective_inherited=node_entry.get("inherited", False),
            effective_reason=node_entry.get("reason", "default_open"),
            effective_summary=summary,
            effective_members=summary["members"],
            effective_excluded=summary["excluded"],
            effective_excluded_nodes=summary["excluded_nodes"],
            effective_inherited_closed=summary["inherited_closed"],
            effective_inherited_closed_nodes=summary["inherited_closed_nodes"],
            inherited_closed_members=summary["inherited_closed_nodes"],
            excluded_descendant_nodes=summary["excluded_nodes"],
            effective_descendants_count=summary["count"],
            effective_count=summary["count"],
            physical_descendants_count=summary["physical_count"],
            excluded_descendants_count=summary["excluded_count"],
            inherited_closed_count=summary["inherited_closed_count"],
            descendants_count=summary["count"],
        )
        nodes.append(node)
    return nodes

"""Helpers for routing per-validation extra validators.

The public ``extra_validators`` argument on :meth:`wtforms.form.Form.validate`
historically accepted a flat mapping of top-level field names to validators.
These helpers extend that mapping so a validation call can address fields
inside :class:`~wtforms.fields.FormField` and
:class:`~wtforms.fields.FieldList` containers without changing the validators
that are bound to the fields themselves.
"""

import re
from collections.abc import Mapping


_OWN_VALIDATORS = object()


class ExtraValidatorPathError(ValueError, KeyError, IndexError):
    """Raised when an extra validator path cannot be resolved uniquely."""

    def __str__(self):
        if len(self.args) == 1:
            return str(self.args[0])
        return super().__str__()


ExtraValidatorError = ExtraValidatorPathError
UnresolvedExtraValidatorPath = ExtraValidatorPathError


def copy_rule(value):
    """Return a deep copy of the mapping/list parts of a rule value.

    Validator callables and field instances are kept as-is.  Nothing in the
    result aliases a caller-owned list or dict, so a validation call cannot
    leak appended inline validators into the supplied configuration.
    """
    if isinstance(value, Mapping):
        return {key: copy_rule(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [copy_rule(item) for item in value]
    return value


def copy_rules(rules):
    if rules is None:
        return {}
    if not isinstance(rules, Mapping):
        raise TypeError(
            "extra_validators must be a mapping of field paths to validators"
        )
    return copy_rule(rules)


def normalise_rule_value(value):
    """Copy a single rule value and coerce a lone callable to a sequence."""
    if isinstance(value, Mapping):
        return copy_rule(value)
    if isinstance(value, (list, tuple)):
        return [copy_rule(item) for item in value]
    if callable(value):
        return [value]
    return copy_rule(value)


def _is_rule_sequence(value):
    return isinstance(value, (list, tuple)) and not isinstance(value, Mapping)


def merge_rule(existing, new):
    """Merge two rules for the same field or FieldList entry."""
    if existing is None:
        return copy_rule(new)

    if _is_rule_sequence(existing) and _is_rule_sequence(new):
        return [*existing, *new]

    if isinstance(existing, Mapping) and isinstance(new, Mapping):
        result = copy_rule(existing)
        for key, value in new.items():
            result[key] = merge_rule(result.get(key), value)
        return result

    if isinstance(existing, Mapping):
        result = copy_rule(existing)
        own = result.get(_OWN_VALIDATORS, ())
        result[_OWN_VALIDATORS] = [*own, *new] if _is_rule_sequence(new) else new
        return result

    if isinstance(new, Mapping):
        result = copy_rule(new)
        own = result.get(_OWN_VALIDATORS, ())
        result[_OWN_VALIDATORS] = (
            [*existing, *own] if _is_rule_sequence(existing) else existing
        )
        return result

    return new


def _merge_path(target, path, value):
    node = target
    for segment in path[:-1]:
        child = node.get(segment)
        if child is None:
            child = {}
            node[segment] = child
        elif not isinstance(child, Mapping):
            child = {_OWN_VALIDATORS: child}
            node[segment] = child
        node = child

    segment = path[-1]
    node[segment] = merge_rule(node.get(segment), value)


def _relative_name(field, form):
    name = getattr(field, "name", None)
    prefix = getattr(form, "_prefix", "")
    if name is not None and prefix and name.startswith(prefix):
        return name[len(prefix) :]
    return name


def _walk_field(field, path):
    yield field, path, getattr(field, "name", None)

    child_form = getattr(field, "form", None)
    if child_form is not None and hasattr(child_form, "_fields"):
        yield from _walk_form(child_form, path)

    entries = getattr(field, "entries", None)
    if entries is not None:
        for entry in entries:
            entry_path = path + (entry,)
            yield from _walk_field(entry, entry_path)


def _walk_form(form, prefix=()):
    for name, field in form._fields.items():
        yield from _walk_field(field, prefix + (name,))


def _route_aliases(form):
    aliases = {}
    root_prefix = getattr(form, "_prefix", "")

    for field, path, html_name in _walk_form(form):
        names = set()
        if html_name is not None:
            names.add(html_name)
            if root_prefix and html_name.startswith(root_prefix):
                names.add(html_name[len(root_prefix) :])

            submitted_name = html_name
            entries = [
                segment
                for segment in reversed(path)
                if getattr(segment, "_submitted_name", None)
            ]
            for entry in entries:
                submitted_name = submitted_name.replace(
                    entry.name, entry._submitted_name, 1
                )
            if submitted_name != html_name:
                names.add(submitted_name)
                if root_prefix and submitted_name.startswith(root_prefix):
                    names.add(submitted_name[len(root_prefix) :])

        for name in names:
            aliases.setdefault(name, []).append((field, path))

    return aliases


def _short_name_paths(form, value):
    paths = []
    for field, path, _ in _walk_form(form):
        short_name = getattr(field, "short_name", None)
        if short_name is None or str(short_name).isdigit():
            continue
        if short_name == value:
            if path not in paths:
                paths.append(path)
    return paths


def _find_top_field(form, segment):
    if segment in form._fields:
        return segment, form._fields[segment]

    matches = []
    for name, field in form._fields.items():
        candidates = {
            name,
            getattr(field, "short_name", None),
            getattr(field, "name", None),
            _relative_name(field, form),
        }
        if segment in candidates:
            matches.append((name, field))

    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ExtraValidatorPathError(
            f"ambiguous extra validator path segment {segment!r}"
        )
    return None


def _matches_field_identity(form, segment):
    for name, field in form._fields.items():
        if segment is field:
            return name, field
    return None


def resolve_entry(field_list, selector):
    """Resolve one FieldList entry selector.

    Numeric selectors may refer either to the entry's current dense index or
    to the index it originally had in submitted formdata.  If those two
    interpretations point at different entries, the path is ambiguous and an
    error is raised instead of guessing a fallback row.
    """
    entries = field_list.entries

    for entry in entries:
        if selector is entry:
            return entry

    if isinstance(selector, bool):
        matches = []
    elif isinstance(selector, int):
        matches = [
            entry
            for entry in entries
            if getattr(entry, "index", None) == selector
            or getattr(entry, "_submitted_index", None) == selector
        ]
    elif isinstance(selector, str):
        stripped = selector.strip()
        if stripped.lstrip("-").isdigit():
            matches = _match_numeric_entries(entries, int(stripped))
        else:
            matches = []
            for entry in entries:
                names = {
                    getattr(entry, "name", None),
                    getattr(entry, "_submitted_name", None),
                    getattr(entry, "short_name", None),
                }
                if selector in names:
                    matches.append(entry)
    else:
        matches = []

    distinct = []
    for entry in matches:
        if not any(existing is entry for existing in distinct):
            distinct.append(entry)

    if len(distinct) == 1:
        return distinct[0]

    field_name = getattr(field_list, "name", None)
    if not distinct:
        raise ExtraValidatorPathError(
            f"no FieldList entry matches {selector!r} at {field_name!r}"
        )

    indexes = [
        (
            getattr(entry, "index", None),
            getattr(entry, "_submitted_index", None),
        )
        for entry in distinct
    ]
    raise ExtraValidatorPathError(
        f"ambiguous FieldList entry {selector!r} at {field_name!r}: {indexes!r}"
    )


def _match_numeric_entries(entries, value):
    return [
        entry
        for entry in entries
        if getattr(entry, "index", None) == value
        or getattr(entry, "_submitted_index", None) == value
    ]


def _resolve_below(field, remaining, original):
    if not remaining:
        return []

    child_form = getattr(field, "form", None)
    if child_form is not None and hasattr(child_form, "_fields"):
        return _resolve_segments(child_form, remaining, original)

    if hasattr(field, "entries"):
        selector = remaining[0]
        try:
            entry = resolve_entry(field, selector)
        except ExtraValidatorPathError as error:
            raise ExtraValidatorPathError(
                f"extra validator path {original!r}: {error}"
            ) from None

        if len(remaining) == 1:
            return [entry]
        return [entry, *_resolve_below(entry, remaining[1:], original)]

    raise ExtraValidatorPathError(
        f"extra validator path {original!r} descends through non-container "
        f"field {getattr(field, 'name', field)!r}"
    )


def _resolve_segments(form, segments, original):
    if not segments:
        raise ExtraValidatorPathError(f"empty extra validator path {original!r}")

    segment = segments[0]
    identity = _matches_field_identity(form, segment)
    if identity is not None:
        name, field = identity
    else:
        found = _find_top_field(form, segment)
        if found is None:
            raise ExtraValidatorPathError(
                f"extra validator path {original!r} has no field segment "
                f"{segment!r}"
            )
        name, field = found

    path = [name]
    path.extend(_resolve_below(field, segments[1:], original))
    return path


_PATH_SPLIT_SEPARATORS = ("::", ".", "/", ":")
_BRACKET_PATH_RE = re.compile(r"\[([^\]]+)\]")


def _split_path(value):
    if "[" in value and "]" in value:
        value = _BRACKET_PATH_RE.sub(r".\1", value)

    for separator in _PATH_SPLIT_SEPARATORS:
        if separator in value:
            parts = [part for part in value.split(separator) if part]
            if len(parts) > 1:
                return parts
    return None


def _coerce_segment(segment):
    if isinstance(segment, str) and segment.lstrip("-").isdigit():
        return int(segment)
    return segment


def _resolve_dashed_below(field, value, original):
    child_form = getattr(field, "form", None)
    if child_form is not None and hasattr(child_form, "_fields"):
        return _resolve_dashed(child_form, value, original)

    if not hasattr(field, "entries"):
        raise ExtraValidatorPathError(
            f"extra validator path {original!r} cannot descend into "
            f"{getattr(field, 'name', field)!r}"
        )

    separator = getattr(field, "_field_separator", "-")
    if separator and separator in value:
        selector, remaining = value.split(separator, 1)
    else:
        selector, remaining = value, ""

    entry = resolve_entry(field, _coerce_segment(selector))
    if not remaining:
        return [entry]
    return [entry, *_resolve_dashed_below(entry, remaining, original)]


def _resolve_dashed(form, value, original):
    candidates = []

    for name, field in form._fields.items():
        names = {name, getattr(field, "name", None), _relative_name(field, form)}
        short_name = getattr(field, "short_name", None)
        if short_name is not None and not str(short_name).isdigit():
            names.add(short_name)

        for candidate in names:
            if candidate is None or not isinstance(candidate, str):
                continue
            if value == candidate:
                candidates.append((name, field, []))
                continue

            separators = {"-"}
            field_separator = getattr(field, "separator", None)
            list_separator = getattr(field, "_separator", None)
            if field_separator:
                separators.add(field_separator)
            if list_separator:
                separators.add(list_separator)

            for separator in separators:
                prefix = candidate + separator
                if value.startswith(prefix):
                    candidates.append((name, field, value[len(prefix) :]))

    if not candidates:
        return None

    paths = []
    for name, field, remaining in candidates:
        if not remaining:
            paths.append([name])
            continue

        if hasattr(field, "form") and hasattr(field.form, "_fields"):
            child = _resolve_dashed(field.form, remaining, original)
            if child is not None:
                paths.append([name, *child])
            continue

        if hasattr(field, "entries"):
            field_separator = getattr(field, "_field_separator", "-")
            if field_separator and field_separator in remaining:
                selector, child_remaining = remaining.split(field_separator, 1)
            else:
                selector, child_remaining = remaining, ""

            try:
                entry = resolve_entry(field, _coerce_segment(selector))
            except ExtraValidatorPathError:
                continue

            if not child_remaining:
                paths.append([name, entry])
            else:
                child = _resolve_dashed_below(entry, child_remaining, original)
                paths.append([name, entry, *child])

    distinct = []
    for path in paths:
        if path not in distinct:
            distinct.append(path)

    if len(distinct) == 1:
        return distinct[0]
    if len(distinct) > 1:
        raise ExtraValidatorPathError(
            f"ambiguous extra validator path {original!r}"
        )
    return None


def resolve_path(form, key):
    """Resolve a caller key to a canonical route below ``form``."""
    if hasattr(key, "_form") and hasattr(key, "short_name"):
        matches = [
            path
            for field, path, _ in _walk_form(form)
            if field is key
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise ExtraValidatorPathError(
                f"ambiguous extra validator field {key!r}"
            )
        raise ExtraValidatorPathError(
            f"extra validator field {key!r} is not bound to this form"
        )

    if isinstance(key, (tuple, list)):
        return _resolve_segments(form, list(key), key)

    if isinstance(key, str):
        if key in form._fields:
            return (key,)

        aliases = _route_aliases(form)
        matches = aliases.get(key, ())
        distinct = []
        for field, path in matches:
            if path not in distinct:
                distinct.append(path)
        if len(distinct) == 1:
            return distinct[0]
        if len(distinct) > 1:
            raise ExtraValidatorPathError(
                f"ambiguous extra validator path {key!r}"
            )

        parts = _split_path(key)
        if parts is not None:
            return _resolve_segments(
                form, [_coerce_segment(part) for part in parts], key
            )

        dashed = _resolve_dashed(form, key, key)
        if dashed is not None:
            return dashed

        short_paths = _short_name_paths(form, key)
        if len(short_paths) > 1:
            raise ExtraValidatorPathError(
                f"ambiguous extra validator path {key!r}"
            )

        raise ExtraValidatorPathError(
            f"no field matches extra validator path {key!r}"
        )

    try:
        if key in form._fields:
            return (key,)
    except TypeError:
        pass

    raise ExtraValidatorPathError(
        f"no field matches extra validator path {key!r}"
    )


def prepare_form_rules(form, rules):
    """Convert caller-supplied paths to local routes for one form."""
    if rules is None:
        return {}

    if not isinstance(rules, Mapping):
        raise TypeError(
            "extra_validators must be a mapping of field paths to validators"
        )

    prepared = {}
    for key, value in rules.items():
        if key is _OWN_VALIDATORS:
            prepared[_OWN_VALIDATORS] = copy_rule(value)
            continue

        path = resolve_path(form, key)
        _merge_path(prepared, path, normalise_rule_value(value))

    return prepared


def prepare_entry_rules(field_list, rules):
    """Convert FieldList selector keys to rules keyed by entry instances."""
    if not rules:
        return {}

    prepared = {}
    for selector, value in rules.items():
        if selector is _OWN_VALIDATORS:
            continue
        entry = resolve_entry(field_list, selector)
        prepared[entry] = merge_rule(
            prepared.get(entry), normalise_rule_value(value)
        )

    return prepared


def split_own_validators(extra_validators):
    """Separate container-level validators from nested entry rules."""
    if isinstance(extra_validators, Mapping):
        own = extra_validators.get(_OWN_VALIDATORS, ())
        nested = {
            key: value
            for key, value in extra_validators.items()
            if key is not _OWN_VALIDATORS
        }
    else:
        own = extra_validators or ()
        nested = {}

    return own, nested

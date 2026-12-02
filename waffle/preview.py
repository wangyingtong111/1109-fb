from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from django.http import HttpRequest

import waffle
from waffle.defaults import UNDETERMINED, UNCONFIGURED
from waffle.models import CACHE_EMPTY
from waffle.utils import get_cache, get_setting, keyfmt


def _status_for(value: Any) -> str:
    if value is True:
        return 'active'
    if value is False:
        return 'inactive'
    if value == UNCONFIGURED:
        return 'unconfigured'
    if value == UNDETERMINED:
        return 'undetermined'
    return str(value)


@dataclass(frozen=True, eq=False)
class PreviewResult:
    """The non-mutating result of previewing a Waffle object.

    ``value`` is a boolean when the existing record is enough to decide,
    ``UNCONFIGURED`` when there is no baseline record and no proposed change,
    and ``UNDETERMINED`` when the request is missing an allocation that a real
    request would create.
    """

    name: str
    value: bool | str
    configured: bool
    present_in_db: bool
    source: str
    evaluated: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()
    undetermined: tuple[str, ...] = ()
    version: str = ''
    waffle_version: str = ''
    conditions: Mapping[str, Any] = field(default_factory=dict)
    receipt: Mapping[str, Any] = field(default_factory=dict)

    @property
    def status(self) -> str:
        return _status_for(self.value)

    @property
    def is_active(self) -> bool | None:
        return self.value if isinstance(self.value, bool) else None

    @property
    def active(self) -> bool | None:
        return self.is_active

    @property
    def missing(self) -> tuple[str, ...]:
        return self.undetermined

    @property
    def missing_config(self) -> tuple[str, ...]:
        if self.value == UNCONFIGURED:
            return ('flag',) if not self.present_in_db else ()
        return ()

    @property
    def unknown(self) -> tuple[str, ...]:
        return self.undetermined

    @property
    def indeterminate(self) -> tuple[str, ...]:
        return self.undetermined

    @property
    def determined(self) -> bool:
        return isinstance(self.value, bool)

    def as_dict(self) -> dict[str, Any]:
        return {
            'name': self.name,
            'value': self.value,
            'is_active': self.is_active,
            'status': self.status,
            'configured': self.configured,
            'present_in_db': self.present_in_db,
            'source': self.source,
            'evaluated': list(self.evaluated),
            'skipped': list(self.skipped),
            'undetermined': list(self.undetermined),
            'missing_config': list(self.missing_config),
            'version': self.version,
            'waffle_version': self.waffle_version,
            'conditions': dict(self.conditions),
            'receipt': dict(self.receipt),
        }

    to_dict = as_dict

    def __getitem__(self, item: str) -> Any:
        return self.as_dict()[item]

    def __iter__(self) -> Iterator[str]:
        return iter(self.as_dict())

    def __len__(self) -> int:
        return len(self.as_dict())

    def __bool__(self) -> bool:
        return bool(self.is_active)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, bool):
            return self.is_active is other
        if isinstance(other, str):
            return self.value == other
        if isinstance(other, PreviewResult):
            return self.as_dict() == other.as_dict()
        return NotImplemented

    def __hash__(self) -> int:
        return hash((self.name, self.value, self.version, self.status))

    def compare(self, real: Any) -> dict[str, Any]:
        """Return a receipt that names the preview and real read versions."""
        real_value = real.value if isinstance(real, PreviewResult) else real
        real_version = real.version if isinstance(real, PreviewResult) else None
        return {
            'preview_value': self.value,
            'preview_status': self.status,
            'preview_version': self.version,
            'real_value': real_value,
            'real_status': _status_for(real_value),
            'real_version': real_version,
            'differs': self.value != real_value,
            'conditions': dict(self.conditions),
            'receipt': dict(self.receipt),
        }


FLAG_FIELDS = (
    'everyone', 'percent', 'testing', 'superusers', 'staff',
    'authenticated', 'languages', 'rollout', 'note', 'groups', 'users',
)
SWITCH_FIELDS = ('active', 'note')
SAMPLE_FIELDS = ('percent', 'note')
NAME_KEYS = ('name', 'flag', 'switch', 'sample')


def _normalise_changes(  # noqa: PLR0911
    changes: Any,
    name: str,
    fields: tuple[str, ...] = FLAG_FIELDS,
    bool_field: str = 'everyone',
    bool_mapping: Mapping[bool, Any] | None = None,
) -> tuple[dict[str, Any] | None, bool]:
    """Return field changes for ``name`` and whether a proposal was found."""
    if changes is None:
        return None, False

    if isinstance(changes, Mapping):
        if name in changes:
            proposal = changes[name]
            if proposal is None:
                return None, False
            if isinstance(proposal, bool):
                value = bool_mapping[proposal] if bool_mapping is not None else proposal
                return {bool_field: value}, True
            if isinstance(proposal, Mapping):
                return dict(proposal), True
            if hasattr(proposal, '__dict__'):
                return {
                    key: value
                    for key, value in vars(proposal).items()
                    if not key.startswith('_')
                }, True
            if bool_mapping is not None:
                return {bool_field: proposal}, True
        change_name = next((changes[key] for key in NAME_KEYS if key in changes), None)
        if change_name == name:
            return {
                key: value
                for key, value in changes.items()
                if key not in NAME_KEYS
            }, True
        # A flat mapping is interpreted as fields for the previewed object
        # only when every key is a known field. Otherwise it is a mapping of
        # proposals keyed by another object's name and must not leak across.
        if changes and set(changes).issubset(set(fields)):
            return dict(changes), True
        return None, False

    if isinstance(changes, (list, tuple)):
        for item in changes:
            if isinstance(item, Mapping):
                change_name = next((item[key] for key in NAME_KEYS if key in item), None)
                if change_name == name:
                    return {
                        key: value
                        for key, value in item.items()
                        if key not in (*NAME_KEYS, 'pk', 'id')
                    }, True
            elif getattr(item, 'name', None) == name:
                return {
                    key: value
                    for key, value in vars(item).items()
                    if not key.startswith('_') and key not in ('pk', 'id')
                }, True
        return None, False

    if getattr(changes, 'name', None) == name:
        return {
            key: value
            for key, value in vars(changes).items()
            if not key.startswith('_') and key not in ('pk', 'id')
        }, True
    return None, False


def _preview_relation_ids(value: Any) -> set:
    if value is None:
        return set()
    try:
        items = list(value)
    except TypeError:
        items = [value]
    result = set()
    for item in items:
        if isinstance(item, Mapping):
            candidate = item.get('pk', item.get('id'))
        else:
            candidate = item
        if candidate is not None:
            result.add(getattr(candidate, 'pk', candidate))
    return result


def _copy_for_preview(flag: Any, changes: dict[str, Any] | None, proposed: bool) -> Any:
    if not flag.pk and not proposed:
        return flag

    if flag.pk:
        preview = copy.copy(flag)
        preview._preview_mode = True
        preview._prefetched_user_ids = _relation_ids_for_preview(flag, 'users')
        preview._prefetched_group_ids = _relation_ids_for_preview(flag, 'groups')
    else:
        preview = type(flag)(name=flag.name)
        preview._preview_mode = True
        # An unsaved proposal has no relation rows; avoid asking the related
        # managers for them.
        preview._prefetched_user_ids = set()
        preview._prefetched_group_ids = set()

    for key, value in (changes or {}).items():
        if key in ('groups', 'users'):
            continue
        if hasattr(preview, key):
            setattr(preview, key, value)

    if changes and 'groups' in changes:
        preview._prefetched_group_ids = _preview_relation_ids(changes['groups'])
    if changes and 'users' in changes:
        preview._prefetched_user_ids = _preview_relation_ids(changes['users'])
    return preview


def _relation_ids_for_preview(flag: Any, relation: str) -> set:
    key_fmt = get_setting('FLAG_USERS_CACHE_KEY' if relation == 'users' else 'FLAG_GROUPS_CACHE_KEY')
    cache_key = keyfmt(key_fmt, flag.name)
    cached = get_cache().get(cache_key)
    if cached == CACHE_EMPTY:
        return set()
    if cached:
        return set(cached)
    # Read without warming the relation cache. Preview must not change what
    # a subsequent real request sees.
    return set(getattr(flag, relation).all().values_list('pk', flat=True))


def _flag_version(flag: Any, pending: bool) -> tuple[str, dict[str, Any]]:
    fields = (
        'everyone', 'percent', 'testing', 'superusers', 'staff',
        'authenticated', 'languages', 'rollout',
    )
    conditions = {field: getattr(flag, field, None) for field in fields}
    payload = {
        'name': getattr(flag, 'name', None),
        'fields': conditions,
        'pending': pending,
        'waffle_version': waffle.__version__,
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode('utf-8')
    ).hexdigest()[:16]
    return digest, conditions


def preview_flag(
    request: HttpRequest,
    flag_name: str,
    changes: Any = None,
    overrides: Any = None,
    *,
    as_value: bool = False,
    **kwargs: Any,
) -> PreviewResult | bool | str:
    """Explain what a request would see for a proposed flag configuration.

    The preview follows the exact rule order used by real requests, but it
    never samples, sets ``request.waffles``, writes cookies, creates missing
    flags, or populates the flag/relation caches. ``changes`` may be a mapping
    of field changes for this flag, a mapping of ``{flag_name: changes}``, or a
    list of change objects with names.
    """
    if changes is None:
        changes = kwargs.get('proposals', kwargs.get('pending', kwargs.get('pending_changes')))
    if overrides is not None:
        changes = overrides

    model = waffle.get_waffle_flag_model()
    current = model.get_for_preview(flag_name)
    field_changes, proposed = _normalise_changes(changes, flag_name)
    configured = bool(current.pk) or proposed

    if not configured:
        current._log_missing()
        version, conditions = _flag_version(current, pending=False)
        receipt = {
            'flag': flag_name,
            'status': 'unconfigured',
            'source': 'missing',
            'waffle_version': waffle.__version__,
            'config_version': version,
            'database_version': None,
            'database': None,
            'pending': False,
            'conditions': conditions,
        }
        result = PreviewResult(
            name=flag_name,
            value=UNCONFIGURED,
            configured=False,
            present_in_db=False,
            source='missing',
            version=version,
            waffle_version=waffle.__version__,
            conditions=conditions,
            receipt=receipt,
        )
        return result.value if as_value else result

    preview = _copy_for_preview(current, field_changes, proposed)
    evaluation = preview._evaluate_active(request, read_only=True)
    version, conditions = _flag_version(preview, pending=proposed)
    if current.pk:
        database_version, _ = _flag_version(current, pending=False)
    else:
        database_version = None

    receipt = {
        'flag': flag_name,
        'status': _status_for(evaluation.value),
        'source': evaluation.source,
        'waffle_version': waffle.__version__,
        'config_version': version,
        'database_version': database_version,
        'database': current.pk,
        'pending': proposed,
        'evaluated': list(evaluation.evaluated),
        'skipped': list(evaluation.skipped),
        'undetermined': list(evaluation.undetermined),
        'conditions': conditions,
    }
    result = PreviewResult(
        name=flag_name,
        value=evaluation.value,
        configured=True,
        present_in_db=bool(current.pk),
        source=evaluation.source,
        evaluated=evaluation.evaluated,
        skipped=evaluation.skipped,
        undetermined=evaluation.undetermined,
        version=version,
        waffle_version=waffle.__version__,
        conditions=conditions,
        receipt=receipt,
    )
    return result.value if as_value else result


def preview_switch(name: str, changes: Any = None, **kwargs: Any) -> PreviewResult:
    """Preview a switch without creating or caching a missing record."""
    if changes is None:
        changes = kwargs.get('proposals', kwargs.get('pending', kwargs.get('pending_changes')))
    model = waffle.get_waffle_switch_model()
    current = model.get_for_preview(name)
    field_changes, proposed = _normalise_changes(
        changes, name, SWITCH_FIELDS, bool_field='active'
    )
    if field_changes is None:
        field_changes = {}
    if not current.pk and not proposed:
        value = UNCONFIGURED
        configured = False
    else:
        value = bool(field_changes.get('active', getattr(current, 'active', False)))
        configured = True
    receipt = {
        'switch': name,
        'status': _status_for(value),
        'source': 'active' if configured else 'missing',
        'waffle_version': waffle.__version__,
    }
    return PreviewResult(
        name=name,
        value=value,
        configured=configured,
        present_in_db=bool(current.pk),
        source='active' if configured else 'missing',
        waffle_version=waffle.__version__,
        receipt=receipt,
    )


def preview_sample(name: str, changes: Any = None, **kwargs: Any) -> PreviewResult:
    """Preview a sample without consuming a percentage draw."""
    if changes is None:
        changes = kwargs.get('proposals', kwargs.get('pending', kwargs.get('pending_changes')))
    model = waffle.get_waffle_sample_model()
    current = model.get_for_preview(name)
    field_changes, proposed = _normalise_changes(
        changes, name, SAMPLE_FIELDS, bool_field='percent',
        bool_mapping={True: 100.0, False: 0.0},
    )
    if field_changes is None:
        field_changes = {}
    percent = field_changes.get('percent', getattr(current, 'percent', None))
    if not current.pk and not proposed:
        value, source = UNCONFIGURED, 'missing'
    elif percent in (0, 0.0, '0', '0.0'):
        value, source = False, 'percent'
    elif percent in (100, 100.0, '100', '100.0'):
        value, source = True, 'percent'
    else:
        value, source = UNDETERMINED, 'percent'
    receipt = {
        'sample': name,
        'status': _status_for(value),
        'source': source,
        'waffle_version': waffle.__version__,
    }
    return PreviewResult(
        name=name,
        value=value,
        configured=bool(current.pk) or proposed,
        present_in_db=bool(current.pk),
        source=source,
        undetermined=('sample_draw',) if value == UNDETERMINED else (),
        waffle_version=waffle.__version__,
        receipt=receipt,
    )


def preview_flags(
    request: HttpRequest,
    flag_names: list[str] | tuple[str, ...] | None = None,
    changes: Any = None,
) -> dict[str, PreviewResult]:
    """Preview several flags independently."""
    if flag_names is None:
        names = [flag.name for flag in waffle.get_waffle_flag_model().get_all_from_db()]
        if isinstance(changes, Mapping):
            names.extend(name for name in changes if isinstance(changes[name], Mapping))
    else:
        names = list(flag_names)
    return {name: preview_flag(request, name, changes=changes) for name in names}


flag_preview = preview_flag
flag_preview_is_active = preview_flag
preview_flag_is_active = preview_flag
preview_switch_is_active = preview_switch
preview_sample_is_active = preview_sample
switch_preview = preview_switch
sample_preview = preview_sample

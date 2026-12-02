from __future__ import unicode_literals

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.utils.timezone import now

from actstream import settings as actstream_settings


ROLE_FIELDS = ('actor', 'target', 'action_object')
ALL_ROLES = ''


class AssociationError(Exception):
    """
    Base class for diagnostics produced while resolving an historical object.
    """

    def __init__(self, message, *, role=None, path=None, action=None):
        super(AssociationError, self).__init__(message)
        self.role = role
        self.path = path or []
        self.action = action


class AssociationCycleError(AssociationError):
    pass


class UnregisteredAssociationError(AssociationError):
    pass


@dataclass(frozen=True)
class AssociationKey:
    content_type_id: int
    object_id: str

    def describe(self):
        return '{}.{}'.format(self.content_type_id, self.object_id)


@dataclass
class Association:
    source_content_type: ContentType
    source_object_id: str
    target_content_type: ContentType
    target_object_id: str
    role: str = ALL_ROLES
    reason: str = ''
    active: bool = True
    created_at: datetime = field(default_factory=now)
    revoked_at: datetime = None
    uid: str = field(default_factory=lambda: str(uuid.uuid4()))

    @property
    def source_key(self):
        return AssociationKey(self.source_content_type_id, self.source_object_id)

    @property
    def target_key(self):
        return AssociationKey(self.target_content_type_id, self.target_object_id)

    @property
    def source_content_type_id(self):
        return self.source_content_type.pk

    @property
    def target_content_type_id(self):
        return self.target_content_type.pk

    def revoke(self, at=None):
        self.active = False
        self.revoked_at = at or now()
        return self

    def restore(self):
        self.active = True
        self.revoked_at = None
        return self

    def as_dict(self):
        return {
            'uid': self.uid,
            'source': self.source_key.describe(),
            'target': self.target_key.describe(),
            'role': self.role,
            'reason': self.reason,
            'active': self.active,
            'created_at': self.created_at,
            'revoked_at': self.revoked_at,
        }


@dataclass
class AssociationResolution:
    original_content_type: ContentType
    original_object_id: str
    content_type: ContentType
    object_id: str
    obj: object
    path: list
    associations: list
    fallback: bool = False

    @property
    def original_key(self):
        return AssociationKey(
            self.original_content_type.pk, self.original_object_id
        )

    @property
    def key(self):
        return AssociationKey(self.content_type.pk, self.object_id)

    @property
    def migrated(self):
        return self.original_key != self.key

    def describe(self):
        if not self.migrated:
            return 'No association migration for {}'.format(
                self.original_key.describe()
            )
        return ' -> '.join(
            node.describe() for node in self.path
        )


_ASSOCIATIONS = {}
_ASSOCIATION_LOCK = threading.RLock()


def _normalise_role(role):
    if role in (None, '', '*'):
        return ALL_ROLES
    return str(role)


def _normalise_id(value):
    return str(value)


def _object_ref(value):
    if isinstance(value, tuple) and len(value) == 2:
        content_type, object_id = value
        if not isinstance(content_type, ContentType):
            content_type = ContentType.objects.get_for_id(content_type)
        return content_type, _normalise_id(object_id)

    if isinstance(value, ContentType):
        raise TypeError('A ContentType needs an object id as well.')

    content_type = ContentType.objects.get_for_model(value)
    return content_type, _normalise_id(value.pk)


def _key(value):
    content_type, object_id = _object_ref(value)
    return AssociationKey(content_type.pk, object_id)


def _get_object(key):
    content_type = ContentType.objects.get_for_id(key.content_type_id)
    model = content_type.model_class()
    if model is None:
        return None
    manager = getattr(model, '_default_manager', model.objects)
    try:
        return manager.filter(pk=key.object_id).first()
    except (TypeError, ValueError):
        return None


def associate(source, target, role=None, reason='', active=True):
    """
    Records a read-time association from ``source`` to ``target``.

    The action rows themselves are deliberately not changed.  ``role`` may be
    ``actor``, ``target``, ``action_object``, or empty to apply to every role.
    """

    source_ct, source_id = _object_ref(source)
    target_ct, target_id = _object_ref(target)
    role = _normalise_role(role)

    with _ASSOCIATION_LOCK:
        for association in _ASSOCIATIONS.values():
            if (
                association.source_content_type_id == source_ct.pk
                and association.source_object_id == source_id
                and association.target_content_type_id == target_ct.pk
                and association.target_object_id == target_id
                and association.role == role
                and association.active
            ):
                return association
        association = Association(
            source_content_type=source_ct,
            source_object_id=source_id,
            target_content_type=target_ct,
            target_object_id=target_id,
            role=role,
            reason=reason or '',
            active=bool(active),
        )
        _ASSOCIATIONS[association.uid] = association
        return association


def revoke(association=None, *, source=None, target=None, role=None, at=None):
    """
    Revokes one association record or the matching source/target/role edge.

    Revocation is metadata only; historical actions are left untouched.
    """

    if association is not None:
        association.revoke(at=at)
        return [association]

    if role is not None:
        role = _normalise_role(role)
    revoked = []
    with _ASSOCIATION_LOCK:
        for item in _ASSOCIATIONS.values():
            if not item.active:
                continue
            if source is not None:
                source_ct, source_id = _object_ref(source)
                if (
                    item.source_content_type_id != source_ct.pk
                    or item.source_object_id != source_id
                ):
                    continue
            if target is not None:
                target_ct, target_id = _object_ref(target)
                if (
                    item.target_content_type_id != target_ct.pk
                    or item.target_object_id != target_id
                ):
                    continue
            if role is not None and item.role != role:
                continue
            item.revoke(at=at)
            revoked.append(item)
    return revoked


def associations():
    """Returns a snapshot of all recorded association migrations."""

    with _ASSOCIATION_LOCK:
        return list(_ASSOCIATIONS.values())


def clear_associations():
    with _ASSOCIATION_LOCK:
        _ASSOCIATIONS.clear()


def _records_for_source(key, role):
    with _ASSOCIATION_LOCK:
        records = [
            item for item in _ASSOCIATIONS.values()
            if item.source_key == key
        ]

    role = _normalise_role(role)
    role_records = [item for item in records if item.role == role]
    if role_records:
        return [item for item in role_records if item.active]
    return [
        item for item in records
        if item.role == ALL_ROLES and item.active
    ]


def _has_records_for_source(key, role):
    with _ASSOCIATION_LOCK:
        records = [
            item for item in _ASSOCIATIONS.values()
            if item.source_key == key
        ]
    role = _normalise_role(role)
    role_records = [item for item in records if item.role == role]
    if role_records:
        return True
    return any(item.role == ALL_ROLES for item in records)


def _select_edge(candidates):
    return max(candidates, key=lambda item: (item.created_at, item.uid))


def _current_object_from_resolver(role, content_type, object_id, action=None):
    resolver_path = None
    for name in (
        'ASSOCIATION_RESOLVER',
        'ACTION_ASSOCIATION_RESOLVER',
        'OBJECT_MIGRATION_RESOLVER',
        'MIGRATION_RESOLVER',
    ):
        resolver_path = actstream_settings.SETTINGS.get(name)
        if resolver_path:
            break
    if not resolver_path:
        return None

    from actstream.settings import import_obj

    resolver = import_obj(resolver_path) if isinstance(resolver_path, str) else resolver_path
    if hasattr(resolver, 'resolve'):
        result = resolver.resolve(
            role=role,
            content_type=content_type,
            object_id=object_id,
            action=action,
        )
    else:
        result = resolver(role, content_type, object_id, action)

    if result is None:
        return None
    if isinstance(result, dict):
        if result.get('object') is not None:
            return result['object']
        content_type = result.get('content_type') or content_type
        if not isinstance(content_type, ContentType):
            content_type = ContentType.objects.get_for_id(content_type)
        object_id = result.get('object_id')
        if object_id is None:
            return None
        return _get_object(AssociationKey(content_type.pk, _normalise_id(object_id)))
    if isinstance(result, tuple) and len(result) == 2:
        content_type, object_id = result
        if not isinstance(content_type, ContentType):
            content_type = ContentType.objects.get_for_id(content_type)
        return _get_object(AssociationKey(content_type.pk, _normalise_id(object_id)))
    return result


def _implicit_current_is_enabled():
    enabled = actstream_settings.SETTINGS.get(
        'ASSOCIATION_AUTO_CURRENT',
        actstream_settings.SETTINGS.get('AUTO_CURRENT_OBJECT', True),
    )
    return bool(enabled)


def _model_can_use_latest_current(content_type):
    """
    A model without a unique business identifier is the local convention for
    successive readable representations of the same material.

    Models with a unique field (users, groups, sites, and most ordinary domain
    records) never opt into this fallback implicitly.
    """

    model = content_type.model_class()
    if model is None or not issubclass(model, models.Model):
        return False
    meta = model._meta
    if meta.unique_together:
        return False
    for item in getattr(meta, 'total_unique_constraints', ()):
        if item.fields:
            return False
    for field in meta.concrete_fields:
        if field.primary_key:
            continue
        if field.unique:
            return False
    return True


def _latest_key(content_type):
    if not _implicit_current_is_enabled():
        return None
    if not _model_can_use_latest_current(content_type):
        return None
    model = content_type.model_class()
    pk_name = model._meta.pk.name
    latest = (
        model._default_manager
        .order_by('-{}'.format(pk_name))
        .values_list(pk_name, flat=True)
        .first()
    )
    if latest is None:
        return None
    return AssociationKey(content_type.pk, _normalise_id(latest))


def _latest_object(content_type, object_id):
    latest_key = _latest_key(content_type)
    if latest_key is None or latest_key.object_id == _normalise_id(object_id):
        return None
    return _get_object(latest_key)


def resolve_association(value, role=None, action=None):
    """
    Resolves the current readable object for a stored generic relation value.

    Explicit migrations are followed first.  Each role has its own branch
    choice, and revoked role-specific edges do not fall back to a stale global
    edge.  The function is read-only and raises a diagnostic subclass of
    :class:`AssociationError` for cycles and missing destinations.
    """

    role = _normalise_role(role)
    original_obj = value if isinstance(value, models.Model) else None
    original_ct, original_id = _object_ref(value)
    original_key = AssociationKey(original_ct.pk, original_id)
    current_key = original_key
    path = [current_key]
    seen = {current_key}
    used = []

    while True:
        candidates = _records_for_source(current_key, role)
        if not candidates:
            break
        candidate = _select_edge(candidates)
        next_key = candidate.target_key
        if next_key in seen:
            path.append(next_key)
            raise AssociationCycleError(
                "Association migration cycle for role {!r}: {}".format(
                    role,
                    ' -> '.join(node.describe() for node in path),
                ),
                role=role,
                path=path,
                action=action,
            )
        path.append(next_key)
        seen.add(next_key)
        used.append(candidate)
        current_key = next_key

    if not used and not _has_records_for_source(original_key, role):
        resolver_obj = _current_object_from_resolver(
            role, original_ct, original_id, action=action
        )
        if resolver_obj is not None:
            resolved_ct, resolved_id = _object_ref(resolver_obj)
            current_key = AssociationKey(resolved_ct.pk, resolved_id)
            if current_key != original_key:
                path.append(current_key)
                return AssociationResolution(
                    original_ct, original_id,
                    resolved_ct, resolved_id,
                    resolver_obj, path, used, fallback=True,
                )

    if not used and role != 'actor' and not _has_records_for_source(
        original_key, role
    ):
        latest = _latest_object(original_ct, original_id)
        if latest is not None:
            latest_ct, latest_id = _object_ref(latest)
            current_key = AssociationKey(latest_ct.pk, latest_id)
            path.append(current_key)
            return AssociationResolution(
                original_ct, original_id,
                latest_ct, latest_id,
                latest, path, used, fallback=True,
            )

    if current_key == original_key and original_obj is not None:
        current_obj = original_obj
    else:
        current_obj = _get_object(current_key)
    if current_obj is None:
        raise UnregisteredAssociationError(
            "Association migration for role {!r} points to an unregistered "
            "object: {}".format(role, current_key.describe()),
            role=role,
            path=path,
            action=action,
        )

    return AssociationResolution(
        original_ct,
        original_id,
        ContentType.objects.get_for_id(current_key.content_type_id),
        current_key.object_id,
        current_obj,
        path,
        used,
        fallback=bool(not used and current_key != original_key),
    )


def get_raw_related(instance, field_name):
    """
    Reads a GenericForeignKey without applying association migration.
    """

    for field in instance._meta.private_fields:
        if field.name == field_name:
            return GenericForeignKey.__get__(field, instance, type(instance))
    raise AttributeError(field_name)


class AssociationAwareGenericForeignKey(GenericForeignKey):
    """
    GenericForeignKey that keeps the stored identity while returning the
    current readable object for associated action roles.
    """

    def __get__(self, instance, cls=None):
        if instance is None:
            return self

        original = GenericForeignKey.__get__(self, instance, cls)
        if original is None:
            return None

        try:
            resolution = resolve_association(
                original, role=self.name, action=instance
            )
        except AssociationError as error:
            remember_error(instance, self.name, error)
            return original

        remember_resolution(instance, self.name, resolution)
        return resolution.obj if resolution.migrated else original


def remember_resolution(instance, field_name, resolution):
    state = instance.__dict__.setdefault('_association_state', {})
    state[field_name] = resolution


def remember_error(instance, field_name, error):
    state = instance.__dict__.setdefault('_association_state', {})
    state[field_name] = error


def get_resolution(instance, field_name):
    getattr(instance, field_name)
    return instance.__dict__.get('_association_state', {}).get(field_name)


def get_error(instance, field_name):
    value = instance.__dict__.get('_association_state', {}).get(field_name)
    if isinstance(value, AssociationError):
        return value
    return None


def _association_target_key(item):
    return item.target_key


def _query_ancestors(value, role):
    """
    Returns stored keys that currently resolve to ``value`` for one role.
    """

    key = _key(value)
    role = _normalise_role(role)
    with _ASSOCIATION_LOCK:
        source_keys = {
            item.source_key for item in _ASSOCIATIONS.values()
        }
    records = []
    for source_key in source_keys:
        candidates = _records_for_source(source_key, role)
        if candidates:
            records.append(_select_edge(candidates))

    reverse = {}
    for item in records:
        reverse.setdefault(_association_target_key(item), []).append(item.source_key)

    found = {key}
    pending = [key]
    while pending:
        current = pending.pop()
        for source_key in reverse.get(current, ()):
            if source_key not in found:
                found.add(source_key)
                pending.append(source_key)

    if len(found) > 1:
        return list(found)

    if _has_records_for_source(key, role):
        return [key]

    if role == 'actor':
        return [key]

    content_type = ContentType.objects.get_for_id(key.content_type_id)
    if not _model_can_use_latest_current(content_type):
        return [key]
    latest_key = _latest_key(content_type)
    if latest_key is None:
        return [key]
    if latest_key != key:
        return [key]
    return [
        AssociationKey(content_type.pk, _normalise_id(pk))
        for pk in content_type.model_class()._default_manager.values_list(
            content_type.model_class()._meta.pk.name, flat=True
        )
    ]


def query_keys(value, role):
    """
    Public helper used by managers to include historical sources for a current
    object.  The returned keys are pairs suitable for GFK query filters.
    """

    keys = _query_ancestors(value, role)
    return [
        (ContentType.objects.get_for_id(item.content_type_id), item.object_id)
        for item in keys
    ]


# Public aliases kept explicit so integrations can use domain language.
merge = associate
link = associate
record_migration = associate
revoke_association = revoke
unlink = revoke
resolve = resolve_association

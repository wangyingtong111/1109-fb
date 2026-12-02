from django.apps import apps
from django.utils.translation import gettext_lazy as _
from django.utils.timezone import now
from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from actstream import settings
from actstream.signals import action
from actstream.registry import check


class FollowUpdateConflict(ValueError):
    """Base error for an ambiguous or stale follow update."""


class DuplicateFollowError(FollowUpdateConflict):
    """More than one stored relationship matches a follow identity."""


class FollowVersionConflict(FollowUpdateConflict):
    """The requested role update was based on an old relationship version."""


def _coerce_bool(value):
    if isinstance(value, str):
        return value.lower() in ('1', 'true', 'yes', 'on')
    return bool(value)


def _normalize_request_id(value):
    if value is None or value == '':
        return None
    return str(value)


def _request_log(instance):
    value = instance.request_log
    return value if isinstance(value, dict) else {}


def _record_request(instance, request_id, actor_only, version,
                    previous_actor_only, changed):
    if request_id is None:
        return
    log = dict(_request_log(instance))
    log[request_id] = {
        'actor_only': bool(actor_only),
        'actor_only_version': version,
        'previous_actor_only': previous_actor_only,
        'changed': bool(changed),
    }
    instance.request_log = log
    instance.last_request_id = request_id


def _set_outcome(instance, outcome, previous_actor_only=None,
                 replayed_actor_only=None, request_id=None):
    instance.outcome = outcome
    instance.created = outcome == 'created'
    instance.updated = outcome == 'updated'
    instance.changed = outcome == 'updated'
    instance.replayed = outcome == 'replayed'
    instance.idempotent_replay = outcome == 'replayed'
    instance.change_previous_actor_only = previous_actor_only
    instance.replayed_actor_only = replayed_actor_only
    instance.receipt = {
        'status': outcome,
        'actor_only': instance.actor_only,
        'actor_only_version': instance.actor_only_version,
        'previous_actor_only': previous_actor_only,
        'request_id': request_id,
    }
    return instance


def _send_follow_action(user, obj, send_action, flag, actor_only,
                        previous_actor_only, version, request_id,
                        created, kwargs):
    if not send_action:
        return

    if not flag:
        verb = _('started following')
    else:
        verb = _('started %s' % flag)

    receipt = {
        'actor_only': bool(actor_only),
        'new_actor_only': bool(actor_only),
        'previous_actor_only': previous_actor_only,
        'old_actor_only': previous_actor_only,
        'actor_only_version': version,
        'follow_change': 'created' if created else 'actor_only',
    }
    if request_id is not None:
        receipt['request_id'] = request_id

    action_kwargs = dict(kwargs)
    action_kwargs.update(receipt)
    action.send(user, verb=verb, target=obj, **action_kwargs)


def follow(user, obj, send_action=True, actor_only=True, flag='',
           request_id=None, expected_actor_only=None,
           expected_version=None, **kwargs):
    """
    Creates a relationship allowing the object's activities to appear in the
    user's stream.

    Returns the ``Follow`` instance.  A call that finds an existing relationship
    updates its ``actor_only`` value in place instead of creating a second row.
    The returned instance exposes ``outcome`` as ``created``, ``updated``,
    ``unchanged`` or ``replayed``.

    If ``send_action`` is ``True`` (the default) then a
    ``<user> started following <object>`` action signal is sent once when a
    relationship is created or its ``actor_only`` value changes.
    Extra keyword arguments are passed to the action.send call.

    If ``actor_only`` is ``True`` (the default) then only actions where the
    object is the actor will appear in the user's activity stream. Set to
    ``False`` to also include actions where this object is the action_object or
    the target.

    If ``flag`` not an empty string then the relationship would marked by this flag.

    ``request_id`` makes retries idempotent.  Reusing a request id after a
    decision was stored returns the current relationship without changing its
    role.  ``expected_actor_only`` and ``expected_version`` implement an
    optimistic check for callers working from an older view.

    Example::

        follow(request.user, group, actor_only=False)
        follow(request.user, group, actor_only=False, flag='liking')
        follow(request.user, group, actor_only=True, flag='liking',
               request_id='scope-42', expected_version=1)
    """
    if request_id is None:
        for key in ('idempotency_key', 'request_key', 'command_id',
                    'client_request_id'):
            if kwargs.get(key) not in (None, ''):
                request_id = kwargs.pop(key)
                break

    if expected_actor_only is None:
        for key in ('old_actor_only', 'previous_actor_only',
                    'expected_previous_actor_only', 'from_actor_only'):
            if key in kwargs:
                expected_actor_only = kwargs.pop(key)
                break

    if expected_version is None:
        for key in ('actor_only_version', 'expected_role_version'):
            if key in kwargs:
                expected_version = kwargs.pop(key)
                break

    request_id = _normalize_request_id(request_id)
    actor_only = _coerce_bool(actor_only)
    if expected_actor_only is not None:
        expected_actor_only = _coerce_bool(expected_actor_only)
    if expected_version is not None:
        try:
            expected_version = int(expected_version)
        except (TypeError, ValueError):
            raise FollowVersionConflict(
                'expected_version must be an integer'
            )

    check(obj)
    follow_model = apps.get_model('actstream', 'follow')
    content_type = ContentType.objects.get_for_model(obj)
    lookup = {
        'user': user,
        'object_id': obj.pk,
        'flag': flag,
        'content_type': content_type,
    }

    with transaction.atomic():
        matches = list(
            follow_model.objects.select_for_update()
            .filter(**lookup)
            .order_by('started', 'pk')
        )

        if len(matches) > 1:
            selected = None
            if request_id is not None:
                candidates = [
                    row for row in matches
                    if request_id in _request_log(row)
                ]
                if len(candidates) == 1:
                    selected = candidates[0]

            if selected is None:
                candidates = ', '.join(
                    'id={} actor_only={} version={}'.format(
                        row.pk, row.actor_only, row.actor_only_version
                    )
                    for row in matches
                )
                raise DuplicateFollowError(
                    'Multiple follow records exist for user={} object={} '
                    'flag={!r}; cleanup is required. Candidates: {}'.format(
                        user.pk, obj.pk, flag, candidates
                    )
                )
            instance = selected
            created = False
        elif matches:
            instance = matches[0]
            created = False
        else:
            initial_log = {}
            if request_id is not None:
                initial_log[request_id] = {
                    'actor_only': actor_only,
                    'actor_only_version': 0,
                    'previous_actor_only': None,
                    'changed': False,
                }
            instance, created = follow_model.objects.get_or_create(
                **lookup,
                defaults={
                    'actor_only': actor_only,
                    'actor_only_version': 0,
                    'request_log': initial_log,
                    'last_request_id': request_id or '',
                }
            )

        if created:
            _send_follow_action(
                user, obj, send_action, flag, instance.actor_only,
                None, instance.actor_only_version, request_id, True, kwargs
            )
            return _set_outcome(
                instance, 'created', request_id=request_id
            )

        log = _request_log(instance)
        if request_id is not None and request_id in log:
            return _set_outcome(
                instance, 'replayed',
                replayed_actor_only=log[request_id].get('actor_only'),
                request_id=request_id
            )

        if expected_version is not None and (
                instance.actor_only_version != expected_version):
            raise FollowVersionConflict(
                'Follow role version changed: expected {}, current {}'.format(
                    expected_version, instance.actor_only_version
                )
            )

        if expected_actor_only is not None and (
                instance.actor_only != expected_actor_only):
            raise FollowVersionConflict(
                'Follow role changed: expected actor_only={!r}, current '
                'actor_only={!r}'.format(
                    expected_actor_only, instance.actor_only
                )
            )

        if instance.actor_only == actor_only:
            if request_id is not None:
                _record_request(
                    instance, request_id, actor_only,
                    instance.actor_only_version,
                    instance.previous_actor_only, False
                )
                instance.save(update_fields=[
                    'request_log', 'last_request_id'
                ])
            return _set_outcome(
                instance, 'unchanged', request_id=request_id
            )

        previous_actor_only = instance.actor_only
        instance.actor_only = actor_only
        instance.actor_only_version += 1
        instance.previous_actor_only = previous_actor_only
        instance.actor_only_changed_at = now()
        update_fields = [
            'actor_only',
            'actor_only_version',
            'previous_actor_only',
            'actor_only_changed_at',
        ]

        if request_id is not None:
            _record_request(
                instance, request_id, actor_only,
                instance.actor_only_version,
                previous_actor_only, True
            )
            update_fields.extend(['request_log', 'last_request_id'])

        instance.save(update_fields=update_fields)
        _send_follow_action(
            user, obj, send_action, flag, instance.actor_only,
            previous_actor_only, instance.actor_only_version,
            request_id, False, kwargs
        )
        return _set_outcome(
            instance, 'updated', previous_actor_only,
            request_id=request_id
        )


def unfollow(user, obj, send_action=False, flag=''):
    """
    Removes a "follow" relationship.

    Set ``send_action`` to ``True`` (``False is default) to also send a
    ``<user> stopped following <object>`` action signal.

    Pass a string value to ``flag`` to determine which type of "follow" relationship you want to remove.

    Example::

        unfollow(request.user, other_user)
        unfollow(request.user, other_user, flag='watching')
    """
    check(obj)
    qs = apps.get_model('actstream', 'follow').objects.filter(
        user=user, object_id=obj.pk,
        content_type=ContentType.objects.get_for_model(obj)
    )

    if flag:
        qs = qs.filter(flag=flag)
    qs.delete()

    if send_action:
        if not flag:
            action.send(user, verb=_('stopped following'), target=obj)
        else:
            action.send(user, verb=_('stopped %s' % flag), target=obj)


def is_following(user, obj, flag=''):
    """
    Checks if a "follow" relationship exists.

    Returns True if exists, False otherwise.

    Pass a string value to ``flag`` to determine which type of "follow" relationship you want to check.

    Example::

        is_following(request.user, group)
        is_following(request.user, group, flag='liking')
    """
    check(obj)

    qs = apps.get_model('actstream', 'follow').objects.filter(
        user=user, object_id=obj.pk,
        content_type=ContentType.objects.get_for_model(obj)
    )

    if flag:
        qs = qs.filter(flag=flag)

    return qs.exists()


def action_handler(verb, **kwargs):
    """
    Handler function to create Action instance upon action signal call.
    """
    kwargs.pop('signal', None)
    actor = kwargs.pop('sender')

    # We must store the untranslated string
    # If verb is an ugettext_lazyed string, fetch the original string
    # _proxy____args is a valid attribute in Django <= 4.2
    if hasattr(verb, '_proxy____args'):
        verb = verb._proxy____args[0]
    # _args is the new attribute in Django >= 5.0
    elif hasattr(verb, '_args'):
        verb = verb._args[0]

    newaction = apps.get_model('actstream', 'action')(
        actor_content_type=ContentType.objects.get_for_model(actor),
        actor_object_id=actor.pk,
        verb=str(verb),
        public=bool(kwargs.pop('public', True)),
        description=kwargs.pop('description', None),
        timestamp=kwargs.pop('timestamp', now())
    )

    for opt in ('target', 'action_object'):
        obj = kwargs.pop(opt, None)
        if obj is not None:
            check(obj)
            setattr(newaction, '%s_object_id' % opt, obj.pk)
            setattr(newaction, '%s_content_type' % opt,
                    ContentType.objects.get_for_model(obj))
    if settings.USE_JSONFIELD and len(kwargs):
        newaction.data = kwargs
    newaction.save(force_insert=True)
    return newaction

from django.apps import apps
from django.utils.translation import gettext_lazy as _
from django.utils.timezone import now
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError, transaction

from actstream import settings
from actstream.exceptions import IdempotencyConflict
from actstream.signals import action
from actstream.registry import check


def follow(user, obj, send_action=True, actor_only=True, flag='', **kwargs):
    """
    Creates a relationship allowing the object's activities to appear in the
    user's stream.

    Returns the created ``Follow`` instance.

    If ``send_action`` is ``True`` (the default) then a
    ``<user> started following <object>`` action signal is sent.
    Extra keyword arguments are passed to the action.send call.

    If ``actor_only`` is ``True`` (the default) then only actions where the
    object is the actor will appear in the user's activity stream. Set to
    ``False`` to also include actions where this object is the action_object or
    the target.

    If ``flag`` not an empty string then the relationship would marked by this flag.

    Example::

        follow(request.user, group, actor_only=False)
        follow(request.user, group, actor_only=False, flag='liking')
    """
    check(obj)
    instance, created = apps.get_model('actstream', 'follow').objects.get_or_create(
        user=user, object_id=obj.pk, flag=flag,
        content_type=ContentType.objects.get_for_model(obj),
        actor_only=actor_only
    )
    if send_action and created:
        if not flag:
            action.send(user, verb=_('started following'), target=obj, **kwargs)
        else:
            action.send(user, verb=_('started %s' % flag), target=obj, **kwargs)
    return instance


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

    Pass ``idempotency_source`` and ``idempotency_key`` (both together) to
    register the command idempotently: re-sending the same command from the
    same source returns the originally created action untouched, while a
    different source may use the same key for its own action. Re-using a
    source/key pair with a different verb, actor, target or action_object
    raises :class:`actstream.exceptions.IdempotencyConflict`. Without these
    arguments every call creates a new action, as before.
    """
    kwargs.pop('signal', None)
    actor = kwargs.pop('sender')
    idempotency_source = kwargs.pop('idempotency_source', None)
    idempotency_key = kwargs.pop('idempotency_key', None)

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
    if idempotency_source is None and idempotency_key is None:
        newaction.save(force_insert=True)
        return newaction
    if idempotency_source is None or idempotency_key is None:
        raise ValueError(
            'idempotency_source and idempotency_key must be given together')
    return _register_idempotent(newaction, idempotency_source, idempotency_key)


def _register_idempotent(newaction, source, key):
    """
    Saves ``newaction`` while registering the command under the
    ``source``/``key`` pair, or returns the action recorded by the first
    successful registration of that same command.
    """
    registry = apps.get_model('actstream', 'actionidempotency')
    intent = registry.intent_from_action(newaction)
    existing = registry.objects.filter(
        source=source, key=key).select_related('action').first()
    if existing is not None:
        return _reuse_or_conflict(existing, intent)
    try:
        with transaction.atomic():
            newaction.save(force_insert=True)
            registry.objects.create(
                source=source,
                key=key,
                action=newaction,
                verb=intent['verb'],
                actor_content_type_id=intent['actor'][0],
                actor_object_id=intent['actor'][1],
                target_content_type_id=intent['target'][0],
                target_object_id=intent['target'][1],
                action_object_content_type_id=intent['action_object'][0],
                action_object_object_id=intent['action_object'][1],
            )
    except IntegrityError:
        # A concurrent registration of the same command committed first.
        # The attempt above was rolled back completely, so re-read the
        # committed record instead of exposing a half-written credential.
        existing = registry.objects.filter(
            source=source, key=key).select_related('action').first()
        if existing is None:
            raise
        return _reuse_or_conflict(existing, intent)
    return newaction


def _reuse_or_conflict(record, intent):
    changed = record.intent_differences(intent)
    if changed:
        raise IdempotencyConflict(record, changed)
    return record.action


"""
Subscription lifecycle, time-aware personal stream and notification delivery.

The functions here are deliberately separate from the legacy
:mod:`actstream.actions` follow/unfollow helpers.  The legacy ``Follow``
relationship keeps its original (delete-on-unfollow) semantics, while this
module implements interval-based, bitemporal subscriptions.
"""
from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils.timezone import now

from actstream.registry import check
from actstream.subscription_models import Notification, Subscription


def _content_type(obj):
    return ContentType.objects.get_for_model(obj)


def subscribe(user, obj, started_at=None, actor_only=True, flag='',
              recorded_at=None):
    """
    Open a new effective subscription interval.

    Re-subscribing after an unsubscribe always creates a fresh interval; it
    never reopens or merges an old one, so the un-subscribed gap is preserved
    and never back-filled.  Calling this while an interval is already active
    returns that active interval unchanged.

    ``started_at`` is the business effective time (defaults to now).
    ``recorded_at`` is the system knowledge time (defaults to now) and lets a
    late registration be stamped without pretending it was known earlier.
    """
    check(obj)
    started_at = now() if started_at is None else started_at
    recorded_at = now() if recorded_at is None else recorded_at

    active = Subscription.objects.active().filter(
        user=user,
        content_type=_content_type(obj),
        object_id=obj.pk,
        flag=flag,
    )
    existing = active.order_by('-started_at').first()
    if existing is not None:
        return existing

    return Subscription.objects.create(
        user=user,
        content_type=_content_type(obj),
        object_id=obj.pk,
        actor_only=actor_only,
        flag=flag,
        started_at=started_at,
        recorded_at=recorded_at,
    )


def unsubscribe(user, obj, ended_at=None, flag='', recorded_at=None):
    """
    Close the currently active subscription interval without deleting history.

    ``ended_at`` is the business time the relationship stops being effective
    (defaults to now).  Closing an already-ended subscription is a no-op and
    returns ``None``.
    """
    check(obj)
    ended_at = now() if ended_at is None else ended_at
    recorded_at = now() if recorded_at is None else recorded_at

    active = Subscription.objects.active().filter(
        user=user,
        content_type=_content_type(obj),
        object_id=obj.pk,
        flag=flag,
    ).order_by('-started_at')

    subscription = active.first()
    if subscription is None:
        return None

    subscription.ended_at = ended_at
    subscription.superseded_at = recorded_at
    subscription.save(update_fields=['ended_at', 'superseded_at'])
    return subscription


def change_start(subscription, new_started_at, recorded_at=None):
    """
    Move the effective start of a still-open subscription.

    Only future matching is affected.  Notifications already delivered keep
    their own immutable ``sources`` snapshots, so confirmed attribution is
    never rewritten.
    """
    recorded_at = now() if recorded_at is None else recorded_at
    subscription.started_at = new_started_at
    subscription.superseded_at = recorded_at
    subscription.save(update_fields=['started_at', 'superseded_at'])
    return subscription


def subscriptions_effective(user, moment, flag=None, as_of=None):
    """
    Subscriptions in effect at business time ``moment``.

    When ``as_of`` is given, only rows the system already knew about by that
    system time are considered, reconstructing a past point in time.
    """
    qs = Subscription.objects.covering(moment).filter(user=user)
    if as_of is not None:
        qs = qs.as_of(as_of)
    if flag:
        qs = qs.filter(flag=flag)
    return qs


def _subscription_match_query(subscriptions):
    """Build the OR-combined Action query implied by subscription intervals."""
    query = Q()
    for content_type_id in (
        subscriptions.values_list('content_type_id', flat=True).distinct()
    ):
        scoped = subscriptions.filter(content_type_id=content_type_id)
        object_ids = [str(pk) for pk in
                      scoped.values_list('object_id', flat=True)]
        query |= Q(actor_content_type_id=content_type_id,
                   actor_object_id__in=object_ids)

        broad = scoped.filter(actor_only=False)
        broad_ids = [str(pk) for pk in
                     broad.values_list('object_id', flat=True)]
        if broad_ids:
            query |= Q(target_content_type_id=content_type_id,
                       target_object_id__in=broad_ids)
            query |= Q(action_object_content_type_id=content_type_id,
                       action_object_object_id__in=broad_ids)
    return query


def personal_stream(user, moment=None, flag=None, as_of=None):
    """
    Actions that belong to the user's personal feed.

    An action qualifies only when, at its own business time
    (``Action.timestamp``), at least one of the user's subscriptions was
    effective.  Because matching uses the action timestamp -- not the current
    clock -- a late-registered action is still classified by when it actually
    happened.

    Pass ``moment`` to evaluate every action against the subscriptions as they
    stood at one business instant, and ``as_of`` to additionally reconstruct
    what the system knew at a past system time.
    """
    Action = apps.get_model('actstream', 'action')
    qs = Action.objects.public()
    if not user:
        return qs.none()

    if moment is None:
        return _stream_over_intervals(user, qs, flag=flag, as_of=as_of)

    subscriptions = subscriptions_effective(
        user, moment, flag=flag, as_of=as_of)
    if not subscriptions.exists():
        return qs.none()
    return qs.filter(_subscription_match_query(subscriptions))


def _stream_over_intervals(user, qs, flag=None, as_of=None):
    """
    Qualify each action against the interval covering that action's timestamp.

    Implemented in SQL by replaying every subscription interval: an action
    matches when it targets a subscribed object AND its timestamp falls inside
    that subscription's half-open [started_at, ended_at) window.
    """
    subscriptions = Subscription.objects.filter(user=user)
    if as_of is not None:
        subscriptions = subscriptions.as_of(as_of)
    if flag:
        subscriptions = subscriptions.filter(flag=flag)

    query = Q()
    matched_any = False
    for subscription in subscriptions:
        window = Q(timestamp__gte=subscription.started_at)
        if subscription.ended_at is not None:
            window &= Q(timestamp__lt=subscription.ended_at)

        object_id = str(subscription.object_id)
        actor_match = Q(
            actor_content_type_id=subscription.content_type_id,
            actor_object_id=object_id,
        )
        query |= (actor_match & window)
        matched_any = True

        if not subscription.actor_only:
            query |= (
                Q(target_content_type_id=subscription.content_type_id,
                  target_object_id=object_id) & window
            )
            query |= (
                Q(action_object_content_type_id=subscription.content_type_id,
                  action_object_object_id=object_id) & window
            )

    if not matched_any:
        return qs.none()
    return qs.filter(query)


def full_history_stream(user):
    """
    Read-only view of every action on objects the user has ever subscribed to.

    This intentionally ignores effective intervals, so old material remains
    browsable.  It never writes or mutates any subscription relationship.
    """
    Action = apps.get_model('actstream', 'action')
    qs = Action.objects.public()
    if not user:
        return qs.none()

    targets = Subscription.objects.filter(user=user)
    query = Q()
    matched_any = False
    for content_type_id in (
        targets.values_list('content_type_id', flat=True).distinct()
    ):
        object_ids = list(
            str(pk) for pk in
            targets.filter(content_type_id=content_type_id)
            .values_list('object_id', flat=True).distinct()
        )
        query |= Q(actor_content_type_id=content_type_id,
                   actor_object_id__in=object_ids)
        query |= Q(target_content_type_id=content_type_id,
                   target_object_id__in=object_ids)
        query |= Q(action_object_content_type_id=content_type_id,
                   action_object_object_id__in=object_ids)
        matched_any = True

    if not matched_any:
        return qs.none()
    return qs.filter(query).distinct()


def _source_snapshot(subscription):
    return {
        'subscription_id': str(subscription.pk),
        'content_type_id': str(subscription.content_type_id),
        'object_id': subscription.object_id,
        'flag': subscription.flag,
        'actor_only': subscription.actor_only,
        'started_at': subscription.started_at.isoformat(),
        'ended_at': (subscription.ended_at.isoformat()
                     if subscription.ended_at else None),
        'recorded_at': subscription.recorded_at.isoformat(),
    }


def _matching_subscriptions(user, action, as_of=None):
    """All currently-effective subscriptions that qualify ``action``."""
    moment = action.timestamp
    subscriptions = subscriptions_effective(user, moment, as_of=as_of)
    matches = []
    for subscription in subscriptions:
        ctype_id = subscription.content_type_id
        obj_id = str(subscription.object_id)
        is_actor = (action.actor_content_type_id == ctype_id
                    and str(action.actor_object_id) == obj_id)
        is_target = (action.target_content_type_id == ctype_id
                     and action.target_object_id is not None
                     and str(action.target_object_id) == obj_id)
        is_action_object = (
            action.action_object_content_type_id == ctype_id
            and action.action_object_object_id is not None
            and str(action.action_object_object_id) == obj_id)
        if is_actor or (not subscription.actor_only
                        and (is_target or is_action_object)):
            matches.append(subscription)
    return matches


def deliver(user, action, delivered_at=None, as_of=None):
    """
    Record an immutable notification if ``action`` currently qualifies.

    Returns the :class:`Notification` (existing or newly created) or ``None``
    when no subscription matches.  Overlapping subscriptions still produce a
    single receipt thanks to the (user, action) uniqueness, while every
    matching interval and its effective range is stored in ``sources``.
    """
    delivered_at = now() if delivered_at is None else delivered_at
    matches = _matching_subscriptions(user, action, as_of=as_of)
    if not matches:
        return None

    sources = [_source_snapshot(sub) for sub in matches]
    try:
        with transaction.atomic():
            return Notification.objects.create(
                user=user,
                action=action,
                action_timestamp=action.timestamp,
                delivered_at=delivered_at,
                sources=sources,
            )
    except IntegrityError:
        # Already delivered once: keep the original immutable receipt.
        return Notification.objects.get(user=user, action=action)


def deliver_pending(user, as_of=None):
    """
    Deliver notifications for every qualifying action not yet receipted.

    Late-registered actions are included and classified by their business
    timestamp, so delayed bookkeeping still lands in the correct interval.
    """
    delivered_ids = Notification.objects.filter(user=user).values_list(
        'action_id', flat=True)
    candidates = personal_stream(user, as_of=as_of).exclude(
        pk__in=list(delivered_ids))
    return [notification for notification in
            (deliver(user, action, as_of=as_of) for action in candidates)
            if notification is not None]

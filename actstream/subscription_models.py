
"""
Bitemporal subscription and immutable notification receipt models.

Two independent time axes are kept on purpose:

* ``started_at`` / ``ended_at`` describe the *valid time*: the business
  interval during which a subscription is in effect.  This is the axis used
  to decide whether an :class:`~actstream.models.Action` belongs to a user's
  personal stream.
* ``recorded_at`` / ``superseded_at`` describe the *transaction time*: when
  the relationship became known to the system and when that knowledge was
  changed.  Rewriting ``started_at`` later never touches already recorded
  rows, so an as-of reconstruction always reproduces what was known then.

A :class:`Notification` is an immutable receipt.  Once written it is never
updated, so a reviewer can always explain why a message was delivered, even
after the subscription settings have since changed.
"""
from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.utils.timezone import now


class SubscriptionQuerySet(models.QuerySet):
    def active(self, moment=None):
        """Subscriptions whose valid interval covers ``moment`` (default now)."""
        moment = now() if moment is None else moment
        return self.filter(started_at__lte=moment).filter(
            models.Q(ended_at__isnull=True) | models.Q(ended_at__gt=moment)
        )

    def covering(self, moment):
        """Subscriptions that were in effect at the business time ``moment``."""
        return self.filter(started_at__lte=moment).filter(
            models.Q(ended_at__isnull=True) | models.Q(ended_at__gt=moment)
        )

    def as_of(self, moment):
        """
        Rows that were *recorded as known* at the system time ``moment``.

        Transaction time is append-only: a row is visible once recorded and
        hidden once superseded.  This reconstructs the exact set of
        subscriptions the system would have answered with at ``moment``.
        """
        return self.filter(recorded_at__lte=moment).filter(
            models.Q(superseded_at__isnull=True)
            | models.Q(superseded_at__gt=moment)
        )

    def for_object(self, instance):
        return self.filter(
            content_type=ContentType.objects.get_for_model(instance),
            object_id=instance.pk,
        )


class Subscription(models.Model):
    """
    A single, append-only effective interval of a user following an object.

    Unfollowing closes the interval (``ended_at`` is set) instead of deleting
    the row, and following again opens a brand new interval.  The gap in
    between is therefore never back-filled.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, db_index=True,
        related_name='subscriptions',
    )
    content_type = models.ForeignKey(
        ContentType, on_delete=models.CASCADE, db_index=True,
    )
    object_id = models.CharField(max_length=255, db_index=True)
    follow_object = GenericForeignKey()

    actor_only = models.BooleanField(
        'Only follow actions where the object is the actor.',
        default=True,
    )
    flag = models.CharField(max_length=255, blank=True, db_index=True, default='')

    # Valid time (business axis): half-open interval [started_at, ended_at).
    started_at = models.DateTimeField(db_index=True)
    ended_at = models.DateTimeField(null=True, blank=True, db_index=True)

    # Transaction time (system axis): append-only bookkeeping.
    recorded_at = models.DateTimeField(default=now, db_index=True)
    superseded_at = models.DateTimeField(null=True, blank=True, db_index=True)

    objects = SubscriptionQuerySet.as_manager()

    class Meta:
        ordering = ('-started_at',)
        indexes = [
            models.Index(
                fields=('user', 'content_type', 'object_id', 'flag'),
                name='actstream_sub_target_idx',
            ),
        ]

    def __str__(self):
        state = 'active' if self.is_active() else 'ended'
        return '{} -> {} : {} [{}]'.format(
            self.user, self.follow_object, self.flag or 'follow', state)

    def is_active(self, moment=None):
        """Whether the valid interval covers ``moment`` (default now)."""
        moment = now() if moment is None else moment
        if self.started_at > moment:
            return False
        return self.ended_at is None or self.ended_at > moment

    def covers(self, moment):
        """Whether the business-valid interval contains ``moment``."""
        return self.started_at <= moment and (
            self.ended_at is None or self.ended_at > moment)


class NotificationQuerySet(models.QuerySet):
    def for_user(self, user):
        return self.filter(user=user)

    def as_of(self, moment):
        """Receipts that had already been written at system time ``moment``."""
        return self.filter(delivered_at__lte=moment)


class Notification(models.Model):
    """
    Immutable delivery receipt for one (user, action) pair.

    ``sources`` snapshots every subscription interval that legitimately
    matched the action at delivery time, so a reviewer can see *each*
    subscription's then-effective range.  When two subscriptions overlap and
    both match, a single notification is still created (the (user, action)
    uniqueness guarantees one delivery) while both ranges are recorded.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, db_index=True,
        related_name='notifications',
    )
    action = models.ForeignKey(
        'actstream.Action', on_delete=models.CASCADE, db_index=True,
        related_name='notifications',
    )

    # The business time the matched action actually happened (Action.timestamp),
    # captured here so the receipt stays self-explanatory.
    action_timestamp = models.DateTimeField(db_index=True)
    delivered_at = models.DateTimeField(default=now, db_index=True)

    sources = models.JSONField(default=list, blank=True)

    objects = NotificationQuerySet.as_manager()

    class Meta:
        ordering = ('-action_timestamp',)
        constraints = [
            models.UniqueConstraint(
                fields=('user', 'action'),
                name='actstream_notification_user_action_uniq',
            ),
        ]

    def __str__(self):
        return 'Notification(user={}, action={})'.format(
            self.user_id, self.action_id)

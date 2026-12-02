from __future__ import unicode_literals

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.db import models
from django.utils.translation import gettext as _
from django.utils.timesince import timesince as djtimesince
from django.contrib.contenttypes.models import ContentType
from django.urls import reverse
from django.utils.timezone import now

from actstream import settings as actstream_settings
from actstream.managers import FollowManager


class ActionBatch(models.Model):
    """
    A business-facing summary that groups several :class:`Action` rows which
    share the same *business* batch.

    Membership is never derived from wall-clock proximity. Two requests that
    happen to land in the same minute are kept apart unless they carry the same
    ``batch_key``. Each action keeps its own identity and original query, the
    batch only adds the business reading on top of it.
    """

    #: Late actions are merged into the existing ordering of the batch.
    MERGE = 'merge'
    #: Late actions are appended as traceable supplement entries.
    SUPPLEMENT = 'supplement'
    LATE_POLICY_CHOICES = (
        (MERGE, 'Merge at the real business position'),
        (SUPPLEMENT, 'Append as a supplement'),
    )

    batch_key = models.CharField(max_length=255, unique=True, db_index=True)
    title = models.CharField(max_length=255, blank=True, default='')
    #: Business reason explaining why the grouped actions form one round.
    cause = models.CharField(max_length=255, blank=True, default='')
    #: Explicit, documented strategy applied when late actions arrive.
    late_policy = models.CharField(
        max_length=32, choices=LATE_POLICY_CHOICES, default=MERGE, db_index=True
    )
    public = models.BooleanField(default=True, db_index=True)
    created = models.DateTimeField(default=now, db_index=True)

    objects = models.Manager()

    class Meta:
        ordering = ('-created', '-id')

    def __str__(self):
        return self.title or self.batch_key

    def ordered_memberships(self):
        """
        Memberships in the deterministic business order.

        Ordering relies on explicit business markers only. Ties are broken by
        the action primary key so the result never depends on which row the
        database happened to read first.
        """
        return self.memberships.select_related(
            'action', 'action__actor_content_type',
            'action__target_content_type',
            'action__action_object_content_type'
        ).order_by('business_order', 'action_id')

    def ordered_actions(self):
        """The underlying actions, preserving every action's original row."""
        action_ids = self.ordered_memberships().values_list('action_id', flat=True)
        actions = Action.objects.in_bulk(action_ids)
        return [actions[action_id] for action_id in action_ids]

    def material_numbers(self):
        """Distinct material numbers actually affected by this batch."""
        numbers = self.memberships.exclude(
            material_number=''
        ).values_list('material_number', flat=True)
        return list(dict.fromkeys(numbers))


class BatchMembership(models.Model):
    """
    Membership of one :class:`Action` inside one :class:`ActionBatch`.

    Stores the formal attribution independently of arrival time. A late action
    keeps its original ``Action.timestamp`` and its real business position while
    the membership records that it arrived late and where it was inserted.
    """

    #: Arrived with the original batch and merged in normal ordering.
    ORIGINAL = 'original'
    #: Arrived late and merged at the real business position.
    LATE_MERGED = 'late_merged'
    #: Arrived late and appended as a supplement entry.
    LATE_SUPPLEMENT = 'late_supplement'
    KIND_CHOICES = (
        (ORIGINAL, 'Original member'),
        (LATE_MERGED, 'Late, merged at business position'),
        (LATE_SUPPLEMENT, 'Late supplement entry'),
    )

    batch = models.ForeignKey(
        ActionBatch, related_name='memberships', on_delete=models.CASCADE
    )
    action = models.OneToOneField(
        'Action', related_name='batch_membership', on_delete=models.CASCADE
    )
    #: Business role of the action within the round (e.g. marker vs confirm).
    role = models.CharField(max_length=255, blank=True, default='', db_index=True)
    #: Explicit business ordering marker, never derived from read order.
    business_order = models.PositiveIntegerField(default=0, db_index=True)
    material_number = models.CharField(
        max_length=255, blank=True, default='', db_index=True
    )
    kind = models.CharField(
        max_length=32, choices=KIND_CHOICES, default=ORIGINAL, db_index=True
    )
    is_late = models.BooleanField(default=False, db_index=True)
    received = models.DateTimeField(default=now, db_index=True)

    objects = models.Manager()

    class Meta:
        ordering = ('business_order', 'action_id')

    def __str__(self):
        return '{} / {}'.format(self.batch_id, self.action_id)


class BatchReceipt(models.Model):
    """
    Immutable snapshot of a batch at the moment an archive receipt was issued.

    The snapshot freezes both the member list and the issuance-time ordering.
    Actions that arrive later never rewrite an existing receipt; they update the
    live :class:`ActionBatch` instead and remain separately traceable.
    """

    batch = models.ForeignKey(
        ActionBatch, related_name='receipts', on_delete=models.CASCADE
    )
    issued = models.DateTimeField(default=now, db_index=True)
    material_numbers = models.JSONField(default=list, blank=True)
    #: Frozen members as [{action_id, role, business_order, material_number}].
    snapshot = models.JSONField(default=list, blank=True)

    objects = models.Manager()

    class Meta:
        ordering = ('-issued', '-id')

    def __str__(self):
        return 'receipt {} for {}'.format(self.pk, self.batch_id)

    def snapshot_action_ids(self):
        return [member['action_id'] for member in self.snapshot]


class Follow(models.Model):
    """
    Lets a user follow the activities of any specific actor
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, db_index=True
    )

    content_type = models.ForeignKey(
        ContentType, on_delete=models.CASCADE, db_index=True
    )
    object_id = models.CharField(max_length=255, db_index=True)
    follow_object = GenericForeignKey()
    actor_only = models.BooleanField(
        "Only follow actions where "
        "the object is the target.",
        default=True
    )
    flag = models.CharField(max_length=255, blank=True, db_index=True, default='')
    started = models.DateTimeField(default=now, db_index=True)
    objects = FollowManager()

    class Meta:
        unique_together = ('user', 'content_type', 'object_id', 'flag')

    def __str__(self):
        return '{} -> {} : {}'.format(self.user, self.follow_object, self.flag)


class Action(models.Model):
    """
    Action model describing the actor acting out a verb (on an optional
    target).
    Nomenclature based on http://activitystrea.ms/specs/atom/1.0/

    Generalized Format::

        <actor> <verb> <time>
        <actor> <verb> <target> <time>
        <actor> <verb> <action_object> <target> <time>

    Examples::

        <justquick> <reached level 60> <1 minute ago>
        <brosner> <commented on> <pinax/pinax> <2 hours ago>
        <washingtontimes> <started follow> <justquick> <8 minutes ago>
        <mitsuhiko> <closed> <issue 70> on <mitsuhiko/flask> <about 2 hours ago>

    Unicode Representation::

        justquick reached level 60 1 minute ago
        mitsuhiko closed issue 70 on mitsuhiko/flask 3 hours ago

    HTML Representation::

        <a href="http://oebfare.com/">brosner</a> commented on <a href="http://github.com/pinax/pinax">pinax/pinax</a> 2 hours ago

    """
    actor_content_type = models.ForeignKey(
        ContentType, related_name='actor',
        on_delete=models.CASCADE, db_index=True
    )
    actor_object_id = models.CharField(max_length=255, db_index=True)
    actor = GenericForeignKey('actor_content_type', 'actor_object_id')

    verb = models.CharField(max_length=255, db_index=True)
    description = models.TextField(blank=True, null=True)

    target_content_type = models.ForeignKey(
        ContentType, blank=True, null=True,
        related_name='target',
        on_delete=models.CASCADE, db_index=True
    )
    target_object_id = models.CharField(
        max_length=255, blank=True, null=True, db_index=True
    )
    target = GenericForeignKey(
        'target_content_type',
        'target_object_id'
    )

    action_object_content_type = models.ForeignKey(
        ContentType, blank=True, null=True,
        related_name='action_object',
        on_delete=models.CASCADE, db_index=True
    )
    action_object_object_id = models.CharField(
        max_length=255, blank=True, null=True, db_index=True
    )
    action_object = GenericForeignKey(
        'action_object_content_type',
        'action_object_object_id'
    )

    timestamp = models.DateTimeField(default=now, db_index=True)

    public = models.BooleanField(default=True, db_index=True)

    objects = actstream_settings.get_action_manager()

    class Meta:
        ordering = ('-timestamp',)

    def __str__(self):
        ctx = {
            'actor': self.actor,
            'verb': self.verb,
            'action_object': self.action_object,
            'target': self.target,
            'timesince': self.timesince()
        }
        if self.target:
            if self.action_object:
                return _('%(actor)s %(verb)s %(action_object)s on %(target)s %(timesince)s ago') % ctx
            return _('%(actor)s %(verb)s %(target)s %(timesince)s ago') % ctx
        if self.action_object:
            return _('%(actor)s %(verb)s %(action_object)s %(timesince)s ago') % ctx
        return _('%(actor)s %(verb)s %(timesince)s ago') % ctx

    def actor_url(self):
        """
        Returns the URL to the ``actstream_actor`` view for the current actor.
        """
        return reverse('actstream_actor', None,
                       (self.actor_content_type.pk, self.actor_object_id))

    def target_url(self):
        """
        Returns the URL to the ``actstream_actor`` view for the current target.
        """
        return reverse('actstream_actor', None,
                       (self.target_content_type.pk, self.target_object_id))

    def action_object_url(self):
        """
        Returns the URL to the ``actstream_action_object`` view for the current action object
        """
        return reverse('actstream_actor', None, (
            self.action_object_content_type.pk, self.action_object_object_id))

    def timesince(self, now=None):
        """
        Shortcut for the ``django.utils.timesince.timesince`` function of the
        current timestamp.
        """
        return djtimesince(self.timestamp, now).encode('utf8').replace(b'\xc2\xa0', b' ').decode('utf8')

    def get_absolute_url(self):
        return reverse(
            'actstream_detail', args=[self.pk])


# convenient accessors
actor_stream = Action.objects.actor
action_object_stream = Action.objects.action_object
target_stream = Action.objects.target
user_stream = Action.objects.user
model_stream = Action.objects.model_actions
any_stream = Action.objects.any
followers = Follow.objects.followers
following = Follow.objects.following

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
from actstream.associations import (
    AssociationAwareGenericForeignKey,
    get_error,
    get_raw_related,
    get_resolution,
)
from actstream.managers import FollowManager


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
    actor = AssociationAwareGenericForeignKey(
        'actor_content_type', 'actor_object_id'
    )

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
    target = AssociationAwareGenericForeignKey(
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
    action_object = AssociationAwareGenericForeignKey(
        'action_object_content_type',
        'action_object_object_id'
    )

    timestamp = models.DateTimeField(default=now, db_index=True)

    public = models.BooleanField(default=True, db_index=True)

    objects = actstream_settings.get_action_manager()

    class Meta:
        ordering = ('-timestamp',)

    @property
    def original_actor(self):
        """The actor identity stored when the action happened."""

        return get_raw_related(self, 'actor')

    @property
    def original_target(self):
        """The target identity stored when the action happened."""

        return get_raw_related(self, 'target')

    @property
    def original_action_object(self):
        """The action-object identity stored when the action happened."""

        return get_raw_related(self, 'action_object')

    @property
    def association_errors(self):
        """
        Diagnostics for this action's role reads.

        Only the affected role is present; unrelated actions are unaffected.
        """

        errors = {}
        for role in ('actor', 'target', 'action_object'):
            getattr(self, role)
            error = get_error(self, role)
            if error is not None:
                errors[role] = error
        return errors

    def association_diagnostic(self, role=None):
        if role is None:
            errors = self.association_errors
            if not errors:
                return None
            return '; '.join(
                '{}: {}'.format(name, error)
                for name, error in sorted(errors.items())
            )
        getattr(self, role)
        error = get_error(self, role)
        return str(error) if error is not None else None

    def association_resolution(self, role):
        return get_resolution(self, role)

    def __str__(self):
        ctx = {
            'actor': self.original_actor,
            'verb': self.verb,
            'action_object': self.original_action_object,
            'target': self.original_target,
            'timesince': self.timesince()
        }
        if self.original_target:
            if self.original_action_object:
                return _('%(actor)s %(verb)s %(action_object)s on %(target)s %(timesince)s ago') % ctx
            return _('%(actor)s %(verb)s %(target)s %(timesince)s ago') % ctx
        if self.original_action_object:
            return _('%(actor)s %(verb)s %(action_object)s %(timesince)s ago') % ctx
        return _('%(actor)s %(verb)s %(timesince)s ago') % ctx

    def _related_url(self, role):
        obj = getattr(self, role)
        content_type = getattr(self, '%s_content_type' % role)
        object_id = getattr(self, '%s_object_id' % role)
        if obj is not None:
            content_type = ContentType.objects.get_for_model(obj)
            object_id = obj.pk
        if content_type is None:
            return None
        return reverse('actstream_actor', None, (content_type.pk, object_id))

    def _related_permalink(self, role):
        obj = getattr(self, role)
        if obj is not None and hasattr(obj, 'get_absolute_url'):
            return obj.get_absolute_url()
        return self._related_url(role)

    def actor_url(self):
        """
        Returns the URL to the ``actstream_actor`` view for the current actor.
        """
        return self._related_url('actor')

    def target_url(self):
        """
        Returns the URL to the ``actstream_actor`` view for the current target.
        """
        return self._related_url('target')

    def action_object_url(self):
        """
        Returns the URL to the ``actstream_action_object`` view for the current action object
        """
        return self._related_url('action_object')

    def actor_permalink(self):
        return self._related_permalink('actor')

    def target_permalink(self):
        return self._related_permalink('target')

    def action_object_permalink(self):
        return self._related_permalink('action_object')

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

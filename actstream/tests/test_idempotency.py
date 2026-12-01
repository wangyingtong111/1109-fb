from datetime import datetime

from django.contrib.auth.models import Group
from django.contrib.sites.models import Site
from django.db import transaction

from actstream.exceptions import IdempotencyConflict
from actstream.models import Action, ActionIdempotency
from actstream.signals import action
from actstream.tests.base import ActivityBaseTestCase


class IdempotencyTestCase(ActivityBaseTestCase):
    actstream_models = ('auth.Group', 'sites.Site')

    def setUp(self):
        super(IdempotencyTestCase, self).setUp()
        self.user = self.User.objects.create_user('user')
        self.group = Group.objects.create(name='CoolGroup')
        self.other_group = Group.objects.create(name='NiceGroup')

    def send(self, **kwargs):
        kwargs.setdefault('verb', 'reviewed')
        return action.send(self.user, **kwargs)[0][1]

    def send_command(self, source='import', key='K1', **kwargs):
        return self.send(idempotency_source=source,
                         idempotency_key=key, **kwargs)

    def test_same_key_from_two_sources_creates_two_actions(self):
        first = self.send_command(source='import', target=self.group)
        second = self.send_command(source='review', target=self.group)
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(Action.objects.count(), 2)
        self.assertEqual(Action.objects.actor(self.user).count(), 2)
        self.assertEqual(
            ActionIdempotency.objects.get(source='import', key='K1').action,
            first)
        self.assertEqual(
            ActionIdempotency.objects.get(source='review', key='K1').action,
            second)

    def test_resend_returns_original_action_untouched(self):
        first = self.send_command(target=self.group,
                                  timestamp=datetime(2000, 1, 1),
                                  note='first')
        again = self.send_command(target=self.group,
                                  timestamp=datetime(2020, 1, 1),
                                  note='resent')
        self.assertEqual(first.pk, again.pk)
        self.assertEqual(Action.objects.count(), 1)
        again.refresh_from_db()
        self.assertEqual(again.timestamp, datetime(2000, 1, 1))
        self.assertEqual(again.data, {'note': 'first'})

    def test_same_key_with_changed_target_conflicts(self):
        self.send_command(target=self.group)
        with self.assertRaises(IdempotencyConflict) as caught:
            self.send_command(target=self.other_group)
        self.assertIn('target', caught.exception.changed)
        self.assertEqual(Action.objects.count(), 1)

    def test_same_literal_id_of_other_model_type_conflicts(self):
        site, __ = Site.objects.get_or_create(
            pk=self.group.pk,
            defaults={'domain': 'example.com', 'name': 'example.com'})
        self.send_command(target=self.group)
        with self.assertRaises(IdempotencyConflict) as caught:
            self.send_command(target=site)
        self.assertIn('target', caught.exception.changed)
        self.assertEqual(Action.objects.count(), 1)

    def test_changed_actor_verb_and_role_conflict(self):
        other_user = self.User.objects.create_user('other')
        self.send_command(target=self.group)
        with self.assertRaises(IdempotencyConflict) as caught:
            self.send_command(verb='approved', target=self.group)
        self.assertIn('verb', caught.exception.changed)
        with self.assertRaises(IdempotencyConflict) as caught:
            action.send(other_user, verb='reviewed', target=self.group,
                        idempotency_source='import', idempotency_key='K1')
        self.assertIn('actor', caught.exception.changed)
        with self.assertRaises(IdempotencyConflict) as caught:
            self.send_command(action_object=self.group)
        changed = caught.exception.changed
        self.assertIn('target', changed)
        self.assertIn('action_object', changed)
        self.assertEqual(Action.objects.count(), 1)

    def test_conflict_reports_original_record(self):
        first = self.send_command(target=self.group)
        with self.assertRaises(IdempotencyConflict) as caught:
            self.send_command(target=self.other_group)
        record = caught.exception.record
        self.assertEqual(record.action, first)
        self.assertEqual(record.source, 'import')
        self.assertEqual(record.key, 'K1')

    def test_rollback_allows_reregistration_with_same_command(self):
        try:
            with transaction.atomic():
                self.send_command(target=self.group)
                raise RuntimeError('batch failed')
        except RuntimeError:
            pass
        self.assertEqual(Action.objects.count(), 0)
        self.assertEqual(ActionIdempotency.objects.count(), 0)
        result = self.send_command(target=self.group)
        self.assertEqual(Action.objects.count(), 1)
        self.assertEqual(Action.objects.get(), result)

    def test_batch_results_reconcile_within_batch(self):
        first = self.send_command(key='K1', target=self.group)
        second = self.send_command(key='K2', target=self.other_group)
        retry = self.send_command(key='K1', target=self.group)
        self.assertEqual(retry.pk, first.pk)
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(Action.objects.count(), 2)

    def test_rename_after_commit_still_returns_original(self):
        first = self.send_command(target=self.group)
        self.group.name = 'RenamedGroup'
        self.group.save()
        again = self.send_command(target=self.group)
        self.assertEqual(first.pk, again.pk)
        self.assertEqual(Action.objects.count(), 1)

    def test_without_command_key_every_call_registers(self):
        self.send(target=self.group)
        self.send(target=self.group)
        self.assertEqual(Action.objects.count(), 2)
        self.assertEqual(ActionIdempotency.objects.count(), 0)

    def test_partial_idempotency_arguments_rejected(self):
        with self.assertRaises(ValueError):
            self.send(idempotency_key='K1', target=self.group)
        with self.assertRaises(ValueError):
            self.send(idempotency_source='import', target=self.group)
        self.assertEqual(Action.objects.count(), 0)

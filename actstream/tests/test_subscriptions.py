
from datetime import datetime

from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.urls import reverse

from actstream.actions import action_handler  # noqa: F401  (ensure signal wired)
from actstream.models import Action, Notification, Subscription
from actstream.signals import action
from actstream import subscriptions
from actstream.tests.base import ActivityBaseTestCase


def dt(month, day=15, hour=12):
    return datetime(2026, month, day, hour, 0, 0)


class SubscriptionBaseTestCase(ActivityBaseTestCase):
    actstream_models = ('auth.Group',)

    def setUp(self):
        super().setUp()
        self.group_ct = ContentType.objects.get_for_model(Group)
        self.zone_a = Group.objects.create(name='Zone A')
        self.zone_b = Group.objects.create(name='Zone B')
        self.viewer = self.User.objects.create_user('viewer')

    def group_update(self, group, when, verb='updated'):
        return action.send(
            group, verb=verb, target=group, timestamp=when,
        )[0][1]


class EffectiveIntervalTests(SubscriptionBaseTestCase):
    def test_repeated_subscribe_is_idempotent_while_active(self):
        first = subscriptions.subscribe(
            self.viewer, self.zone_a, started_at=dt(3))
        again = subscriptions.subscribe(
            self.viewer, self.zone_a, started_at=dt(4))
        self.assertEqual(first.pk, again.pk)
        self.assertEqual(
            Subscription.objects.for_object(self.zone_a).count(), 1)

    def test_unsubscribe_without_active_subscription_is_noop(self):
        result = subscriptions.unsubscribe(self.viewer, self.zone_a)
        self.assertIsNone(result)

    def test_actor_only_false_matches_target_and_action_object(self):
        subscriptions.subscribe(
            self.viewer, self.zone_a, started_at=dt(3), actor_only=False)
        target_event = action.send(
            self.User.objects.create_user('someone'),
            verb='mentioned', target=self.zone_a, timestamp=dt(4),
        )[0][1]
        self.assertIn(
            target_event,
            list(subscriptions.personal_stream(self.viewer)))

    def test_actor_only_true_ignores_target_only_events(self):
        subscriptions.subscribe(
            self.viewer, self.zone_a, started_at=dt(3), actor_only=True)
        other = self.User.objects.create_user('someone_else')
        target_event = action.send(
            other, verb='mentioned', target=self.zone_a,
            timestamp=dt(4))[0][1]
        self.assertNotIn(
            target_event,
            list(subscriptions.personal_stream(self.viewer)))

    def test_personal_feed_includes_only_post_subscription_actions(self):
        # Viewer joins zone A in March, zone B in May.
        subscriptions.subscribe(self.viewer, self.zone_a, started_at=dt(3))
        subscriptions.subscribe(self.viewer, self.zone_b, started_at=dt(5))

        # Both zones have an update in April (before the May subscription).
        a_april = self.group_update(self.zone_a, dt(4))
        b_april = self.group_update(self.zone_b, dt(4))

        personal = list(subscriptions.personal_stream(self.viewer))
        self.assertIn(a_april, personal)
        self.assertNotIn(b_april, personal)

    def test_full_history_keeps_old_material_but_does_not_mutate(self):
        subscriptions.subscribe(self.viewer, self.zone_b, started_at=dt(5))
        b_april = self.group_update(self.zone_b, dt(4))

        before = list(Subscription.objects.values_list(
            'pk', 'started_at', 'ended_at'))
        history = list(subscriptions.full_history_stream(self.viewer))
        after = list(Subscription.objects.values_list(
            'pk', 'started_at', 'ended_at'))

        self.assertIn(b_april, history)
        self.assertEqual(before, after)

    def test_unsubscribe_then_resubscribe_does_not_backfill_gap(self):
        subscriptions.subscribe(self.viewer, self.zone_b, started_at=dt(5))
        subscriptions.unsubscribe(self.viewer, self.zone_b, ended_at=dt(6, 1))
        subscriptions.subscribe(self.viewer, self.zone_b, started_at=dt(7))

        in_gap = self.group_update(self.zone_b, dt(6, 20))
        after = self.group_update(self.zone_b, dt(7, 20))

        personal = list(subscriptions.personal_stream(self.viewer))
        self.assertNotIn(in_gap, personal)
        self.assertIn(after, personal)

        # Both interval rows are retained for audit.
        self.assertEqual(
            Subscription.objects.for_object(self.zone_b).count(), 2)

    def test_interval_is_half_open_so_end_instant_is_excluded(self):
        subscriptions.subscribe(self.viewer, self.zone_a, started_at=dt(3))
        end = dt(6, 1, hour=0)
        subscriptions.unsubscribe(self.viewer, self.zone_a, ended_at=end)

        at_end = action.send(
            self.zone_a, verb='at-end', target=self.zone_a,
            timestamp=end)[0][1]
        just_before = action.send(
            self.zone_a, verb='before-end', target=self.zone_a,
            timestamp=dt(5, 31))[0][1]

        personal = list(subscriptions.personal_stream(self.viewer))
        self.assertIn(just_before, personal)
        self.assertNotIn(at_end, personal)


class NotificationTests(SubscriptionBaseTestCase):
    def test_overlapping_subscriptions_deliver_once_with_both_sources(self):
        first = subscriptions.subscribe(
            self.viewer, self.zone_a, started_at=dt(3), flag='watch')
        second = subscriptions.subscribe(
            self.viewer, self.zone_a, started_at=dt(3, 16), flag='alert')

        event = self.group_update(self.zone_a, dt(4))

        n1 = subscriptions.deliver(self.viewer, event)
        n2 = subscriptions.deliver(self.viewer, event)

        self.assertIsNotNone(n1)
        self.assertEqual(n1.pk, n2.pk)
        self.assertEqual(Notification.objects.count(), 1)
        source_ids = {str(s['subscription_id']) for s in n1.sources}
        self.assertEqual(source_ids, {str(first.pk), str(second.pk)})
        for source in n1.sources:
            self.assertIn('started_at', source)
            self.assertIn('ended_at', source)

    def test_receipt_stays_valid_after_later_setting_change(self):
        sub = subscriptions.subscribe(
            self.viewer, self.zone_a, started_at=dt(3))
        event = self.group_update(self.zone_a, dt(4))
        receipt = subscriptions.deliver(self.viewer, event)
        original_sources = list(receipt.sources)

        # Later the start time is moved earlier.
        subscriptions.change_start(sub, dt(1))
        receipt.refresh_from_db()
        self.assertEqual(receipt.sources, original_sources)
        self.assertEqual(
            receipt.sources[0]['started_at'], dt(3).isoformat())

    def test_send_time_vs_effective_time_are_distinct(self):
        subscriptions.subscribe(self.viewer, self.zone_a, started_at=dt(3))
        event = self.group_update(self.zone_a, dt(4))

        # The action happened in April but the notification is sent in May.
        receipt = subscriptions.deliver(
            self.viewer, event, delivered_at=dt(5))
        self.assertEqual(receipt.action_timestamp, dt(4))
        self.assertEqual(receipt.delivered_at, dt(5))

    def test_late_registered_action_uses_business_occurrence_time(self):
        # Subscription active March..June, then ended.
        subscriptions.subscribe(self.viewer, self.zone_a, started_at=dt(3))
        subscriptions.unsubscribe(self.viewer, self.zone_a, ended_at=dt(6, 1))

        # The action occurred in May (inside the interval) but is only
        # registered in July, after the subscription had ended.
        late_event = self.group_update(self.zone_a, dt(5, 20))
        late_event.timestamp = dt(5, 20)
        late_event.save()

        personal = list(subscriptions.personal_stream(self.viewer))
        self.assertIn(late_event, personal)
        receipt = subscriptions.deliver(self.viewer, late_event)
        self.assertIsNotNone(receipt)

    def test_deliver_pending_is_idempotent(self):
        subscriptions.subscribe(self.viewer, self.zone_a, started_at=dt(3))
        event = self.group_update(self.zone_a, dt(4))

        first_batch = subscriptions.deliver_pending(self.viewer)
        second_batch = subscriptions.deliver_pending(self.viewer)
        self.assertEqual(len(first_batch), 1)
        self.assertEqual(second_batch, [])
        self.assertEqual(
            Notification.objects.filter(action=event).count(), 1)


class AsOfTests(SubscriptionBaseTestCase):
    def test_as_of_reads_subscriptions_known_at_past_system_time(self):
        # Known since March 10.
        subscriptions.subscribe(
            self.viewer, self.zone_a, started_at=dt(3, 1),
            recorded_at=dt(3, 10))
        event = self.group_update(self.zone_a, dt(4))

        # On March 5 the system did not yet know about this subscription.
        unknown = list(subscriptions.personal_stream(
            self.viewer, as_of=dt(3, 5)))
        known = list(subscriptions.personal_stream(
            self.viewer, as_of=dt(3, 20)))
        self.assertNotIn(event, unknown)
        self.assertIn(event, known)

    def test_business_moment_reconstructs_effective_set(self):
        # A active from March, B only active from May.
        subscriptions.subscribe(self.viewer, self.zone_a, started_at=dt(3))
        subscriptions.subscribe(self.viewer, self.zone_b, started_at=dt(5))
        april_a = self.group_update(self.zone_a, dt(4))
        april_b = self.group_update(self.zone_b, dt(4))

        # Reconstructing "April" only sees subscriptions live in April:
        # A qualifies, B does not yet.
        april_view = list(subscriptions.personal_stream(
            self.viewer, moment=dt(4)))
        self.assertEqual(april_view, [april_a])
        self.assertNotIn(april_b, april_view)

        may_view = list(subscriptions.personal_stream(
            self.viewer, moment=dt(5)))
        self.assertCountEqual(may_view, [april_a, april_b])


class SubscriptionViewTests(SubscriptionBaseTestCase):
    urls = 'actstream.urls'

    def setUp(self):
        super().setUp()
        self.client.force_login(self.viewer)

    def test_personal_and_history_endpoints_are_read_only(self):
        subscriptions.subscribe(self.viewer, self.zone_a, started_at=dt(3))
        old = action.send(self.zone_a, verb='old-update', target=self.zone_a,
                          timestamp=dt(2))[0][1]
        new = action.send(self.zone_a, verb='new-update', target=self.zone_a,
                          timestamp=dt(4))[0][1]

        personal_url = reverse('actstream_subscription_feed')
        history_url = reverse('actstream_subscription_history')

        personal = self.client.get(personal_url)
        history = self.client.get(history_url)
        self.assertEqual(personal.status_code, 200)
        self.assertEqual(history.status_code, 200)

        body_personal = personal.content.decode()
        body_history = history.content.decode()
        self.assertIn('new-update', body_personal)
        self.assertNotIn('old-update', body_personal)
        self.assertIn('old-update', body_history)
        self.assertIn('new-update', body_history)

        # Hitting both entries leaves relationships untouched.
        self.assertEqual(
            Subscription.objects.for_object(self.zone_a).count(), 1)

    def test_receipt_endpoint_renders_sources(self):
        subscriptions.subscribe(self.viewer, self.zone_a, started_at=dt(3))
        event = self.group_update(self.zone_a, dt(4))
        receipt = subscriptions.deliver(self.viewer, event)

        response = self.client.get(
            reverse('actstream_subscription_receipt',
                    args=[receipt.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Matched subscription intervals', response.content)

    def test_personal_feed_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse('actstream_subscription_feed'))
        self.assertEqual(response.status_code, 302)


class ScenarioWalkthroughTests(SubscriptionBaseTestCase):
    """End-to-end version of the March/April/May/June narrative."""

    def test_full_narrative(self):
        # March: follow zone A. May: follow zone B.
        subscriptions.subscribe(self.viewer, self.zone_a, started_at=dt(3))
        subscriptions.subscribe(self.viewer, self.zone_b, started_at=dt(5))

        a_april = self.group_update(self.zone_a, dt(4))
        b_april = self.group_update(self.zone_b, dt(4))

        personal = subscriptions.personal_stream(self.viewer)
        self.assertEqual(list(personal), [a_april])

        # Zone B's old April item is still in the archive.
        self.assertIn(b_april,
                      subscriptions.full_history_stream(self.viewer))

        # June: unfollow B, then re-follow in July. Gap is not back-filled.
        subscriptions.unsubscribe(self.viewer, self.zone_b, ended_at=dt(6, 1))
        gap_event = self.group_update(self.zone_b, dt(6, 15))
        subscriptions.subscribe(self.viewer, self.zone_b, started_at=dt(7))

        self.assertNotIn(gap_event,
                         list(subscriptions.personal_stream(self.viewer)))

        # Delivery once, with traceable sources.
        receipt = subscriptions.deliver(self.viewer, a_april)
        self.assertEqual(Notification.objects.filter(
            user=self.viewer, action=a_april).count(), 1)
        self.assertTrue(receipt.sources)

        # Sanity: no stray Action/Subscription counts mismatch.
        self.assertEqual(Action.objects.count(), 3)

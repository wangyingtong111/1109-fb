from datetime import datetime

from django.contrib.auth.models import Group
from django.urls import reverse

from actstream import batches
from actstream.models import (
    Action, ActionBatch, BatchMembership, BatchReceipt, model_stream,
)
from actstream.signals import action
from actstream.tests.base import DataTestCase


T1001 = datetime(2026, 1, 1, 10, 1)
T1005 = datetime(2026, 1, 1, 10, 5)
T1020 = datetime(2026, 1, 1, 10, 20)


class BatchTestCase(DataTestCase):
    urls = 'actstream.urls'

    def setUp(self):
        super(BatchTestCase, self).setUp()
        self.material_x = Group.objects.create(name='MAT-X')
        self.material_y = Group.objects.create(name='MAT-Y')

        # Everything happens in the same minute but belongs to different rounds.
        self.a_marker = action.send(
            self.user2, verb='reclassified', target=self.material_x,
            timestamp=T1001)[0][1]
        self.a_confirm = action.send(
            self.user3, verb='confirmed', target=self.material_x,
            timestamp=T1001)[0][1]
        self.b_confirm = action.send(
            self.user4, verb='confirmed', target=self.material_x,
            timestamp=T1001)[0][1]

        # Batch A: a marker and its confirmation are one round, kept as a
        # supplement policy so late arrivals become traceable supplements.
        self.batch_a = batches.create_batch(
            'round-A',
            [
                (self.a_marker, 'marker', 'MAT-X'),
                (self.a_confirm, 'confirmation', 'MAT-X'),
            ],
            title='Round A',
            cause='scheduled review round A',
            late_policy=ActionBatch.SUPPLEMENT,
        )
        # Batch B: an independent confirmation round on the same material.
        self.batch_b = batches.create_batch(
            'round-B',
            # Explicit business marker: confirmation sits at position 1 so a
            # late marker can be inserted at the real earlier position 0.
            [(self.b_confirm, 'confirmation', 'MAT-X')],
            title='Round B',
            cause='independent confirmation round B',
            late_policy=ActionBatch.MERGE,
        )
        self.batch_b.memberships.update(business_order=1)

    def test_two_summaries_for_same_minute(self):
        keys = set(ActionBatch.objects.values_list('batch_key', flat=True))
        self.assertEqual(keys, {'round-A', 'round-B'})
        self.assertEqual(
            set(batches.public_batches().values_list('batch_key', flat=True)),
            {'round-A', 'round-B'},
        )

    def test_batch_expands_to_original_actions_and_roles(self):
        memberships = list(self.batch_a.ordered_memberships())
        self.assertEqual(
            [member.action_id for member in memberships],
            [self.a_marker.id, self.a_confirm.id],
        )
        self.assertEqual(
            [member.role for member in memberships],
            ['marker', 'confirmation'],
        )
        self.assertEqual(
            self.batch_a.ordered_actions(),
            [self.a_marker, self.a_confirm],
        )

    def test_same_target_does_not_rewrite_membership(self):
        # B references the same material number but must not swallow A.
        self.assertEqual(self.batch_a.memberships.count(), 2)
        self.assertEqual(self.batch_b.memberships.count(), 1)
        a_actions = set(self.batch_a.ordered_actions())
        self.assertNotIn(self.b_confirm, a_actions)
        self.assertEqual(self.batch_a.material_numbers(), ['MAT-X'])
        self.assertEqual(self.batch_b.material_numbers(), ['MAT-X'])

    def test_ordering_uses_business_markers_not_read_order(self):
        marker = action.send(
            self.user2, verb='reclassified', target=self.material_y,
            timestamp=T1001)[0][1]
        confirm = action.send(
            self.user3, verb='confirmed', target=self.material_y,
            timestamp=T1001)[0][1]
        batch = batches.create_batch(
            'round-reversed',
            [
                # Supplied in reverse insertion order on purpose.
                (confirm, 'confirmation', 'MAT-Y'),
                (marker, 'marker', 'MAT-Y'),
            ],
        )
        self.assertEqual(
            [member.action_id for member in batch.ordered_memberships()],
            [confirm.id, marker.id],
        )

    def test_tie_break_is_deterministic_by_action_id(self):
        batch = ActionBatch.objects.create(batch_key='round-tie')
        tie_one = action.send(
            self.user2, verb='reclassified', target=self.material_y,
            timestamp=T1001)[0][1]
        tie_two = action.send(
            self.user3, verb='confirmed', target=self.material_y,
            timestamp=T1001)[0][1]
        BatchMembership.objects.create(
            batch=batch, action=tie_two, business_order=5)
        BatchMembership.objects.create(
            batch=batch, action=tie_one, business_order=5)
        ordered = list(batch.ordered_memberships())
        self.assertEqual(
            [member.action_id for member in ordered],
            sorted([tie_one.id, tie_two.id]),
        )

    def test_ordinary_action_query_is_unchanged(self):
        # Batching must not alter the plain action streams.
        streamed = list(model_stream(Group))
        for instance in (self.a_marker, self.a_confirm, self.b_confirm):
            self.assertIn(instance, streamed)
        self.assertEqual(
            Action.objects.filter(verb='confirmed').count(), 2
        )
        # Actions keep their original timestamps.
        self.assertEqual(self.a_marker.timestamp, T1001)

    def test_late_action_merges_at_business_position(self):
        late_marker = action.send(
            self.user2, verb='reclassified', target=self.material_x,
            timestamp=T1005)[0][1]
        membership = batches.attach_late_action(
            self.batch_b, late_marker, business_order=0, role='marker',
            material_number='MAT-X', received=T1020,
        )
        self.assertTrue(membership.is_late)
        self.assertEqual(membership.kind, BatchMembership.LATE_MERGED)
        # Original action time is preserved; arrival is recorded separately.
        self.assertEqual(membership.action.timestamp, T1005)
        self.assertEqual(membership.received, T1020)
        self.assertEqual(
            [member.action_id
             for member in self.batch_b.ordered_memberships()],
            [late_marker.id, self.b_confirm.id],
        )
        # A later business marker is deterministically placed behind.
        later = action.send(
            self.user3, verb='uploaded materials', target=self.material_x,
            timestamp=T1005)[0][1]
        batches.attach_late_action(
            self.batch_b, later, business_order=2, role='upload',
            material_number='MAT-X', received=T1020,
        )
        self.assertEqual(
            [member.action_id
             for member in self.batch_b.ordered_memberships()],
            [late_marker.id, self.b_confirm.id, later.id],
        )
        self.assertEqual(ActionBatch.objects.count(), 2)

    def test_late_action_becomes_supplement_without_new_batch(self):
        late_marker = action.send(
            self.user2, verb='reclassified', target=self.material_x,
            timestamp=T1005)[0][1]
        membership = batches.attach_late_action(
            self.batch_a, late_marker, business_order=99, role='marker',
            material_number='MAT-X', received=T1020,
        )
        self.assertEqual(membership.kind, BatchMembership.LATE_SUPPLEMENT)
        self.assertTrue(membership.is_late)
        # Supplement is appended after existing members, ignoring the hint.
        self.assertEqual(membership.business_order, 2)
        self.assertEqual(self.batch_a.memberships.count(), 3)
        self.assertEqual(ActionBatch.objects.count(), 2)
        # The late action stays traceable through the ordinary action query.
        self.assertIn(late_marker, list(model_stream(Group)))

    def test_receipt_is_immutable_against_later_arrivals(self):
        receipt = batches.issue_receipt(self.batch_a)
        self.assertIsInstance(receipt, BatchReceipt)
        self.assertEqual(receipt.material_numbers, ['MAT-X'])
        self.assertEqual(
            receipt.snapshot_action_ids(),
            [self.a_marker.id, self.a_confirm.id],
        )
        first_reading = batches.read_receipt(receipt)
        self.assertEqual(first_reading, [self.a_marker, self.a_confirm])

        late_marker = action.send(
            self.user2, verb='reclassified', target=self.material_x,
            timestamp=T1005)[0][1]
        batches.attach_late_action(
            self.batch_a, late_marker, business_order=0, role='marker',
            material_number='MAT-X', received=T1020,
        )

        # The receipt still reads exactly as it was issued.
        self.assertEqual(
            batches.read_receipt(receipt),
            [self.a_marker, self.a_confirm],
        )
        # The live batch gains a supplement, not a third confirmation batch.
        self.assertEqual(self.batch_a.memberships.count(), 3)
        self.assertEqual(ActionBatch.objects.count(), 2)
        live_kinds = set(
            self.batch_a.memberships.values_list('kind', flat=True))
        self.assertIn(BatchMembership.LATE_SUPPLEMENT, live_kinds)

    def test_receipt_lists_distinct_affected_materials(self):
        x_action = action.send(
            self.user2, verb='uploaded materials', target=self.material_x,
            timestamp=T1001)[0][1]
        extra = action.send(
            self.user3, verb='confirmed', target=self.material_y,
            timestamp=T1001)[0][1]
        y_action = action.send(
            self.user4, verb='reclassified', target=self.material_y,
            timestamp=T1001)[0][1]
        batch = batches.create_batch(
            'round-multi',
            [
                (x_action, 'marker', 'MAT-X'),
                (extra, 'confirmation', 'MAT-Y'),
                (y_action, 'reclassification', 'MAT-Y'),
            ],
        )
        receipt = batches.issue_receipt(batch)
        self.assertEqual(set(receipt.material_numbers), {'MAT-X', 'MAT-Y'})

    def test_cancel_only_changes_matching_batch_visibility(self):
        batches.set_batch_public(self.batch_a, False)
        public_keys = set(
            batches.public_batches().values_list('batch_key', flat=True))
        self.assertEqual(public_keys, {'round-B'})
        self.batch_a.refresh_from_db()
        self.assertFalse(self.batch_a.public)
        # Underlying records are untouched.
        self.assertEqual(self.batch_a.memberships.count(), 2)
        self.assertEqual(self.batch_a.receipts.count(), 0)
        self.assertTrue(self.batch_b.public)
        self.assertEqual(
            Action.objects.filter(
                id__in=[self.a_marker.id, self.a_confirm.id,
                        self.b_confirm.id]).count(),
            3,
        )

    def test_pagination_is_per_whole_batch(self):
        page_one = batches.paginate_batches(page_number=1, per_page=1)
        page_two = batches.paginate_batches(page_number=2, per_page=1)
        self.assertEqual(len(page_one), 1)
        self.assertEqual(len(page_two), 1)
        self.assertNotEqual(page_one[0].batch_key, page_two[0].batch_key)
        # Same-minute, different keys never collapse into one page item.
        all_keys = {
            batch.batch_key
            for batch in batches.paginate_batches(
                page_number=1, per_page=100)
        }
        self.assertEqual(all_keys, {'round-A', 'round-B'})

    def test_batch_views(self):
        self.client.login(username='admin', password='admin')

        response = self.client.get(reverse('actstream_batch_list'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'actstream/batch_list.html')
        self.assertContains(response, 'round-A')
        self.assertContains(response, 'round-B')

        response = self.client.get(
            reverse('actstream_batch_detail', args=['round-A']))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'actstream/batch_detail.html')
        self.assertContains(response, 'marker')
        self.assertContains(response, 'confirmation')

        receipt = batches.issue_receipt(self.batch_a)
        response = self.client.get(
            reverse('actstream_batch_receipt', args=[receipt.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'actstream/batch_receipt.html')

        response = self.client.get(
            reverse('actstream_batch_cancel', args=['round-A']))
        self.assertEqual(response.status_code, 200)
        self.batch_a.refresh_from_db()
        self.assertFalse(self.batch_a.public)

        # Hidden batch disappears from the portal but is still retained.
        response = self.client.get(
            reverse('actstream_batch_detail', args=['round-A']))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(ActionBatch.objects.filter(batch_key='round-A').count(), 1)

from django.contrib.contenttypes.models import ContentType
from django.urls import reverse

from actstream.associations import (
    AssociationCycleError,
    UnregisteredAssociationError,
    associate,
    clear_associations,
    resolve_association,
    revoke,
)
from actstream.models import Action, any_stream, target_stream
from actstream.signals import action
from actstream.tests.base import DataTestCase, render
from testapp.models import Player


class AssociationMigrationTestCase(DataTestCase):
    actstream_models = ('auth.Group', 'sites.Site', 'testapp.Player')

    def setUp(self):
        clear_associations()
        super(AssociationMigrationTestCase, self).setUp()
        self.doc_a = Player.objects.create(state=1)
        self.doc_b = Player.objects.create(state=2)
        self.doc_c = Player.objects.create(state=3)

    def tearDown(self):
        clear_associations()
        super(AssociationMigrationTestCase, self).tearDown()

    def make_action(self, target=None, actor=None):
        actor = actor or self.user1
        created = action.send(
            actor, verb='drafted', target=target or self.doc_a,
            timestamp=self.testdate,
        )[0][1]
        return Action.objects.get(pk=created.pk)

    def make_unrelated_action(self):
        created = action.send(
            self.user1, verb='reviewed', target=self.group,
            timestamp=self.testdate,
        )[0][1]
        return Action.objects.get(pk=created.pk)

    def test_explicit_chain_links_to_current_object_without_rewriting_history(self):
        stored = self.make_action()
        associate(self.doc_a, self.doc_b, role='target')
        associate(self.doc_b, self.doc_c, role='target')

        current = Action.objects.get(pk=stored.pk)
        self.assertEqual(current.target, self.doc_c)
        self.assertEqual(current.target_object_id, str(self.doc_a.pk))
        self.assertEqual(current.original_target, self.doc_a)
        self.assertIn('{}'.format(self.doc_a), str(current))
        self.assertEqual(
            current.target_url(),
            reverse('actstream_actor', args=(
                ContentType.objects.get_for_model(Player).pk,
                self.doc_c.pk,
            ))
        )
        output = render('{% display_action action %}', action=current)
        self.assertIn(str(self.doc_a), output)
        self.assertIn(current.target_url(), output)
        self.assertIn(stored, list(target_stream(self.doc_c)))
        self.assertIn(stored, list(any_stream(self.doc_c)))
        self.assertIn(stored, list(target_stream(self.doc_a)))

    def test_roles_are_resolved_independently(self):
        stored = self.make_action(actor=self.doc_a, target=self.doc_a)
        associate(self.doc_a, self.doc_c, role='target')

        current = Action.objects.get(pk=stored.pk)
        self.assertEqual(current.actor, self.doc_a)
        self.assertEqual(current.target, self.doc_c)
        self.assertEqual(current.original_actor, self.doc_a)
        self.assertEqual(current.original_target, self.doc_a)

    def test_revoked_branch_uses_that_actions_real_position(self):
        stored = self.make_action()
        first = associate(self.doc_a, self.doc_b, role='target')
        second = associate(self.doc_b, self.doc_c, role='target')

        revoke(second)
        self.assertEqual(Action.objects.get(pk=stored.pk).target, self.doc_b)

        revoke(first)
        restored = Action.objects.get(pk=stored.pk)
        self.assertEqual(restored.target, self.doc_a)
        self.assertEqual(restored.target_object_id, str(self.doc_a.pk))

    def test_cycle_is_diagnosed_for_that_action_only(self):
        stored = self.make_action()
        other = self.make_unrelated_action()
        associate(self.doc_a, self.doc_b, role='target')
        associate(self.doc_b, self.doc_c, role='target')
        associate(self.doc_c, self.doc_a, role='target')

        current = Action.objects.get(pk=stored.pk)
        self.assertEqual(current.target, self.doc_a)
        error = current.association_errors['target']
        self.assertIsInstance(error, AssociationCycleError)
        self.assertIn('target', str(error))
        self.assertIn(str(self.doc_a.pk), str(error))

        untouched = Action.objects.get(pk=other.pk)
        self.assertEqual(untouched.target, self.group)
        self.assertEqual(untouched.association_errors, {})

    def test_missing_destination_is_diagnosed_for_that_action_only(self):
        stored = self.make_action()
        other = self.make_unrelated_action()
        content_type = ContentType.objects.get_for_model(Player)
        associate(
            self.doc_a, (content_type, '99999'), role='target'
        )

        current = Action.objects.get(pk=stored.pk)
        self.assertEqual(current.target, self.doc_a)
        error = current.association_errors['target']
        self.assertIsInstance(error, UnregisteredAssociationError)
        self.assertIn('99999', str(error))

        untouched = Action.objects.get(pk=other.pk)
        self.assertEqual(untouched.target, self.group)

    def test_resolution_does_not_create_actions(self):
        stored = self.make_action()
        associate(self.doc_a, self.doc_c, role='target')
        before = Action.objects.count()

        self.assertEqual(Action.objects.get(pk=stored.pk).target, self.doc_c)
        resolve_association(self.doc_a, role='target')

        self.assertEqual(Action.objects.count(), before)

    def test_non_identified_model_reads_latest_current_object(self):
        stored = self.make_action(target=self.doc_a)

        current = Action.objects.get(pk=stored.pk)
        self.assertEqual(current.target, self.doc_c)
        self.assertEqual(current.target_object_id, str(self.doc_a.pk))
        self.assertEqual(current.original_target, self.doc_a)
        self.assertIn(stored, list(target_stream(self.doc_c)))
        self.assertIn(stored, list(target_stream(self.doc_a)))

    def test_ordinary_single_object_read_is_unchanged(self):
        stored = action.send(
            self.user1, verb='drafted', target=self.group,
            timestamp=self.testdate,
        )[0][1]
        self.assertEqual(Action.objects.get(pk=stored.pk).target, self.group)
        self.assertEqual(
            Action.objects.get(pk=stored.pk).target_object_id,
            str(self.group.pk),
        )

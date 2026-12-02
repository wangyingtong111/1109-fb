from django.contrib.auth.models import Group, User
from django.core.cache import caches
from django.db import transaction

import waffle
from waffle.cache import get_generation_cache
from waffle.models import CACHE_EMPTY
from waffle.tests.base import TestCase
from waffle.utils import get_cache, get_setting, keyfmt


class RenameCacheTests(TestCase):
    databases = {'default'}

    def setUp(self):
        super().setUp()
        self.Flag = waffle.get_waffle_flag_model()
        self.store = get_generation_cache()

    def _group_cache_key(self, flag):
        return keyfmt(get_setting('FLAG_GROUPS_CACHE_KEY'), flag.pk)

    def _user_cache_key(self, flag):
        return keyfmt(get_setting('FLAG_USERS_CACHE_KEY'), flag.pk)

    def test_committed_rename_old_name_is_missing_new_name_resolves(self):
        flag = self.Flag.objects.create(name='old', everyone=True)
        # Warm the cache under the old name, the problematic starting state.
        assert waffle.flag_is_active(None, 'old')

        flag.name = 'fresh'
        flag.save()

        # The request-facing read of the old entry now reports a missing record.
        old_view = self.Flag.get('old')
        self.assertIsNone(old_view.pk)
        self.assertEqual(old_view.name, 'old')

        # The same record identity is reachable through the new name.
        fresh_view = self.Flag.get('fresh')
        self.assertEqual(fresh_view.pk, flag.pk)
        self.assertEqual(fresh_view.name, 'fresh')
        self.assertTrue(waffle.flag_is_active(None, 'fresh'))

        # The old name resolves as missing even on a second, cache-hot read.
        self.assertIsNone(self.Flag.get('old').pk)

    def test_reads_inside_transaction_then_commit(self):
        flag = self.Flag.objects.create(name='old', everyone=True)
        waffle.flag_is_active(None, 'old')

        with transaction.atomic():
            flag.name = 'fresh'
            flag.save()

            # Maintenance reads straight from the database see the pending move.
            with self.assertRaises(self.Flag.DoesNotExist):
                self.Flag.get_from_db('old')
            self.assertEqual(self.Flag.get_from_db('fresh').pk, flag.pk)

        # After commit the new name is active and the old one is gone.
        self.assertTrue(waffle.flag_is_active(None, 'fresh'))
        self.assertIsNone(self.Flag.get('old').pk)

    def test_rolled_back_rename_leaves_old_name_valid(self):
        flag = self.Flag.objects.create(name='old', everyone=True)
        waffle.flag_is_active(None, 'old')
        old_generation = self.store.generation('old')

        try:
            with transaction.atomic():
                flag.name = 'fresh'
                flag.save()
                raise RuntimeError('boom')
        except RuntimeError:
            pass

        # Refresh the in-memory object back to the committed row.
        flag.refresh_from_db()
        self.assertEqual(flag.name, 'old')
        self.assertTrue(self.Flag.objects.filter(name='old').exists())
        self.assertFalse(self.Flag.objects.filter(name='fresh').exists())

        # No cache invalidation fired for a rolled-back write.
        self.assertEqual(self.store.generation('old'), old_generation)
        self.assertTrue(waffle.flag_is_active(None, 'old'))

    def test_failed_save_does_not_change_existing_result(self):
        flag = self.Flag.objects.create(name='old', everyone=True)
        waffle.flag_is_active(None, 'old')
        old_generation = self.store.generation('old')

        flag.name = 'fresh'
        with self.assertRaises(Exception):
            # A duplicate unique name forces the database write to fail before
            # any on-commit invalidation is scheduled.
            self.Flag.objects.create(name='fresh')
            flag.save()

        flag.refresh_from_db()
        self.assertEqual(flag.name, 'old')
        self.assertEqual(self.store.generation('old'), old_generation)
        self.assertTrue(waffle.flag_is_active(None, 'old'))

    def test_recreated_same_name_does_not_borrow_old_group_record(self):
        group = Group.objects.create(name='editors')
        original = self.Flag.objects.create(name='old', everyone=False)
        original.groups.add(group)
        # Prime the identity-scoped group cache of the original record.
        self.assertIn(group.pk, original._get_group_ids())

        original.name = 'fresh'
        original.save()

        recreated = self.Flag.objects.create(name='old', everyone=False)
        self.assertNotEqual(recreated.pk, original.pk)

        # The brand new record starts with no groups and must not see the
        # previous record's identity-scoped group cache.
        self.assertEqual(set(recreated._get_group_ids()), set())
        self.assertEqual(set(recreated._get_user_ids()), set())

        user = User.objects.create_user(username='renamed-user')
        request = type('R', (), {'user': user})()
        self.assertFalse(waffle.flag_is_active(request, 'old'))

        # The renamed original keeps its own group membership.
        self.assertIn(group.pk, self.Flag.get('fresh')._get_group_ids())

    def test_cached_missing_name_is_refreshed_after_record_created(self):
        # First lookup caches an explicit missing marker for the name.
        self.assertIsNone(self.Flag.get('ghost').pk)
        self.assertEqual(self.store.read('ghost')[0], CACHE_EMPTY)

        created = self.Flag.objects.create(name='ghost', everyone=True)

        # The write invalidated the name, so the stale empty marker cannot mask
        # the newly published record.
        resolved = self.Flag.get('ghost')
        self.assertEqual(resolved.pk, created.pk)
        self.assertTrue(waffle.flag_is_active(None, 'ghost'))

    def test_group_cache_keys_are_identity_scoped(self):
        group = Group.objects.create(name='g')
        original = self.Flag.objects.create(name='old')
        original.groups.add(group)
        original._get_group_ids()

        original.name = 'fresh'
        original.save()
        # The rename flush clears the original's membership cache; re-prime it
        # to confirm the surviving entry is keyed by the original record's pk.
        original._get_group_ids()
        recreated = self.Flag.objects.create(name='old')
        recreated._get_group_ids()

        cache = get_cache()
        self.assertIn(group.pk, cache.get(self._group_cache_key(original)))
        self.assertEqual(cache.get(self._group_cache_key(recreated)), CACHE_EMPTY)

    def test_write_does_not_clear_unrelated_name_cache(self):
        touched = self.Flag.objects.create(name='touched', everyone=True)
        bystander = self.Flag.objects.create(name='bystander', everyone=True)
        waffle.flag_is_active(None, 'touched')
        waffle.flag_is_active(None, 'bystander')

        bystander_generation = self.store.generation('bystander')
        cached_bystander, _ = self.store.read('bystander')
        self.assertIsNotNone(cached_bystander)

        touched.everyone = False
        touched.save()

        # The unrelated name's fenced entry is fully preserved.
        self.assertEqual(self.store.generation('bystander'), bystander_generation)
        still_cached, _ = self.store.read('bystander')
        self.assertEqual(still_cached.pk, bystander.pk)

    def test_stale_inflight_read_cannot_fill_after_publish(self):
        original = self.Flag.objects.create(name='old', everyone=True)

        # A reader starts, observing generation 0-equivalent before any write.
        _value, read_generation = self.store.read('old')

        # Another transaction renames, then a different record reuses the name.
        original.name = 'fresh'
        original.save()
        recreated = self.Flag.objects.create(name='old', everyone=False)

        # The late reader tries to publish its pre-rename result. It must be
        # rejected because the name's generation has advanced.
        accepted = self.store.fill('old', original, read_generation)
        self.assertFalse(accepted)

        current = self.Flag.get('old')
        self.assertEqual(current.pk, recreated.pk)
        self.assertNotEqual(current.pk, original.pk)

    def test_inflight_list_read_then_rename_and_recreate_scenario(self):
        """Mirror the exact interleaving described for the list endpoint.

        A request begins reading ``old`` and pauses before it can publish a
        result. Meanwhile another transaction renames the record and a distinct
        record reuses the name. The in-flight read may still answer its own
        caller, but its late cache write must not poison the name afterwards.
        """
        original = self.Flag.objects.create(name='old', everyone=True)

        # Phase 1: the list request starts and captures its read generation.
        _cached, inflight_generation = self.store.read('old')
        db_result = self.Flag.get_from_db('old')
        self.assertEqual(db_result.pk, original.pk)

        # Phase 2: a separate transaction renames, then a new record is created.
        original.name = 'fresh'
        original.save()
        recreated = self.Flag.objects.create(name='old', everyone=False)

        # Phase 3: the in-flight read still returns its own value to its caller.
        self.assertEqual(db_result.pk, original.pk)

        # ...but publishing that value into the cache is now rejected.
        self.assertFalse(self.store.fill('old', db_result, inflight_generation))

        # Every subsequent lookup of the name gets the new identity.
        self.assertEqual(self.Flag.get('old').pk, recreated.pk)
        self.assertFalse(waffle.flag_is_active(None, 'old'))

    def test_next_read_after_republish_gets_new_identity_and_groups(self):
        group_old = Group.objects.create(name='old-group')
        group_new = Group.objects.create(name='new-group')
        original = self.Flag.objects.create(name='old', everyone=False)
        original.groups.add(group_old)

        original.name = 'fresh'
        original.save()

        recreated = self.Flag.objects.create(name='old', everyone=False)
        recreated.groups.add(group_new)

        resolved = self.Flag.get('old')
        self.assertEqual(resolved.pk, recreated.pk)
        self.assertEqual(resolved._get_group_ids(), {group_new.pk})
        self.assertEqual(self.Flag.get('fresh')._get_group_ids(), {group_old.pk})

    def test_old_query_cannot_overwrite_new_alias_result(self):
        original = self.Flag.objects.create(name='old', everyone=True)
        original.name = 'fresh'
        original.save()

        # Warm the new alias with the renamed record's real identity.
        fresh = self.Flag.get('fresh')
        self.assertEqual(fresh.pk, original.pk)
        fresh_generation = self.store.generation('fresh')
        fresh_value_key = self.store._value_key('fresh')

        # A stale reader holds the generation from before the alias was
        # published. Its late write must be rejected, leaving the real value.
        stale_generation = fresh_generation - 1
        imposter = self.Flag(name='fresh')
        self.assertFalse(self.store.fill('fresh', imposter, stale_generation))
        self.assertEqual(get_cache().get(fresh_value_key).pk, original.pk)

        self.assertEqual(self.store.generation('fresh'), fresh_generation)
        self.assertEqual(self.Flag.get('fresh').pk, original.pk)

    def test_rolled_back_second_rename_keeps_verifiable_effective_state(self):
        flag = self.Flag.objects.create(name='old', everyone=True)
        flag.name = 'fresh'
        flag.save()
        committed_generation = self.store.generation('fresh')

        try:
            with transaction.atomic():
                flag.name = 'third'
                flag.save()
                raise RuntimeError('rollback second rename')
        except RuntimeError:
            pass

        flag.refresh_from_db()
        self.assertEqual(flag.name, 'fresh')
        # Only the committed rename advanced the generation; the rolled-back one
        # left no cache effect, so the effective state is auditable.
        self.assertEqual(self.store.generation('fresh'), committed_generation)
        self.assertTrue(waffle.flag_is_active(None, 'fresh'))
        self.assertIsNone(self.Flag.get('third').pk)

    def test_snapshot_carries_queried_name_and_record_identity(self):
        flag = self.Flag.objects.create(name='old', everyone=True)

        snapshot = self.Flag.read_snapshot('old')
        self.assertEqual(snapshot, {
            'queried_name': 'old',
            'exists': True,
            'id': flag.pk,
            'name': 'old',
        })

        flag.name = 'fresh'
        flag.save()

        missing = self.Flag.read_snapshot('old')
        self.assertEqual(missing['queried_name'], 'old')
        self.assertFalse(missing['exists'])
        self.assertIsNone(missing['id'])

        moved = self.Flag.read_snapshot('fresh')
        self.assertEqual(moved['id'], flag.pk)
        self.assertEqual(moved['name'], 'fresh')

    def test_maintenance_read_is_distinct_from_cached_request_view(self):
        flag = self.Flag.objects.create(name='old', everyone=True)
        waffle.flag_is_active(None, 'old')
        cached_before, _ = self.store.read('old')
        self.assertEqual(cached_before.pk, flag.pk)

        with transaction.atomic():
            flag.name = 'fresh'
            flag.save()

            # The request-facing view keeps serving the pre-commit snapshot:
            # the cached record for the old name is still visible because cache
            # invalidation is deferred until commit.
            self.assertEqual(self.Flag.get('old').pk, flag.pk)
            # Maintenance view reads the durable database version directly.
            self.assertEqual(self.Flag.get_from_db('fresh').pk, flag.pk)
            with self.assertRaises(self.Flag.DoesNotExist):
                self.Flag.get_from_db('old')

        # After commit the request-facing and maintenance views agree.
        self.assertEqual(self.Flag.get('fresh').pk, flag.pk)
        self.assertIsNone(self.Flag.get('old').pk)

    def test_cache_backend_is_shared_django_cache(self):
        # Guards against accidentally wiring reads to a different backend.
        self.assertIs(get_generation_cache().cache, caches[get_setting('CACHE_NAME')])


class SwitchSampleRenameCacheTests(TestCase):
    databases = {'default'}

    def test_switch_rename_retires_old_name(self):
        Switch = waffle.get_waffle_switch_model()
        switch = Switch.objects.create(name='old', active=True)
        self.assertTrue(waffle.switch_is_active('old'))

        switch.name = 'fresh'
        switch.save()

        self.assertIsNone(Switch.get('old').pk)
        self.assertEqual(Switch.get('fresh').pk, switch.pk)
        self.assertTrue(waffle.switch_is_active('fresh'))

    def test_switch_recreated_name_is_distinct_identity(self):
        Switch = waffle.get_waffle_switch_model()
        original = Switch.objects.create(name='old', active=True)
        original.name = 'fresh'
        original.save()

        recreated = Switch.objects.create(name='old', active=False)
        self.assertEqual(Switch.get('old').pk, recreated.pk)
        self.assertFalse(waffle.switch_is_active('old'))
        self.assertTrue(waffle.switch_is_active('fresh'))

    def test_sample_rename_retires_old_name(self):
        Sample = waffle.get_waffle_sample_model()
        sample = Sample.objects.create(name='old', percent=100)
        self.assertTrue(waffle.sample_is_active('old'))

        sample.name = 'fresh'
        sample.save()

        self.assertIsNone(Sample.get('old').pk)
        self.assertEqual(Sample.get('fresh').pk, sample.pk)

    def test_switch_rename_rollback_keeps_old_name(self):
        Switch = waffle.get_waffle_switch_model()
        switch = Switch.objects.create(name='old', active=True)
        store = get_generation_cache()
        generation_before = store.generation('old')

        try:
            with transaction.atomic():
                switch.name = 'fresh'
                switch.save()
                raise RuntimeError('rollback')
        except RuntimeError:
            pass

        switch.refresh_from_db()
        self.assertEqual(switch.name, 'old')
        self.assertEqual(store.generation('old'), generation_before)
        self.assertTrue(waffle.switch_is_active('old'))

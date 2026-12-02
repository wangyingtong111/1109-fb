from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import AnonymousUser, Group, User
from django.test import RequestFactory
from django.test.utils import override_settings

from waffle import (
    flag_is_active,
    get_waffle_flag_model,
    preview_flag,
)
from waffle.defaults import UNDETERMINED, UNCONFIGURED
from waffle.models import set_flag
from waffle.tests.base import TestCase
from waffle.utils import get_cache


def request():
    req = RequestFactory().get('/preview')
    req.user = AnonymousUser()
    return req


class PreviewTests(TestCase):
    def setUp(self):
        super().setUp()
        self.Flag = get_waffle_flag_model()

    @override_settings(WAFFLE_CREATE_MISSING_FLAGS=True)
    def test_direct_missing_flag_is_unconfigured_without_registration(self):
        flag = self.Flag.get('future')

        self.assertEqual(UNCONFIGURED, flag.is_active(request()))
        self.assertEqual(UNCONFIGURED, flag.is_active(request(), read_only=True))
        self.assertEqual(0, self.Flag.objects.filter(name='future').count())

    @override_settings(WAFFLE_CREATE_MISSING_FLAGS=True, WAFFLE_FLAG_DEFAULT=False)
    def test_daily_entry_still_registers_missing_flag(self):
        self.assertEqual(False, flag_is_active(request(), 'future'))
        self.assertEqual(1, self.Flag.objects.filter(name='future').count())

        with self.assertNumQueries(0):
            self.assertEqual(False, flag_is_active(request(), 'future'))

    @override_settings(WAFFLE_CREATE_MISSING_FLAGS=True, WAFFLE_FLAG_DEFAULT=False)
    def test_preview_does_not_create_or_prime_cache(self):
        self.Flag.objects.create(name='live', everyone=True)
        req = request()

        live = preview_flag(req, 'live')
        future = preview_flag(req, 'future')

        self.assertTrue(live.value)
        self.assertEqual(UNCONFIGURED, future.value)
        self.assertEqual(0, self.Flag.objects.filter(name='future').count())
        self.assertIsNone(get_cache().get(self.Flag._cache_key('future')))
        self.assertFalse(hasattr(req, 'waffles'))

    def test_preview_percent_uses_existing_allocation_without_sampling(self):
        self.Flag.objects.create(name='percent', percent=Decimal('50.0'))

        with mock.patch('waffle.models.random.uniform') as draw:
            req = request()
            set_flag(req, 'percent', True)
            allocated = preview_flag(req, 'percent')
            self.assertEqual(True, allocated.value)
            self.assertEqual('request.waffles', allocated.source)
            self.assertFalse(draw.called)

            fresh = request()
            undetermined = preview_flag(fresh, 'percent')
            self.assertEqual(UNDETERMINED, undetermined.value)
            self.assertEqual(('percent_allocation',), undetermined.undetermined)
            self.assertFalse(draw.called)
            self.assertFalse(hasattr(fresh, 'waffles'))

    @override_settings(WAFFLE_CREATE_MISSING_FLAGS=True)
    def test_preview_accepts_pending_changes_without_persisting(self):
        self.Flag.objects.create(name='live', everyone=True)

        proposed = preview_flag(request(), 'future', changes={'future': {'everyone': True}})
        unrelated = preview_flag(request(), 'future', changes={'other': {'everyone': True}})

        self.assertEqual(True, proposed.value)
        self.assertTrue(proposed.configured)
        self.assertFalse(proposed.present_in_db)
        self.assertEqual(UNCONFIGURED, unrelated.value)
        self.assertFalse(unrelated.configured)
        self.assertEqual(0, self.Flag.objects.filter(name='future').count())

    def test_repeated_preview_is_stable(self):
        flag = self.Flag.objects.create(name='live', everyone=True)
        modified = flag.modified
        req = request()

        first = preview_flag(req, 'live')
        second = preview_flag(req, 'live')

        self.assertEqual(first.value, second.value)
        self.assertEqual(modified, self.Flag.objects.get(name='live').modified)
        self.assertFalse(hasattr(req, 'waffles'))
        self.assertIsNotNone(first.version)

    def test_independent_group_proposals_do_not_share_state(self):
        first_group = Group.objects.create(name='first-preview-group')
        second_group = Group.objects.create(name='second-preview-group')
        user = User.objects.create_user(username='preview-user')
        user.groups.add(first_group)

        req = request()
        req.user = user

        only_first = preview_flag(req, 'future', changes={'future': {'groups': [first_group]}})
        only_second = preview_flag(req, 'future', changes={'future': {'groups': [second_group]}})
        neither = preview_flag(req, 'future', changes={'future': {'groups': []}})

        self.assertTrue(only_first.value)
        self.assertFalse(only_second.value)
        self.assertFalse(neither.value)

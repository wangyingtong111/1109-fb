from unittest import mock

from django.db import IntegrityError

import waffle
from waffle.groups import (
    SwitchGroup,
    activate_group,
    deactivate_group,
    get_active_group,
    is_active,
    use_group,
)
from waffle.models import Switch
from waffle.tests.base import TestCase


class SwitchGroupTests(TestCase):

    def setUp(self):
        super().setUp()
        Switch.objects.create(name='version-a', active=False)
        Switch.objects.create(name='version-b', active=False)
        deactivate_group()

    def tearDown(self):
        deactivate_group()
        super().tearDown()

    def make_group(self, name='report-release'):
        return SwitchGroup(name, ['version-a', 'version-b'])

    def test_reads_are_pinned_for_the_whole_request(self):
        request = self.make_group()
        assert request.is_active('version-a') is False

        # Another operation publishes both switches together.
        version = self.make_group().commit({'version-a': True, 'version-b': True})
        assert version == 1

        # The original request still reads the old configuration, even for
        # switches it had not read before the commit.
        assert request.is_active('version-a') is False
        assert request.is_active('version-b') is False

        # A new request reads the published result.
        next_request = self.make_group()
        assert next_request.is_active('version-a') is True
        assert next_request.is_active('version-b') is True

    def test_recorded_values_are_not_refreshed(self):
        request = self.make_group()
        assert request.is_active('version-a') is False

        self.make_group().commit({'version-a': True, 'version-b': True})
        self.make_group().commit({'version-a': False})

        assert request.is_active('version-a') is False
        # Switches first read after the commits come from the snapshot of
        # the version this request selected, not from live values.
        assert request.is_active('version-b') is False
        assert request.selected() == {
            'version-a': (False, 0),
            'version-b': (False, 0),
        }

    def test_failed_commit_publishes_nothing(self):
        group = self.make_group()

        real_save = Switch.save

        def failing_save(self, *args, **kwargs):
            if self.name == 'version-b':
                raise IntegrityError('simulated failure')
            return real_save(self, *args, **kwargs)

        with mock.patch.object(Switch, 'save', failing_save):
            with self.assertRaises(IntegrityError):
                group.commit({'version-a': True, 'version-b': True})

        # Neither switch serves the new configuration.
        assert waffle.switch_is_active('version-a') is False
        assert waffle.switch_is_active('version-b') is False
        fresh = self.make_group()
        assert fresh.is_active('version-a') is False
        assert fresh.is_active('version-b') is False
        assert SwitchGroup.current_version('report-release') == 0

        # The group can be republished afterwards.
        assert group.commit({'version-a': True, 'version-b': True}) == 1
        assert waffle.switch_is_active('version-a') is True
        assert waffle.switch_is_active('version-b') is True

    def test_commit_creates_missing_switches(self):
        Switch.objects.filter(name='version-b').delete()
        group = self.make_group()
        group.commit({'version-a': True, 'version-b': True})
        assert waffle.switch_is_active('version-b') is True

    def test_commit_rejects_unlinked_switches(self):
        group = self.make_group()
        with self.assertRaises(ValueError):
            group.commit({'unrelated': True})
        with self.assertRaises(ValueError):
            group.is_active('unrelated')

    def test_cancel_lists_linked_switches_and_versions(self):
        group = self.make_group()
        activate_group(group)
        group.is_active('version-a')

        selected = group.cancel()

        assert get_active_group() is None
        assert selected == {
            'version-a': (False, 0),
            'version-b': (None, 0),
        }

    def test_switching_active_group_returns_previous_selection(self):
        first = self.make_group()
        activate_group(first)
        first.is_active('version-a')

        second = SwitchGroup('partner-handling', ['version-b'])
        previous = activate_group(second)

        assert previous is first
        assert get_active_group() is second
        assert previous.selected() == {
            'version-a': (False, 0),
            'version-b': (None, 0),
        }

    def test_module_level_reads_use_active_group(self):
        request = self.make_group()
        with use_group(request):
            assert is_active('version-a') is False
            self.make_group().commit({'version-a': True, 'version-b': True})
            # Linked switches stay pinned; unlinked switches read live.
            assert is_active('version-a') is False
            assert is_active('version-b') is False
            assert is_active('unrelated') is False
            Switch.objects.create(name='unrelated', active=True)
            assert is_active('unrelated') is True

        assert get_active_group() is None
        assert is_active('version-a') is True

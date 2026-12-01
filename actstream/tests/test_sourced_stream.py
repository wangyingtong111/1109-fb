from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.contrib.sites.models import Site

from actstream.actions import follow, unfollow
from actstream.models import (Action, Follow, user_stream,
                              user_stream_with_sources)
from actstream.signals import action
from actstream.subscriptions import (InvalidStreamVersion, SubscriptionSource,
                                     decode_version)
from actstream.tests.base import ActivityBaseTestCase


class SourcedStreamTestCase(ActivityBaseTestCase):
    actstream_models = ('auth.Group', 'sites.Site')

    def setUp(self):
        super(SourcedStreamTestCase, self).setUp()
        self.user1 = self.User.objects.create_user('one', 'pwd')
        self.user_a = self.User.objects.create_user('a', 'pwd')
        self.user_b = self.User.objects.create_user('b', 'pwd')
        self.group_ct = ContentType.objects.get_for_model(Group)
        self.site_ct = ContentType.objects.get_for_model(Site)

    def make_group(self, name):
        return Group.objects.create(name=name)

    def make_site(self, domain, pk=None):
        kwargs = {'domain': domain, 'name': domain}
        if pk is not None:
            Site.objects.filter(pk=pk).delete()
            kwargs['pk'] = pk
        return Site.objects.create(**kwargs)

    def sources_of(self, page):
        self.assertEqual(len(page), 1)
        return page[0].subscription_sources

    def test_dedupes_action_matching_several_subscriptions(self):
        repo = self.make_group('repo')
        checklist = self.make_group('checklist')
        doc = self.make_site('doc.example.com')
        follow(self.user1, repo, actor_only=False, send_action=False)
        follow(self.user1, checklist, actor_only=False, send_action=False)

        action.send(repo, verb='reviewed', action_object=doc,
                    target=checklist)

        page = user_stream_with_sources(self.user1, verb='reviewed')
        self.assertEqual(len(page), 1)
        self.assertEqual(page[0].subscription_sources, (
            SubscriptionSource('actor', self.group_ct.pk, str(repo.pk), ''),
            SubscriptionSource('target', self.group_ct.pk,
                               str(checklist.pk), ''),
        ))
        self.assertTrue(page.version)

    def test_actor_and_target_same_object_unmatched_action_object(self):
        doc = self.make_site('unfollowed.example.com')
        follow(self.user1, self.user_a, actor_only=True, send_action=False)
        follow(self.user1, self.user_a, actor_only=False, flag='watching',
               send_action=False)

        action.send(self.user_a, verb='reviewed', action_object=doc,
                    target=self.user_a)

        page = user_stream_with_sources(self.user1, verb='reviewed')
        self.assertEqual(page[0].subscription_sources, (
            SubscriptionSource('actor', self.user_ct.pk,
                               str(self.user_a.pk), ''),
            SubscriptionSource('actor', self.user_ct.pk,
                               str(self.user_a.pk), 'watching'),
            SubscriptionSource('target', self.user_ct.pk,
                               str(self.user_a.pk), 'watching'),
        ))

    def test_saved_version_receipt_verifies_old_hits(self):
        follow(self.user1, self.user_a, actor_only=True, send_action=False)
        follow(self.user1, self.user_a, actor_only=False, flag='watching',
               send_action=False)
        action.send(self.user_a, verb='reviewed', target=self.user_a)

        page = user_stream_with_sources(self.user1, verb='reviewed')
        receipt = page.version

        unfollow(self.user1, self.user_a, flag='watching')

        fresh = user_stream_with_sources(self.user1, verb='reviewed')
        self.assertEqual(fresh[0].subscription_sources, (
            SubscriptionSource('actor', self.user_ct.pk,
                               str(self.user_a.pk), ''),
        ))
        self.assertNotEqual(fresh.version, receipt)

        replayed = user_stream_with_sources(self.user1, verb='reviewed',
                                            version=receipt)
        self.assertEqual(replayed[0].subscription_sources, (
            SubscriptionSource('actor', self.user_ct.pk,
                               str(self.user_a.pk), ''),
            SubscriptionSource('actor', self.user_ct.pk,
                               str(self.user_a.pk), 'watching'),
            SubscriptionSource('target', self.user_ct.pk,
                               str(self.user_a.pk), 'watching'),
        ))

        snapshot = decode_version(receipt)
        self.assertIn((self.user_ct.pk, str(self.user_a.pk), False,
                       'watching'),
                      [(entry.content_type_id, entry.object_id,
                        entry.actor_only, entry.flag)
                       for entry in snapshot.follows])

    def test_follow_flag_filtering(self):
        follow(self.user1, self.user_a, flag='liking', actor_only=False,
               send_action=False)
        follow(self.user1, self.user_b, flag='watching', actor_only=False,
               send_action=False)
        action.send(self.user_a, verb='ping')
        action.send(self.user_b, verb='ping')

        page = user_stream_with_sources(self.user1, verb='ping',
                                        follow_flag='watching')
        self.assertEqual(len(page), 1)
        self.assertEqual(page[0].actor, self.user_b)
        self.assertEqual(page[0].subscription_sources, (
            SubscriptionSource('actor', self.user_ct.pk,
                               str(self.user_b.pk), 'watching'),
        ))
        self.assertEqual(
            sorted(a.pk for a in page),
            sorted(a.pk for a in user_stream(self.user1, verb='ping',
                                             follow_flag='watching')))

    def test_same_primary_key_different_models(self):
        group = self.make_group('shared-pk')
        site = self.make_site('dup.example.com', pk=group.pk)
        follow(self.user1, site, actor_only=False, send_action=False)

        action.send(group, verb='acted', target=group)

        page = user_stream_with_sources(self.user1, verb='acted')
        self.assertEqual(len(page), 0)

        follow(self.user1, group, actor_only=False, send_action=False)
        page = user_stream_with_sources(self.user1, verb='acted')
        sources = self.sources_of(page)
        self.assertEqual(sources, (
            SubscriptionSource('actor', self.group_ct.pk, str(group.pk), ''),
            SubscriptionSource('target', self.group_ct.pk, str(group.pk), ''),
        ))
        self.assertNotIn(self.site_ct.pk, [s.content_type_id for s in sources])

    def test_continuation_pages_keep_first_page_subscriptions(self):
        follow(self.user1, self.user_a, actor_only=False, flag='watching',
               send_action=False)
        for _ in range(3):
            action.send(self.user_a, verb='paged', target=self.user_a)

        first = user_stream_with_sources(self.user1, verb='paged', _limit=2)
        self.assertEqual(len(first), 2)

        unfollow(self.user1, self.user_a, flag='watching')
        site = self.make_site('replacement.example.com', pk=self.user_a.pk)
        follow(self.user1, site, actor_only=False, flag='watching',
               send_action=False)

        second = user_stream_with_sources(self.user1, verb='paged',
                                          version=first.version,
                                          _offset=2, _limit=10)
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0].subscription_sources, (
            SubscriptionSource('actor', self.user_ct.pk,
                               str(self.user_a.pk), 'watching'),
            SubscriptionSource('target', self.user_ct.pk,
                               str(self.user_a.pk), 'watching'),
        ))
        self.assertEqual(len({a.pk for a in first} | {a.pk for a in second}),
                         3)

        fresh = user_stream_with_sources(self.user1, verb='paged')
        self.assertEqual(len(fresh), 0)

        snapshot = decode_version(first.version)
        self.assertEqual(
            sorted((e.content_type_id, e.object_id)
                   for e in snapshot.follows),
            [(self.user_ct.pk, str(self.user_a.pk))])

    def test_role_order_is_deterministic(self):
        doc = self.make_site('ordered.example.com')
        repo = self.make_group('ordered-repo')
        follow(self.user1, doc, actor_only=False, send_action=False)
        follow(self.user1, repo, actor_only=False, send_action=False)
        follow(self.user1, self.user_a, actor_only=False, send_action=False)

        action.send(self.user_a, verb='trio', action_object=doc, target=repo)

        sources = self.sources_of(
            user_stream_with_sources(self.user1, verb='trio'))
        self.assertEqual([s.role for s in sources],
                         ['actor', 'target', 'action_object'])

    def test_dedup_happens_before_pagination(self):
        follow(self.user1, self.user_a, actor_only=False, send_action=False)
        follow(self.user1, self.user_b, actor_only=False, send_action=False)
        action.send(self.user_a, verb='multi', target=self.user_b)
        action.send(self.user_b, verb='multi')

        page = user_stream_with_sources(self.user1, verb='multi', _limit=2)
        self.assertEqual(len(page), 2)
        self.assertEqual(len({a.pk for a in page}), 2)

        rest = user_stream_with_sources(self.user1, verb='multi',
                                        version=page.version,
                                        _offset=2, _limit=10)
        self.assertEqual(len(rest), 0)

    def test_reading_creates_no_actions_or_follows(self):
        follow(self.user1, self.user_a, actor_only=False, send_action=False)
        action.send(self.user_a, verb='quiet')
        actions = Action.objects.count()
        follows = Follow.objects.count()

        page = user_stream_with_sources(self.user1)
        decode_version(page.version)
        user_stream_with_sources(self.user1, version=page.version)

        self.assertEqual(Action.objects.count(), actions)
        self.assertEqual(Follow.objects.count(), follows)

    def test_with_user_activity_source(self):
        action.send(self.user1, verb='own')

        page = user_stream_with_sources(self.user1, verb='own',
                                        with_user_activity=True)
        self.assertEqual(self.sources_of(page), (
            SubscriptionSource('actor', self.user_ct.pk, str(self.user1.pk),
                               None),
        ))

    def test_invalid_version_token(self):
        follow(self.user1, self.user_a, send_action=False)
        for token in ('!!!', 'aGVsbG8=', 'WzksZmFsc2UsbnVsbCxbXV0='):
            with self.assertRaises(InvalidStreamVersion):
                user_stream_with_sources(self.user1, version=token)

    def test_matches_user_stream_membership(self):
        repo = self.make_group('parity-repo')
        follow(self.user1, self.user_a, actor_only=False, send_action=False)
        follow(self.user1, repo, actor_only=False, flag='watching',
               send_action=False)
        action.send(self.user_a, verb='one', target=repo)
        action.send(repo, verb='two')
        action.send(self.user_b, verb='three')

        page = user_stream_with_sources(self.user1)
        self.assertEqual(sorted(a.pk for a in page),
                         sorted(a.pk for a in user_stream(self.user1)))

    def test_empty_without_follows(self):
        action.send(self.user_a, verb='unseen')
        page = user_stream_with_sources(self.user1)
        self.assertEqual(len(page), 0)
        self.assertTrue(page.version)
        self.assertEqual(len(user_stream_with_sources(None)), 0)

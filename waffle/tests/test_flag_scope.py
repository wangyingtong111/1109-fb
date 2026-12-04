from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import RequestFactory

import waffle
from waffle.middleware import WaffleMiddleware
from waffle.models import FlagScope, set_flag, temporary_flags
from waffle.tests.base import TestCase


def get():
    request = RequestFactory().get('/foo')
    request.user = AnonymousUser()
    return request


def process_response(request):
    return WaffleMiddleware(lambda r: None).process_response(request, HttpResponse())


class FlagScopeTests(TestCase):
    def test_restores_previous_value_on_exit(self):
        request = get()
        set_flag(request, 'next', False)

        with temporary_flags(request, next=True):
            assert request.waffles['next'] == [True, False]

        assert request.waffles['next'] == [False, False]

    def test_response_keeps_previous_value(self):
        request = get()
        set_flag(request, 'next', False)

        with temporary_flags(request, next=True):
            pass

        response = process_response(request)
        assert response.cookies['dwf_next'].value == 'False'

    def test_removes_selection_without_prior_value(self):
        request = get()

        with temporary_flags(request, next=True):
            assert request.waffles['next'] == [True, False]

        assert 'next' not in request.waffles
        response = process_response(request)
        assert 'dwf_next' not in response.cookies

    def test_reverts_on_early_exit(self):
        request = get()
        set_flag(request, 'next', False)

        with self.assertRaises(LookupError):
            with temporary_flags(request, next=True):
                raise LookupError('missing sample')

        assert request.waffles['next'] == [False, False]

    def test_leaves_other_names_alone(self):
        request = get()

        with temporary_flags(request, next=True):
            set_flag(request, 'other', True)

        assert 'next' not in request.waffles
        assert request.waffles['other'] == [True, False]

    def test_inner_scope_reverts_only_itself(self):
        request = get()

        with temporary_flags(request, next=True):
            with temporary_flags(request, flow=False):
                assert request.waffles['flow'] == [False, False]
            assert 'flow' not in request.waffles
            assert request.waffles['next'] == [True, False]

        assert 'next' not in request.waffles

    def test_inner_commit_hands_selection_to_outer(self):
        request = get()

        with temporary_flags(request, next=True) as outer:
            with temporary_flags(request, flow=False) as inner:
                inner.commit()
            # Inner exit alone does not finalize: the outer scope now owns
            # the selection and it is still active.
            assert request.waffles['flow'] == [False, False]
            assert 'flow' in outer.selections

        # The outer scope was not committed, so everything is withdrawn.
        assert 'next' not in request.waffles
        assert 'flow' not in request.waffles

    def test_commit_without_parent_makes_selection_permanent(self):
        request = get()

        with temporary_flags(request, next=True) as scope:
            scope.commit()

        assert request.waffles['next'] == [True, False]
        response = process_response(request)
        assert response.cookies['dwf_next'].value == 'True'

    def test_committed_inner_reverted_when_outer_withdraws(self):
        request = get()
        set_flag(request, 'next', False)

        with temporary_flags(request, next=True):
            with temporary_flags(request, flow=True) as inner:
                inner.commit()

        assert request.waffles['next'] == [False, False]
        assert 'flow' not in request.waffles

    def test_committed_outer_keeps_committed_inner(self):
        request = get()

        with temporary_flags(request, next=True) as outer:
            with temporary_flags(request, flow=False) as inner:
                inner.commit()
            outer.commit()

        assert request.waffles['next'] == [True, False]
        assert request.waffles['flow'] == [False, False]

    def test_uncommitted_inner_reverts_even_if_outer_commits(self):
        request = get()

        with temporary_flags(request, next=True) as outer:
            with temporary_flags(request, flow=False):
                pass
            outer.commit()

        assert request.waffles['next'] == [True, False]
        assert 'flow' not in request.waffles

    def test_introspection(self):
        request = get()
        set_flag(request, 'next', False)
        scope = temporary_flags(request, next=True, other=None)

        assert not scope.committed
        assert not scope.finalized
        assert scope.restored is None

        with scope:
            assert scope.selections == {
                'next': [True, False],
                'other': [None, False],
            }

        assert scope.finalized
        assert not scope.committed
        assert scope.restored == {'next': [False, False], 'other': None}
        assert request.waffles['next'] == [False, False]
        assert 'other' not in request.waffles

    def test_accepts_mapping_and_session_only(self):
        request = get()

        with temporary_flags(request, {'my-flag': True}, session_only=True):
            assert request.waffles['my-flag'] == [True, True]

        assert 'my-flag' not in request.waffles

    def test_cannot_be_reentered(self):
        request = get()
        scope = temporary_flags(request, next=True)

        with scope:
            pass

        with self.assertRaises(RuntimeError):
            with scope:
                pass

    def test_flag_is_active_reads_temporary_value(self):
        waffle.get_waffle_flag_model().objects.create(name='myflag', percent='99.9')
        request = get()
        request.COOKIES['dwf_myflag'] = 'True'

        assert waffle.flag_is_active(request, 'myflag')
        assert request.waffles['myflag'] == [True, False]

        with temporary_flags(request, myflag=False):
            assert not waffle.flag_is_active(request, 'myflag')

        assert waffle.flag_is_active(request, 'myflag')
        response = process_response(request)
        assert response.cookies['dwf_myflag'].value == 'True'

    def test_preview_scenario(self):
        # The main flow settles on next=False; a preview temporarily reads
        # next=True but exits early, leaving the main flow and the response
        # untouched.
        waffle.get_waffle_flag_model().objects.create(name='next', percent='99.9')
        request = get()
        request.COOKIES['dwf_next'] = 'False'
        assert not waffle.flag_is_active(request, 'next')
        assert request.waffles['next'] == [False, False]

        with self.assertRaises(LookupError):
            with temporary_flags(request, next=True):
                assert waffle.flag_is_active(request, 'next')
                raise LookupError('missing sample')

        assert not waffle.flag_is_active(request, 'next')
        response = process_response(request)
        assert response.cookies['dwf_next'].value == 'False'

    def test_set_flag_still_permanent(self):
        request = get()
        set_flag(request, 'next', True, session_only=True)

        assert request.waffles['next'] == [True, True]
        response = process_response(request)
        assert response.cookies['dwf_next'].value == 'True'

    def test_scope_is_a_flag_scope(self):
        request = get()
        assert isinstance(temporary_flags(request, next=True), FlagScope)

from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group
from django.test import RequestFactory
from django.test.utils import override_settings

import waffle
from test_app.models import Company, CompanyAwareFlag
from waffle.explanation import (
    DECIDING_STATUSES,
    RULE_DEFAULT,
    RULE_EVERYONE,
    RULE_LANGUAGE,
    RULE_OVERRIDE,
    RULE_PERCENT,
    RULE_TESTING,
    RULE_USER,
    STATUS_DENIED,
    STATUS_EXISTING_ALLOCATION,
    STATUS_MATCHED,
    STATUS_NO_PROVIDER,
    STATUS_NOT_RUN,
    STATUS_REJECTED,
    STATUS_SKIPPED,
)
from waffle.tests.base import TestCase


def get(**data):
    request = RequestFactory().get('/foo', data=data)
    request.user = AnonymousUser()
    return request


class FlagExplanationTests(TestCase):
    def flag(self, name='myflag', **kwargs):
        return waffle.get_waffle_flag_model().objects.create(name=name, **kwargs)

    def test_language_wins_before_percent_and_skips_group_provider(self):
        self.flag(languages='fr', percent='20.0')
        request = get()
        request.LANGUAGE_CODE = 'fr'

        with mock.patch.object(
            waffle.get_waffle_flag_model(), '_get_group_ids'
        ) as group_provider, mock.patch.object(
            waffle.get_waffle_flag_model(), '_get_user_ids'
        ) as user_provider:
            explanation = waffle.explain_flag(request, 'myflag')

        assert explanation.active is True
        assert explanation.winning_rule == RULE_LANGUAGE
        assert explanation.result(RULE_LANGUAGE).status == STATUS_MATCHED
        assert group_provider.call_count == 0
        assert user_provider.call_count == 0
        # The 20% rollout is never reached, so no sampling marker is written.
        percent = explanation.result(RULE_PERCENT)
        assert percent.status == STATUS_SKIPPED
        assert not hasattr(request, 'waffles')

    def test_second_read_returns_same_explanation_without_calling_providers(self):
        self.flag(languages='fr', percent='20.0')
        request = get()
        request.LANGUAGE_CODE = 'fr'

        first = waffle.explain_flag(request, 'myflag')
        with mock.patch.object(
            waffle.get_waffle_flag_model(), '_get_group_ids'
        ) as group_provider:
            second = waffle.explain_flag(request, 'myflag')

        assert second is first
        assert second.reused is True
        assert group_provider.call_count == 0

    def test_unconfigured_language_falls_through_and_records_later_checks(self):
        self.flag(languages='fr', percent='20.0')
        request = get()
        request.LANGUAGE_CODE = 'de'

        explanation = waffle.explain_flag(request, 'myflag')

        language = explanation.result(RULE_LANGUAGE)
        assert language.status == STATUS_REJECTED
        assert language.evaluated
        percent = explanation.result(RULE_PERCENT)
        # No stored allocation exists, so the random draw never actually runs.
        assert percent.status == STATUS_NOT_RUN
        assert percent.provider_called is False
        assert explanation.winning_rule == RULE_DEFAULT
        assert explanation.active is False

    def test_distinct_allocation_no_provider_and_explicit_opt_out(self):
        # Existing allocation: a stored cookie decision is reused as-is.
        allocated = self.flag(name='allocated', percent='50.0')
        request = get()
        request.COOKIES['dwf_allocated'] = 'False'
        allocation = waffle.explain_flag(request, 'allocated').result(RULE_PERCENT)
        assert allocation.status == STATUS_EXISTING_ALLOCATION
        assert allocation.value is False
        assert allocation.detail['source'] == 'cookie'

        # No provider: percent rollout is not configured at all.
        self.flag(name='norule')
        no_provider = waffle.explain_flag(get(), 'norule').result(RULE_PERCENT)
        assert no_provider.status == STATUS_NO_PROVIDER

        # Explicit opt-out: everyone=False denies even with an on cookie.
        self.flag(name='optout', everyone=False, percent='50.0')
        optout_request = get()
        optout_request.COOKIES['dwf_optout'] = 'True'
        optout = waffle.explain_flag(optout_request, 'optout')
        assert optout.winning_rule == RULE_EVERYONE
        assert optout.result(RULE_EVERYONE).status == STATUS_DENIED
        assert optout.result(RULE_PERCENT).status == STATUS_SKIPPED
        assert optout.active is False

    def test_explanations_are_isolated_per_flag(self):
        self.flag(name='alpha', languages='fr')
        self.flag(name='beta', percent='50.0')
        request = get()
        request.LANGUAGE_CODE = 'fr'

        alpha = waffle.explain_flag(request, 'alpha')
        beta = waffle.explain_flag(request, 'beta')

        assert alpha.flag_name == 'alpha'
        assert beta.flag_name == 'beta'
        assert alpha.result(RULE_LANGUAGE).status == STATUS_MATCHED
        assert beta.result(RULE_LANGUAGE).status == STATUS_NO_PROVIDER
        assert request.waffle_explanations['alpha'] is alpha
        assert request.waffle_explanations['beta'] is beta

    def test_control_group_allocation_is_identified_as_decided(self):
        self.flag(percent='50.0')
        request = get()
        # Simulate a previous rollout that placed this request in the off group.
        request.waffles = {'myflag': [False, False]}

        explanation = waffle.explain_flag(request, 'myflag')

        percent = explanation.result(RULE_PERCENT)
        assert percent.status == STATUS_EXISTING_ALLOCATION
        assert percent.value is False
        assert explanation.winning_rule == RULE_PERCENT
        assert explanation.has_existing_allocation
        assert explanation.computed is True

        # Re-reading must not roll the dice again.
        with mock.patch('waffle.models.random') as random_module:
            again = waffle.explain_flag(request, 'myflag')
        assert again is explanation
        assert random_module.uniform.call_count == 0

    def test_trial_then_confirmed_region_records_traversed_and_unrun_rules(self):
        group = Group.objects.create(name='beta')
        user = get_user_model().objects.create(username='region-user')
        flag = self.flag(percent='20.0')
        flag.groups.add(group)
        request = get()
        request.user = user

        explanation = waffle.explain_flag(request, 'myflag')

        assert explanation.result(RULE_USER).evaluated
        assert explanation.result(RULE_USER).status == STATUS_REJECTED
        # The user/group provider was really consulted.
        assert explanation.result(RULE_USER).provider_called is True
        percent = explanation.result(RULE_PERCENT)
        assert percent.status == STATUS_NOT_RUN
        assert percent.provider_called is False
        assert explanation.winning_rule == RULE_DEFAULT

    def test_existing_allocation_uses_stored_record_not_current_percentage(self):
        flag = self.flag(percent='50.0')
        request = get()
        request.COOKIES['dwf_myflag'] = 'True'

        first = waffle.explain_flag(request, 'myflag')
        assert first.result(RULE_PERCENT).status == STATUS_EXISTING_ALLOCATION
        assert first.result(RULE_PERCENT).value is True

        # Changing the configured percentage must not change the stored answer.
        flag.percent = '1.0'
        flag.save()
        second = waffle.explain_flag(request, 'myflag')
        assert second is first
        assert second.result(RULE_PERCENT).detail['source'] == 'cookie'
        assert second.active is True

    def test_temporary_override_then_withdrawal_keeps_earlier_decision(self):
        self.flag(testing=True)
        on_request = get(dwft_myflag='1')
        on_explanation = waffle.explain_flag(on_request, 'myflag')
        assert on_explanation.winning_rule == RULE_TESTING
        assert on_explanation.active is True

        # The cached explanation keeps the formal decision even after the
        # temporary control is withdrawn from the request.
        on_request.GET._mutable = True
        del on_request.GET['dwft_myflag']
        cached = waffle.explain_flag(on_request, 'myflag')
        assert cached is on_explanation
        assert cached.active is True
        assert cached.reused is True

    def test_boolean_client_does_not_read_extra_conditions(self):
        self.flag(languages='fr')
        request = get()
        request.LANGUAGE_CODE = 'de'

        assert waffle.flag_is_active(request, 'myflag') is False
        # A plain boolean lookup never builds an explanation.
        assert not hasattr(request, 'waffle_explanations')

    def test_explaining_does_not_block_later_boolean_rollout(self):
        self.flag(percent='50.0')
        request = get()

        explanation = waffle.explain_flag(request, 'myflag')
        assert explanation.result(RULE_PERCENT).status == STATUS_NOT_RUN
        assert not hasattr(request, 'waffles')

        # A subsequent real evaluation still performs its normal rollout.
        with mock.patch('waffle.models.random.uniform', return_value='10'):
            assert waffle.flag_is_active(request, 'myflag') is True
        assert request.waffles['myflag'][0] is True

    @override_settings(WAFFLE_OVERRIDE=True)
    def test_querystring_override_decides_and_skips_later_rules(self):
        self.flag(languages='fr', percent='50.0')
        request = get(myflag='1')

        explanation = waffle.explain_flag(request, 'myflag')

        assert explanation.winning_rule == RULE_OVERRIDE
        assert explanation.active is True
        assert explanation.result(RULE_LANGUAGE).status == STATUS_SKIPPED
        assert explanation.result(RULE_PERCENT).status == STATUS_SKIPPED

    def test_everyone_false_is_distinct_from_no_provider(self):
        self.flag(everyone=False)
        explanation = waffle.explain_flag(get(), 'myflag')

        assert explanation.result(RULE_EVERYONE).status == STATUS_DENIED
        assert explanation.winning_rule == RULE_EVERYONE
        assert explanation.active is False

    def test_missing_flag_uses_default_without_creating_it(self):
        explanation = waffle.explain_flag(get(), 'absent')

        assert explanation.winning_rule == RULE_DEFAULT
        assert explanation.active is False
        assert not waffle.get_waffle_flag_model().objects.filter(name='absent').exists()

    def test_rejected_and_skipped_lists_partition_the_remaining_rules(self):
        group = Group.objects.create(name='g')
        user = get_user_model().objects.create(username='u')
        flag = self.flag(languages='fr', percent='50.0')
        flag.groups.add(group)
        request = get()
        request.user = user
        request.LANGUAGE_CODE = 'de'

        explanation = waffle.explain_flag(request, 'myflag')

        rejected = {result.rule for result in explanation.rejected_rules}
        skipped = {result.rule for result in explanation.skipped_rules}
        checked = {result.rule for result in explanation.checked_rules}
        assert RULE_LANGUAGE in rejected
        assert RULE_USER in rejected
        assert RULE_PERCENT in rejected  # not_run is still a checked rule
        assert not rejected.intersection(skipped)
        assert checked.isdisjoint(skipped)

    def test_explanation_to_dict_is_serializable(self):
        self.flag(languages='fr')
        request = get()
        request.LANGUAGE_CODE = 'fr'

        data = waffle.explain_flag(request, 'myflag').to_dict()

        assert data['winning_rule'] == RULE_LANGUAGE
        assert data['active'] is True
        assert all(isinstance(rule, dict) for rule in data['rules'])

    def test_deciding_statuses_cover_winners(self):
        self.flag(everyone=True)
        explanation = waffle.explain_flag(get(), 'myflag')
        winner = explanation.result(explanation.winning_rule)
        assert winner.status in DECIDING_STATUSES

    @override_settings(
        WAFFLE_FLAG_MODEL="test_app.CompanyAwareFlag",
        AUTH_USER_MODEL="test_app.CompanyUser",
    )
    def test_custom_flag_model_still_explains(self):
        company = Company.objects.create(name='Acme')
        flag = CompanyAwareFlag.objects.create(name='myflag', superusers=True)
        flag.companies.add(company)

        request = get()
        request.user = get_user_model()(username='acme', company=company)

        explanation = waffle.explain_flag(request, 'myflag')

        assert waffle.get_waffle_flag_model() is CompanyAwareFlag
        assert explanation.winning_rule == RULE_USER
        assert explanation.active is True
        assert explanation.result(RULE_USER).provider_called is True

    @override_settings(
        WAFFLE_FLAG_MODEL="test_app.CompanyAwareFlag",
        AUTH_USER_MODEL="test_app.CompanyUser",
    )
    def test_custom_flag_model_rejection_still_traces_providers(self):
        matched_company = Company.objects.create(name='Acme')
        other_company = Company.objects.create(name='Other')
        flag = CompanyAwareFlag.objects.create(name='myflag')
        flag.companies.add(matched_company)

        request = get()
        request.user = get_user_model()(username='outsider', company=other_company)

        explanation = waffle.explain_flag(request, 'myflag')

        assert explanation.active is False
        assert explanation.result(RULE_USER).status == STATUS_REJECTED
        # The custom company provider was genuinely consulted once.
        assert explanation.result(RULE_USER).provider_called is True

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from localflavor.ca.forms import CAPostalCodeField
from localflavor.gb.forms import GBPostcodeField
from localflavor.generic.forms import PostalCodeField, RegionalPostalCodeField
from localflavor.generic.postal import (
    AddressApplication,
    AddressBook,
    PostalCodeRegistry,
    PostalRule,
    PostalRuleSet,
    REVIEW,
    VALID,
    default_postal_rules,
    evaluate_postal_code,
    make_address,
)
from localflavor.us.forms import USZipCodeField


def normalizer(field_class):
    def normalize(value):
        return field_class(required=False).clean(value)

    return normalize


def build_rules(*, ca_version='ca-1', ca_default=None, us_version='us-1'):
    rules = PostalRuleSet([
        PostalRule('CA', ca_version, normalizer(CAPostalCodeField), 'Canadian postal code.'),
        PostalRule('GB', 'gb-1', normalizer(GBPostcodeField), 'British postcode.'),
        PostalRule('US', us_version, normalizer(USZipCodeField), 'U.S. ZIP code.'),
    ], defaults={'CA': ca_default or ca_version, 'GB': 'gb-1', 'US': us_version})
    return rules


class PostalDecisionTests(SimpleTestCase):

    def test_standard_rules_normalize_each_region_independently(self):
        rules = default_postal_rules()
        ca = evaluate_postal_code('CA', 'k1a0b1', rules)
        gb = evaluate_postal_code('GB', 'sw1a1aa', rules)
        us = evaluate_postal_code('US', ' 12345 ', rules)

        self.assertEqual((ca.normalized, ca.rule_version, ca.status), ('K1A 0B1', 'ca-1', VALID))
        self.assertEqual((gb.normalized, gb.rule_version, gb.status), ('SW1A 1AA', 'gb-1', VALID))
        self.assertEqual((us.normalized, us.rule_version, us.status), ('12345', 'us-1', VALID))

    def test_unknown_region_stays_in_review_without_using_a_default(self):
        rules = build_rules()
        rules.default_region = 'US'

        decision = evaluate_postal_code('XK', '12345', rules)

        self.assertEqual(decision.status, REVIEW)
        self.assertIsNone(decision.rule_version)
        self.assertIsNone(decision.normalized)
        self.assertIn('XK', decision.message)

    def test_business_equivalent_value_reuses_the_earlier_decision(self):
        rules = build_rules()
        previous = evaluate_postal_code(
            'CA', 'k1a0b1', rules, version='ca-1', submission_id='original-fill',
        )

        decision = evaluate_postal_code(
            'CA', 'K1A 0B1', rules, previous=previous, submission_id='later-edit',
        )

        self.assertIs(decision, previous)
        self.assertEqual(decision.raw_input, 'k1a0b1')
        self.assertEqual(decision.submission_id, 'original-fill')

    def test_custom_rule_uses_its_own_version(self):
        rules = build_rules(ca_version='ca-2')
        decision = evaluate_postal_code('CA', 'k1a0b1', rules)

        self.assertEqual(decision.rule_version, 'ca-2')
        self.assertEqual(decision.normalized, 'K1A 0B1')

    def test_single_rule_version_can_be_resolved_without_a_default(self):
        rules = PostalRuleSet([
            PostalRule('CA', 'ca-1', normalizer(CAPostalCodeField)),
        ])

        decision = evaluate_postal_code('CA', 'k1a0b1', rules)
        rules.set_default('CA')

        self.assertEqual(decision.rule_version, 'ca-1')
        self.assertEqual(rules.resolve('CA').version, 'ca-1')


class AddressApplicationTests(SimpleTestCase):

    def setUp(self):
        self.rules = build_rules()
        self.recipient = make_address(
            'recipient', 'CA', 'k1a0b1', rules=self.rules,
            submission_id='original-fill', details={'city': 'Ottawa', 'line1': '1 Main St'},
        )
        self.sender = make_address(
            'sender', 'CA', 'm5v3a8', rules=self.rules,
            submission_id='original-fill', details={'city': 'Toronto'},
        )
        self.application = AddressApplication(
            self.recipient, self.sender, notes='leave at door', rules=self.rules,
            default_region='CA', application_id='application-1',
        )

    def test_notes_only_keeps_the_accepted_ca_decision_after_default_changes(self):
        before = self.application.recipient.postal
        self.application.default_region = 'US'

        result = self.application.update_notes('call on arrival')

        self.assertTrue(result.committed)
        self.assertEqual(self.application.notes, 'call on arrival')
        self.assertEqual(self.application.recipient.postal, before)
        self.assertEqual(self.application.recipient.postal.raw_input, 'k1a0b1')
        self.assertEqual(self.application.recipient.postal.normalized, 'K1A 0B1')
        self.assertEqual(self.application.recipient.postal.rule_version, 'ca-1')
        self.assertIn('Canadian', self.application.recipient.postal.description)
        self.assertFalse(result.rule_changes['recipient'])
        self.assertTrue(result.reused['recipient']['reused'])
        self.assertEqual(result.reused['recipient']['rule_version'], 'ca-1')

    def test_explicit_us_switch_without_changing_the_postal_code_is_a_mismatch(self):
        before = self.application.snapshot()

        result = self.application.submit({'recipient': {'region': 'US'}})

        self.assertFalse(result.committed)
        self.assertTrue(result.rule_changes['recipient'])
        self.assertIn('zip code', result.errors['recipient'][0])
        self.assertEqual(self.application.snapshot(), before)
        self.assertEqual(self.application.recipient.postal.normalized, 'K1A 0B1')
        self.assertEqual(self.application.recipient.region, 'CA')

    def test_explicit_region_switch_with_a_new_value_commits_both_input_and_rule(self):
        result = self.application.submit(
            {'recipient': {'region': 'US', 'postal_code': '12345-6789'}},
            submission_id='region-change-1',
        )

        self.assertTrue(result.committed)
        postal = self.application.recipient.postal
        self.assertEqual((postal.region, postal.rule_version, postal.status), ('US', 'us-1', VALID))
        self.assertEqual(postal.raw_input, '12345-6789')
        self.assertEqual(postal.normalized, '12345-6789')
        self.assertEqual(postal.submission_id, 'region-change-1')
        self.assertTrue(result.rule_changes['recipient'])
        self.assertFalse(result.reused['recipient']['reused'])

    def test_recipient_and_sender_can_use_different_rule_versions(self):
        rules = build_rules(ca_version='ca-2', us_version='us-2')
        application = AddressApplication(
            make_address('recipient', 'CA', 'k1a0b1', rules=rules, version='ca-2'),
            make_address('sender', 'US', '12345', rules=rules, version='us-2'),
            rules=rules,
        )

        self.assertEqual(application.recipient.rule_version, 'ca-2')
        self.assertEqual(application.sender.rule_version, 'us-2')
        self.assertEqual(application.recipient.postal_code, 'K1A 0B1')
        self.assertEqual(application.sender.postal_code, '12345')

    def test_before_and_after_are_part_of_the_same_submission(self):
        result = self.application.submit(
            {'recipient': {'region': 'US', 'postal_code': '12345'}},
            submission_id='submission-1',
        )

        self.assertTrue(result.committed)
        self.assertEqual(result.before['recipient']['region'], 'CA')
        self.assertEqual(result.after['recipient']['region'], 'US')
        self.assertEqual(result.after['recipient']['postal']['submission_id'], 'submission-1')
        self.assertEqual(result.after['recipient']['postal']['raw_input'], '12345')
        self.assertEqual(result.after['recipient']['postal']['normalized'], '12345')

    def test_failed_sender_change_does_not_commit_unrelated_recipient_fields(self):
        before = self.application.snapshot()

        result = self.application.submit({
            'sender': {'region': 'US'},
            'recipient': {'line2': 'Suite 5'},
        })

        self.assertFalse(result.committed)
        self.assertIn('sender', result.errors)
        self.assertEqual(self.application.snapshot(), before)
        self.assertEqual(self.application.recipient.detail('line2'), None)

    def test_corrected_sender_keeps_the_recipient_decision_and_explains_reuse(self):
        failed = self.application.submit({
            'sender': {'region': 'US'},
            'recipient': {'line2': 'Suite 5'},
        })
        self.assertFalse(failed.committed)

        result = self.application.submit(
            {'sender': {'region': 'US', 'postal_code': '10001'}},
            submission_id='correction-1',
        )

        self.assertTrue(result.committed)
        self.assertEqual(self.application.sender.region, 'US')
        self.assertEqual(self.application.sender.postal.rule_version, 'us-1')
        self.assertEqual(self.application.recipient.region, 'CA')
        self.assertEqual(self.application.recipient.postal.rule_version, 'ca-1')
        self.assertEqual(self.application.recipient.postal.submission_id, 'original-fill')
        self.assertFalse(result.rule_changes['recipient'])
        self.assertTrue(result.rule_changes['sender'])
        self.assertTrue(result.reused['recipient']['reused'])
        self.assertEqual(result.reused['recipient']['rule_version'], 'ca-1')
        self.assertIn('line1', result.reused['recipient']['detail_fields'])

    def test_same_region_migration_does_not_look_like_a_region_change(self):
        rules = build_rules()
        application = AddressApplication(
            make_address('recipient', 'CA', 'k1a0b1', rules=rules, version='ca-1'),
            make_address('sender', 'US', '12345', rules=rules, version='us-1'),
            rules=rules,
        )
        rules.register(PostalRule(
            'CA', 'ca-2', normalizer(CAPostalCodeField), 'Canadian postal code, whitespace migration.',
        ))
        rules.set_default('CA', 'ca-2')

        result = application.submit({'recipient': {'region': 'CA', 'postal_code': 'K1A 0B1'}})

        self.assertTrue(result.committed)
        self.assertFalse(result.rule_changes['recipient'])
        self.assertEqual(application.recipient.postal.rule_version, 'ca-1')
        self.assertEqual(application.recipient.postal.raw_input, 'k1a0b1')


class AddressBookTests(SimpleTestCase):

    def test_batch_note_edit_reports_which_row_changed_the_rule(self):
        rules = build_rules()
        first = AddressApplication(
            make_address('recipient', 'CA', 'k1a0b1', rules=rules),
            make_address('sender', 'CA', 'm5v3a8', rules=rules),
            rules=rules, application_id='first',
        )
        second = AddressApplication(
            make_address('recipient', 'CA', 'k1a0b1', rules=rules),
            make_address('sender', 'CA', 'm5v3a8', rules=rules),
            rules=rules, application_id='second',
        )
        failed = AddressApplication(
            make_address('recipient', 'CA', 'k1a0b1', rules=rules),
            make_address('sender', 'CA', 'm5v3a8', rules=rules),
            rules=rules, application_id='failed',
        )
        book = AddressBook([first, second, failed])

        result = book.update_notes([
            {'application_id': 'first', 'notes': 'first note'},
            {
                'application_id': 'second',
                'notes': 'second note',
                'changes': {'recipient': {'region': 'US', 'postal_code': '10001'}},
            },
            {
                'application_id': 'failed',
                'notes': 'failed note',
                'changes': {'recipient': {'region': 'US'}},
            },
        ])

        self.assertEqual(
            [update.rule_changed for update in result.updates],
            [False, True, True],
        )
        self.assertEqual(result.rule_changed_ids, ('second', 'failed'))
        self.assertEqual(result.failed_ids, ('failed',))
        self.assertEqual(first.notes, 'first note')
        self.assertEqual(second.notes, 'second note')
        self.assertEqual(failed.notes, '')


class RegionalPostalCodeFieldTests(SimpleTestCase):

    def test_field_delegates_to_the_selected_region(self):
        field = RegionalPostalCodeField(region='CA')
        self.assertIs(PostalCodeField, RegionalPostalCodeField)

        self.assertEqual(field.clean('k1a0b1'), 'K1A 0B1')
        self.assertEqual(field.last_decision.raw_input, 'k1a0b1')
        self.assertEqual(field.last_decision.rule_version, 'ca-1')

    def test_field_rejects_a_switch_that_does_not_match_the_new_region(self):
        previous = make_address('recipient', 'CA', 'k1a0b1').postal
        field = RegionalPostalCodeField(region='US')

        with self.assertRaises(ValidationError):
            field.clean_for_update(
                'k1a0b1', previous=previous, region='US', region_changed=True,
            )

        self.assertEqual(field.last_decision.region, 'US')
        self.assertEqual(field.last_decision.status, 'mismatch')

    def test_field_reuses_an_equivalent_same_region_decision(self):
        previous = make_address('recipient', 'CA', 'k1a0b1').postal
        field = RegionalPostalCodeField(region='CA')

        self.assertEqual(
            field.clean_for_update('K1A 0B1', previous=previous, region='CA', region_changed=True),
            'K1A 0B1',
        )
        self.assertIs(field.last_decision, previous)
        self.assertFalse(field.last_decision.explicit_region_change)

    def test_field_handles_none_like_a_normal_char_field(self):
        field = RegionalPostalCodeField(region='CA', required=False, empty_value=None)
        self.assertIsNone(field.clean(None))

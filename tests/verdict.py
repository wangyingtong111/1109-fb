#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
#  tests/verdict.py
#
#  Redistribution and use in source and binary forms, with or without
#  modification, are permitted provided that the following conditions are
#  met:
#
#  * Redistributions of source code must retain the above copyright
#    notice, this list of conditions and the following disclaimer.
#  * Redistributions in binary form must reproduce the above
#    copyright notice, this list of conditions and the following disclaimer
#    in the documentation and/or other materials provided with the
#    distribution.
#  * Neither the name of the project nor the names of its
#    contributors may be used to endorse or promote products derived from
#    this software without specific prior written permission.
#
#  THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
#  "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
#  LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
#  A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
#  OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
#  SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
#  LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
#  DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
#  THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
#  (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
#  OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
#

import threading
import unittest
import warnings

import rule_engine.engine as engine
import rule_engine.errors as errors

__all__ = (
        'VerdictAccessTraceTests',
        'VerdictBatchTests',
        'VerdictLogicTests',
        'VerdictReasonTests',
        'VerdictResultTests',
)


class VerdictResultTests(unittest.TestCase):
    def test_match(self):
        rule = engine.Rule("region == 'east'")
        result = rule.inspect({'region': 'east'})
        self.assertIs(result.verdict, engine.Verdict.MATCH)
        self.assertTrue(result.matches)
        self.assertFalse(result.undetermined)
        self.assertEqual(result.value, True)
        self.assertEqual(result.reasons, ())

    def test_definite_no_match(self):
        rule = engine.Rule("region == 'east'")
        result = rule.inspect({'region': 'west'})
        self.assertIs(result.verdict, engine.Verdict.NO_MATCH)
        self.assertFalse(result.matches)
        self.assertFalse(result.undetermined)
        self.assertEqual(result.value, False)
        self.assertEqual(result.reasons, ())

    def test_indeterminate_value_is_undefined(self):
        rule = engine.Rule("region == 'east'")
        result = rule.inspect({})
        self.assertIs(result.verdict, engine.Verdict.INDETERMINATE)
        self.assertTrue(result.undetermined)
        self.assertFalse(result.matches)
        self.assertIs(result.value, errors.UNDEFINED)
        self.assertEqual(len(result.reasons), 1)

    def test_boolean_api_is_unchanged(self):
        rule = engine.Rule("region == 'east'")
        self.assertTrue(rule.matches({'region': 'east'}))
        self.assertFalse(rule.matches({'region': 'west'}))
        with self.assertRaises(errors.SymbolResolutionError):
            rule.matches({})
        self.assertEqual(list(rule.filter(({'region': 'east'}, {'region': 'west'}, {'region': 'east'}))),
                         [{'region': 'east'}, {'region': 'east'}])

    def test_hard_error_still_raises(self):
        # untyped operands parse, but an ordered comparison of a string against a number fails at evaluation time
        rule = engine.Rule('a > b')
        with self.assertRaises(errors.EvaluationError):
            rule.inspect({'a': 'x', 'b': 1})


class VerdictLogicTests(unittest.TestCase):
    RULE_TEXT = "limit > 0 and region == 'east'"

    def test_guard_false_short_circuits_without_reading_missing_operand(self):
        # limit == 0 decides the conjunction; region is absent but must never be read or reported
        result = engine.Rule(self.RULE_TEXT).inspect({'limit': 0})
        self.assertIs(result.verdict, engine.Verdict.NO_MATCH)
        self.assertEqual(result.reasons, ())
        self.assertEqual([access.name for access in result.accesses], ['limit'])

    def test_guard_true_with_missing_operand_is_indeterminate(self):
        result = engine.Rule(self.RULE_TEXT).inspect({'limit': 3})
        self.assertIs(result.verdict, engine.Verdict.INDETERMINATE)
        self.assertEqual([reason.name for reason in result.reasons], ['region'])
        self.assertEqual([access.name for access in result.accesses], ['limit'])

    def test_complete_record_matches(self):
        result = engine.Rule(self.RULE_TEXT).inspect({'limit': 5, 'region': 'east'})
        self.assertIs(result.verdict, engine.Verdict.MATCH)

    def test_or_independently_satisfied_disjunct_decides(self):
        rule = engine.Rule("flag == true or region == 'east'")
        # the first disjunct is true even though the second references an absent symbol
        result = rule.inspect({'flag': True})
        self.assertIs(result.verdict, engine.Verdict.MATCH)
        self.assertEqual(result.reasons, ())
        self.assertEqual([access.name for access in result.accesses], ['flag'])

    def test_or_false_disjunct_with_missing_other_is_indeterminate(self):
        rule = engine.Rule("flag == true or region == 'east'")
        result = rule.inspect({'flag': False})
        self.assertIs(result.verdict, engine.Verdict.INDETERMINATE)
        self.assertEqual([reason.name for reason in result.reasons], ['region'])

    def test_or_both_false_is_definite(self):
        rule = engine.Rule("flag == true or region == 'east'")
        result = rule.inspect({'flag': False, 'region': 'west'})
        self.assertIs(result.verdict, engine.Verdict.NO_MATCH)

    def test_and_both_indeterminate_merges_reasons(self):
        rule = engine.Rule("a == 1 and b == 2")
        result = rule.inspect({})
        self.assertIs(result.verdict, engine.Verdict.INDETERMINATE)
        self.assertEqual([reason.name for reason in result.reasons], ['a', 'b'])

    def test_not_propagates_indeterminate(self):
        rule = engine.Rule("not region == 'east'")
        self.assertIs(rule.inspect({}).verdict, engine.Verdict.INDETERMINATE)
        self.assertIs(rule.inspect({'region': 'west'}).verdict, engine.Verdict.MATCH)
        self.assertIs(rule.inspect({'region': 'east'}).verdict, engine.Verdict.NO_MATCH)

    def test_ternary_skips_unselected_branch(self):
        rule = engine.Rule('flag ? region : other')
        # condition true: only region is selected; the absent other must not be read
        result = rule.inspect({'flag': True})
        self.assertIs(result.verdict, engine.Verdict.INDETERMINATE)
        self.assertEqual([reason.name for reason in result.reasons], ['region'])
        # condition false: only other is selected
        result = rule.inspect({'flag': False, 'other': 'x'})
        self.assertIs(result.verdict, engine.Verdict.MATCH)


class VerdictReasonTests(unittest.TestCase):
    def test_missing_symbol_reason_keeps_original_error_and_location(self):
        rule = engine.Rule('region')
        result = rule.inspect({})
        reason = result.reasons[0]
        self.assertEqual(reason.name, 'region')
        self.assertEqual(reason.node, 'SymbolExpression')
        self.assertIsInstance(reason.error, errors.SymbolResolutionError)
        self.assertEqual(reason.error.symbol_name, 'region')
        self.assertIn('region', str(reason))

    def test_missing_mapping_key_reason(self):
        rule = engine.Rule("data['region'] == 'east'")
        result = rule.inspect({'data': {'limit': 3}})
        self.assertIs(result.verdict, engine.Verdict.INDETERMINATE)
        reason = result.reasons[0]
        self.assertEqual(reason.name, 'region')
        self.assertEqual(reason.node, 'GetItemExpression')
        self.assertIsInstance(reason.error, errors.LookupError)

    def test_missing_attribute_reason(self):
        rule = engine.Rule('data.region')
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', category=errors.MappingAttributeLookupDeprecation)
            result = rule.inspect({'data': {'limit': 3}})
        self.assertIs(result.verdict, engine.Verdict.INDETERMINATE)
        self.assertEqual(result.reasons[0].name, 'region')
        self.assertEqual(result.reasons[0].node, 'GetAttributeExpression')

    def test_unknown_field_vs_format_failure_have_distinct_origins(self):
        # unknown business field -> SymbolResolutionError carried as a reason
        missing = engine.Rule('region').inspect({})
        self.assertIsInstance(missing.reasons[0].error, errors.SymbolResolutionError)
        # input format failure is a hard error, never converted into an indeterminate verdict
        with self.assertRaises(errors.FunctionCallError):
            engine.Rule('$parse_float(value)').inspect({'value': 'not-a-number'})

    def test_default_value_keeps_boolean_semantics_and_is_traced(self):
        context = engine.Context(default_value='west')
        rule = engine.Rule("region == 'east'", context=context)
        # existing boolean semantics: the default applies and there is no exception
        self.assertFalse(rule.matches({}))
        result = rule.inspect({})
        self.assertIs(result.verdict, engine.Verdict.NO_MATCH)
        self.assertEqual(result.reasons, ())
        self.assertEqual(result.accesses, (engine.AccessTrace(name='region', source='default'),))

    def test_local_assignment_supplies_the_name_without_a_missing_reason(self):
        # word comes from the comprehension's assignment scope, not the input document
        rule = engine.Rule('[word for word in words if word == word]')
        result = rule.inspect({'words': ('a', 'b')})
        self.assertIs(result.verdict, engine.Verdict.MATCH)
        self.assertEqual(result.reasons, ())
        sources = {access.name: access.source for access in result.accesses}
        self.assertEqual(sources.get('words'), 'input')
        self.assertEqual(sources.get('word'), 'assignment')

    def test_missing_iterable_is_indeterminate(self):
        rule = engine.Rule('[word for word in words]')
        result = rule.inspect({})
        self.assertIs(result.verdict, engine.Verdict.INDETERMINATE)
        self.assertEqual(result.reasons[0].name, 'words')

    def test_resend_only_pending_items(self):
        rule = engine.Rule("limit > 0 and region == 'east'")
        records = [{'id': 1, 'limit': 0}, {'id': 2, 'limit': 3}, {'id': 3, 'limit': 5, 'region': 'east'}]
        accepted, rejected, pending = [], [], []
        for thing, result in rule.inspect_all(records):
            if result.matches:
                accepted.append(thing['id'])
            elif result.undetermined:
                pending.append(thing['id'])
            else:
                rejected.append(thing['id'])
        self.assertEqual(accepted, [3])
        self.assertEqual(rejected, [1])
        self.assertEqual(pending, [2])
        # the caller re-sends only the pending item once its missing field is supplied
        rechecked = rule.inspect({'id': 2, 'limit': 3, 'region': 'east'})
        self.assertIs(rechecked.verdict, engine.Verdict.MATCH)


class VerdictAccessTraceTests(unittest.TestCase):
    def test_sources(self):
        rule = engine.Rule("$split(value, ',')")
        result = rule.inspect({'value': 'a,b'})
        sources = {access.name: access.source for access in result.accesses}
        self.assertEqual(sources.get('split'), 'builtin')
        self.assertEqual(sources.get('value'), 'input')

    def test_trace_does_not_cross_short_circuited_branch(self):
        rule = engine.Rule("limit > 0 and region == 'east'")
        result = rule.inspect({'limit': 0})
        self.assertEqual([access.name for access in result.accesses], ['limit'])


class VerdictBatchTests(unittest.TestCase):
    RULE_TEXT = "limit > 0 and region == 'east'"

    def test_inspect_all_yields_pairs_in_order(self):
        rule = engine.Rule(self.RULE_TEXT)
        records = [{'limit': 0}, {'limit': 3}, {'limit': 5, 'region': 'east'}]
        pairs = list(rule.inspect_all(records))
        self.assertEqual([thing for thing, _ in pairs], records)
        self.assertEqual([result.verdict for _, result in pairs], [
                engine.Verdict.NO_MATCH,
                engine.Verdict.INDETERMINATE,
                engine.Verdict.MATCH,
        ])

    def test_inspect_does_not_leave_ternary_state_enabled(self):
        context = engine.Context()
        rule = engine.Rule('region', context=context)
        rule.inspect({})
        self.assertFalse(context._tls.ternary)
        self.assertEqual(context._tls.accesses, [])
        # boolean evaluation afterwards behaves normally and raises on the missing symbol
        with self.assertRaises(errors.SymbolResolutionError):
            rule.matches({})

    def test_inspect_is_thread_local(self):
        context = engine.Context()
        rule = engine.Rule('region', context=context)
        barrier = threading.Barrier(2)
        outcomes = {}

        def reasoned():
            barrier.wait()
            for _ in range(50):
                outcomes['reasoned'] = rule.inspect({'region': 'east'}).verdict

        def boolean():
            barrier.wait()
            for _ in range(50):
                # a missing symbol must keep raising on this thread despite the other thread's ternary mode
                try:
                    rule.matches({})
                except errors.SymbolResolutionError:
                    outcomes['boolean'] = 'raised'
                else:
                    outcomes['boolean'] = 'did-not-raise'

        threads = [threading.Thread(target=reasoned), threading.Thread(target=boolean)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(outcomes['reasoned'], engine.Verdict.MATCH)
        self.assertEqual(outcomes['boolean'], 'raised')
        self.assertFalse(context._tls.ternary)

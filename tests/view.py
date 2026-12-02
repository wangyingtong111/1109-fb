#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
#  tests/view.py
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

import copy
import pickle
import threading
import unittest

import rule_engine
import rule_engine.engine as engine
import rule_engine.errors as errors

__all__ = ('ChainDeriveTests', 'SymbolViewTests', 'SymbolViewSerializationTests', 'RuleSymbolTests')

_DIRECTORY = {'Engineering': 'ENG', 'Sales': 'SALES'}


class SymbolViewTests(unittest.TestCase):
    def test_binding_shorthands(self):
        view = engine.SymbolView({'dept': 'department'})
        self.assertEqual(view.get_binding('dept'), engine.FieldBinding('department'))
        view.bind('code', ('dept_code', _DIRECTORY))
        self.assertEqual(view.get_binding('code'), engine.FieldBinding('dept_code', _DIRECTORY))
        view.bind('typed', 'raw', value_type=rule_engine.DataType.STRING)
        self.assertEqual(view.get_binding('typed').value_type, rule_engine.DataType.STRING)
        self.assertEqual(view.symbols, frozenset(('dept', 'code', 'typed')))

    def test_binding_validation(self):
        view = engine.SymbolView()
        for symbol in ('', None, 1):
            with self.subTest(symbol=symbol):
                with self.assertRaises(ValueError):
                    view.bind(symbol, 'source')
        with self.assertRaises(TypeError):
            view.bind('dept', 1)
        with self.assertRaises(TypeError):
            engine.SymbolView({'dept': engine.FieldBinding('dept', value_type='not-a-type')})

    def test_resolve_translates_directory(self):
        view = engine.SymbolView({'dept': engine.FieldBinding('dept', _DIRECTORY)})
        context = engine.Context()
        self.assertEqual(view.resolve(context.resolver, {'dept': 'ENG'}, 'dept'), 'Engineering')
        # values absent from the directory are passed through unchanged
        self.assertEqual(view.resolve(context.resolver, {'dept': 'OTHER'}, 'dept'), 'OTHER')

    def test_resolve_renames_source(self):
        view = engine.SymbolView({'dept': engine.FieldBinding('dept_code')})
        context = engine.Context()
        self.assertEqual(view.resolve(context.resolver, {'dept_code': 'Engineering'}, 'dept'), 'Engineering')

    def test_binding_source_references_other_typed_field(self):
        # the source key is itself a field with its own type bound; the view reuses the context's interpretation of it
        context = engine.Context()
        view = engine.SymbolView({'dept': engine.FieldBinding('dept_code', _DIRECTORY)})
        derived = engine.make_view_context(context, view)
        self.assertEqual(derived.resolver({'dept_code': 'ENG'}, 'dept'), 'Engineering')
        rule = engine.Rule('dept == "Engineering"', context=derived)
        self.assertTrue(rule.matches({'dept_code': 'ENG'}))
        # the typed source field keeps its author-declared boundary when both are declared up front
        typed = engine.Context(type_resolver={'dept': rule_engine.DataType.STRING, 'dept_code': rule_engine.DataType.STRING})
        typed_derived = engine.make_view_context(typed, view)
        typed_rule = engine.Rule('dept == "Engineering"', context=typed_derived)
        self.assertEqual(typed_rule.statement.expression.left.result_type, rule_engine.DataType.STRING)

    def test_binding_source_can_reference_another_bound_field(self):
        view = engine.SymbolView({
                'dept_code': engine.FieldBinding('raw_code'),
                'dept': engine.FieldBinding('dept_code', _DIRECTORY),
        })
        derived = engine.Chain([('dept == "Engineering"', 'eng')], default_value='default').derive(view)
        thing = {'raw_code': 'ENG'}
        self.assertEqual(derived.context.resolver(thing, 'dept'), 'Engineering')
        self.assertTrue(derived.evaluate(thing) == 'eng')
        with view.trace() as traces:
            derived.evaluate(thing)
        self.assertIn(engine.ResolutionTrace('dept_code', 'raw_code', False), traces)
        self.assertIn(engine.ResolutionTrace('dept', 'dept_code', True), traces)

    def test_unbound_symbol_delegates(self):
        view = engine.SymbolView({'dept': engine.FieldBinding('dept_code')})
        context = engine.Context()
        self.assertEqual(view.resolve(context.resolver, {'port': 22}, 'port'), 22)

    def test_resolve_type_override_and_preservation(self):
        context = engine.Context(type_resolver={'dept': rule_engine.DataType.STRING})
        view = engine.SymbolView({'dept': engine.FieldBinding('dept_code')})
        self.assertEqual(view.resolve_type(context.type_resolver, 'dept'), rule_engine.DataType.STRING)
        view.bind('dept', 'dept_code', value_type=rule_engine.DataType.ARRAY(rule_engine.DataType.STRING))
        self.assertEqual(
                view.resolve_type(context.type_resolver, 'dept'),
                rule_engine.DataType.ARRAY(rule_engine.DataType.STRING)
        )
        # symbols the view does not bind keep the originating type resolver, including its failure mode
        with self.assertRaises(errors.SymbolResolutionError):
            view.resolve_type(context.type_resolver, 'other')
        plain_context = engine.Context()
        self.assertEqual(view.resolve_type(plain_context.type_resolver, 'other'), rule_engine.DataType.UNDEFINED)

    def test_trace_records_sources(self):
        view = engine.SymbolView({'dept': engine.FieldBinding('dept_code', _DIRECTORY)})
        context = engine.Context()
        with view.trace() as traces:
            view.resolve(context.resolver, {'dept_code': 'ENG', 'port': 22}, 'dept')
            view.resolve(context.resolver, {'dept_code': 'ENG', 'port': 22}, 'port')
        self.assertEqual(traces, [
                engine.ResolutionTrace('dept', 'dept_code', True),
                engine.ResolutionTrace('port', 'port', False),
        ])
        # the trace is detached once the block exits
        view.resolve(context.resolver, {'dept_code': 'ENG'}, 'dept')
        self.assertEqual(len(traces), 2)

    def test_missing_source_uses_context_default(self):
        view = engine.SymbolView({'dept': engine.FieldBinding('dept_code')})
        fallback_context = engine.Context(default_value=None)
        derived = engine.make_view_context(fallback_context, view)
        self.assertIsNone(derived.resolver({'port': 1}, 'dept'))
        strict = engine.make_view_context(engine.Context(), view)
        with self.assertRaises(errors.SymbolResolutionError):
            strict.resolver({'port': 1}, 'dept')

    def test_trace_is_isolated_per_thread(self):
        view = engine.SymbolView({'dept': engine.FieldBinding('dept', _DIRECTORY)})
        derived = engine.Chain([('dept == "Engineering"', 'eng')], default_value='default').derive(view)
        results = {}

        def worker(key):
            with view.trace() as traces:
                derived.evaluate({'dept': 'ENG'})
            results[key] = traces

        threads = [threading.Thread(target=worker, args=(key,)) for key in ('a', 'b')]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        for traces in results.values():
            self.assertEqual(traces, [engine.ResolutionTrace('dept', 'dept', True)])


class SymbolViewSerializationTests(unittest.TestCase):
    def test_view_pickle(self):
        view = engine.SymbolView({'dept': engine.FieldBinding('dept', _DIRECTORY)})
        for protocol in range(pickle.HIGHEST_PROTOCOL + 1):
            with self.subTest(protocol=protocol):
                loaded = pickle.loads(pickle.dumps(view, protocol=protocol))
                self.assertEqual(loaded.get_binding('dept'), view.get_binding('dept'))
                context = engine.Context()
                self.assertEqual(loaded.resolve(context.resolver, {'dept': 'ENG'}, 'dept'), 'Engineering')

    def test_view_copy_drops_trace(self):
        view = engine.SymbolView({'dept': engine.FieldBinding('dept', _DIRECTORY)})
        with view.trace() as traces:
            duplicate = copy.deepcopy(view)
        self.assertEqual(traces, [])
        context = engine.Context()
        self.assertEqual(duplicate.resolve(context.resolver, {'dept': 'ENG'}, 'dept'), 'Engineering')


class RuleSymbolTests(unittest.TestCase):
    def test_collects_top_level_symbols(self):
        rule = engine.Rule('dept == "Engineering" and port > 1024')
        self.assertEqual(engine.iter_rule_symbols(rule), frozenset(('dept', 'port')))

    def test_excludes_builtins_and_comprehension_variables(self):
        rule = engine.Rule('all([item for item in dept]) and $re_groups[0] == "x"')
        self.assertEqual(engine.iter_rule_symbols(rule), frozenset(('all', 'dept')))


class ChainDeriveTests(unittest.TestCase):
    def _make_chain(self, **kwargs):
        return engine.Chain([
                ('dept == "Engineering"', 'eng-policy'),
                ('port > 1024', 'high-port'),
        ], default_value='default', **kwargs)

    def test_derive_matches_new_directory_but_keeps_source(self):
        chain = self._make_chain()
        view = engine.SymbolView({'dept': engine.FieldBinding('dept', _DIRECTORY)})
        derived = chain.derive(view)
        self.assertIs(derived.view, view)
        self.assertIsNone(chain.view)
        # the same literal input means the new code matches the derived rule while the name matches the source
        self.assertEqual(derived.evaluate({'dept': 'ENG', 'port': 22}), 'eng-policy')
        self.assertEqual(chain.evaluate({'dept': 'Engineering', 'port': 22}), 'eng-policy')
        # the new code does not match the original, name-based rule and vice versa
        self.assertEqual(chain.evaluate({'dept': 'ENG', 'port': 22}), 'default')
        # values absent from the directory pass through unchanged, so a display name the rule literally compares
        # against keeps matching while an unknown code falls through to the default value
        self.assertEqual(derived.context.resolver({'dept': 'Engineering'}, 'dept'), 'Engineering')
        self.assertEqual(derived.evaluate({'dept': 'UNKNOWN_CODE', 'port': 22}), 'default')

    def test_derive_recompiles_only_affected_rules(self):
        chain = self._make_chain()
        view = engine.SymbolView({'dept': engine.FieldBinding('dept', _DIRECTORY)})
        derived = chain.derive(view)
        self.assertIsNot(derived[0].rule, chain[0].rule)
        self.assertIs(derived[1].rule, chain[1].rule)
        self.assertIsNot(derived.context, chain.context)

    def test_derive_does_not_mutate_source(self):
        chain = self._make_chain()
        original_entries = list(chain)
        chain.derive(engine.SymbolView({'dept': engine.FieldBinding('dept', _DIRECTORY)}))
        self.assertEqual(list(chain), original_entries)
        self.assertIsNone(chain.view)

    def test_bound_rule_keeps_own_context(self):
        bound_context = engine.Context(type_resolver={'dept': rule_engine.DataType.STRING})
        bound_rule = engine.Rule('dept == "Engineering"', context=bound_context)
        chain = engine.Chain([(bound_rule, 'bound'), ('port > 1024', 'shared')])
        derived = chain.derive(engine.SymbolView({'dept': engine.FieldBinding('dept', _DIRECTORY)}))
        self.assertIs(derived[0].rule, bound_rule)
        self.assertIs(derived[0].rule.context, bound_context)
        # the explicitly bound rule keeps interpreting dept as the visible name
        self.assertEqual(derived.evaluate({'dept': 'Engineering', 'port': 1}), 'bound')

    def test_explicit_namespace_rule_keeps_own_resolver(self):
        def custom_resolver(thing, name):
            return thing['ns_' + name]

        namespace_context = engine.Context(resolver=custom_resolver)
        namespace_rule = engine.Rule('dept == "Engineering"', context=namespace_context)
        chain = engine.Chain([(namespace_rule, 'bound'), ('dept == "Engineering"', 'shared')], default_value='default')
        derived = chain.derive(engine.SymbolView({'dept': engine.FieldBinding('dept', _DIRECTORY)}))
        self.assertIs(derived[0].rule, namespace_rule)
        # the namespaced rule reads ns_dept directly and is not translated, while the shared rule uses the view
        self.assertEqual(derived.evaluate({'ns_dept': 'Engineering', 'dept': 'ENG'}), 'bound')
        self.assertEqual(derived.evaluate({'ns_dept': 'nope', 'dept': 'ENG'}), 'shared')

    def test_constant_type_definition_is_preserved(self):
        context = engine.Context(type_resolver={'dept': rule_engine.DataType.STRING, 'port': rule_engine.DataType.FLOAT})
        chain = self._make_chain(context=context)
        view = engine.SymbolView({'dept': engine.FieldBinding('dept', _DIRECTORY)})
        derived = chain.derive(view)
        symbol = derived[0].rule.statement.expression.left
        self.assertEqual(symbol.result_type, rule_engine.DataType.STRING)

    def test_derive_failure_is_atomic(self):
        context = engine.Context(type_resolver={'dept': rule_engine.DataType.STRING, 'port': rule_engine.DataType.FLOAT})
        chain = self._make_chain(context=context)
        snapshot = list(chain)
        broken = engine.SymbolView({
                'dept': engine.FieldBinding('dept', _DIRECTORY),
                'port': engine.FieldBinding('port', value_type=rule_engine.DataType.BOOLEAN),
        })
        with self.assertRaises(errors.EngineError):
            chain.derive(broken)
        self.assertEqual(list(chain), snapshot)
        self.assertEqual(chain.evaluate({'dept': 'Engineering', 'port': 22}), 'eng-policy')
        # a corrected view only recompiles the rules its mapping actually affects
        recovered = chain.derive(engine.SymbolView({'dept': engine.FieldBinding('dept', _DIRECTORY)}))
        self.assertIsNot(recovered[0].rule, chain[0].rule)
        self.assertIs(recovered[1].rule, chain[1].rule)
        self.assertEqual(recovered.evaluate({'dept': 'ENG', 'port': 22}), 'eng-policy')

    def test_second_derivation_keeps_prior_versions(self):
        chain = self._make_chain()
        first_view = engine.SymbolView({'dept': engine.FieldBinding('dept', {'Engineering': 'ENG'})})
        first = chain.derive(first_view)
        second_view = engine.SymbolView({'dept': engine.FieldBinding('dept', {'Engineering': 'ENGINEERING_CODE'})})
        second = first.derive(second_view)
        self.assertEqual(first.evaluate({'dept': 'ENG', 'port': 22}), 'eng-policy')
        self.assertEqual(second.evaluate({'dept': 'ENGINEERING_CODE', 'port': 22}), 'eng-policy')
        # the second derivation must not reinterpret the first view's code
        self.assertEqual(second.evaluate({'dept': 'ENG', 'port': 22}), 'default')
        # the source chain is unaffected by either derivation
        self.assertEqual(chain.evaluate({'dept': 'Engineering', 'port': 22}), 'eng-policy')

    def test_derive_trace_attributes_sources_per_view(self):
        chain = self._make_chain()
        view = engine.SymbolView({'dept': engine.FieldBinding('dept_code', _DIRECTORY)})
        derived = chain.derive(view)
        with view.trace() as traces:
            derived.evaluate({'dept_code': 'ENG', 'port': 22})
        self.assertEqual(
                [trace for trace in traces if trace.symbol == 'dept'],
                [engine.ResolutionTrace('dept', 'dept_code', True)]
        )

    def test_derive_rejects_non_view(self):
        chain = self._make_chain()
        with self.assertRaisesRegex(TypeError, r'^view must be a SymbolView instance'):
            chain.derive({'dept': 'dept_code'})

    def test_derived_chain_pickle(self):
        chain = self._make_chain()
        derived = chain.derive(engine.SymbolView({'dept': engine.FieldBinding('dept', _DIRECTORY)}))
        loaded = pickle.loads(pickle.dumps(derived))
        self.assertEqual(loaded.evaluate({'dept': 'ENG', 'port': 22}), 'eng-policy')
        self.assertIsNotNone(loaded.view)

    def test_slice_remains_plain_snapshot(self):
        chain = self._make_chain()
        sliced = chain[:]
        self.assertIsNone(sliced.view)
        self.assertEqual(sliced.evaluate({'dept': 'Engineering', 'port': 22}), 'eng-policy')


if __name__ == '__main__':
    unittest.main()

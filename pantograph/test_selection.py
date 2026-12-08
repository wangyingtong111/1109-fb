import unittest

from pantograph.expr import Goal, GoalState, Site, Variable
from pantograph.message import AmbiguousSelectionError, StaleSelectionError
from pantograph.selection import (
    SelectionSession,
    resolve_selection,
    select_goal,
    site_for_selection,
)
from pantograph.server import Server


def make_goal(goal_id: str, variables: list[Variable], target: str = "P") -> Goal:
    return Goal(
        id=goal_id,
        variables=variables,
        target=target,
        sibling_dep=None,
        name=None,
    )


def make_state(goals: list[Goal], state_id: int = 2) -> GoalState:
    return GoalState(
        state_id=state_id,
        goals=goals,
        messages=[],
        _sentinel=[],
    )


def have_style_state() -> GoalState:
    outer_h = Variable(t="P", name="h", internal_name="_uniq.18")
    outer_shadowed = Variable(
        t="P", name="h✝", internal_name="_uniq.18", is_inaccessible=True
    )
    inner_h = Variable(t="P", name="h", internal_name="_uniq.26")
    proof_goal = make_goal("_uniq.25", [outer_h], target="P")
    continuation_goal = make_goal(
        "_uniq.27", [outer_shadowed, inner_h], target="P"
    )
    return make_state([proof_goal, continuation_goal])


class VariableIdentityParseTest(unittest.TestCase):
    def test_raw_internal_identity_is_retained_without_changing_public_equality(self):
        payload = {
            "name": "_uniq.27",
            "userName": None,
            "fragment": "tactic",
            "target": {"pp": "P"},
            "vars": [
                {
                    "name": "_uniq.18",
                    "userName": "h✝",
                    "isInaccessible": True,
                    "type": {"pp": "P"},
                },
                {
                    "name": "_uniq.26",
                    "userName": "h",
                    "isInaccessible": False,
                    "type": {"pp": "P"},
                },
            ],
        }
        goal = Goal.parse(payload, {})
        self.assertEqual(goal.id, "_uniq.27")
        self.assertEqual(goal.variables[0].internal_name, "_uniq.18")
        self.assertTrue(goal.variables[0].is_inaccessible)
        self.assertEqual(goal.variables[1].internal_name, "_uniq.26")
        self.assertEqual(goal.variables[1], Variable(t="P", name="h"))


class GoalSelectionTest(unittest.TestCase):
    def test_second_goal_selection_uses_stable_id_after_order_changes(self):
        state = have_style_state()
        second = state.goals[1]
        inner = second.variables[1]
        selection = select_goal(state, 1, variable=inner)

        self.assertEqual(selection.goal_id, "_uniq.27")
        self.assertEqual(selection.index, 1)
        self.assertEqual(selection.local.variable_id, "_uniq.26")

        reordered = make_state(
            [state.goals[1], state.goals[0]], state_id=state.state_id
        )
        resolved = resolve_selection(reordered, selection)
        self.assertEqual(resolved.index, 0)
        self.assertEqual(resolved.goal.id, "_uniq.27")
        self.assertEqual(resolved.variable.internal_name, "_uniq.26")
        self.assertEqual(site_for_selection(reordered, selection).goal_id, 0)

    def test_first_outer_selection_resolves_to_outer_binding(self):
        state = have_style_state()
        outer = state.goals[0].variables[0]
        selection = select_goal(state, 0, variable=outer)
        resolved = resolve_selection(state, selection)
        self.assertEqual(resolved.index, 0)
        self.assertEqual(resolved.variable.internal_name, "_uniq.18")
        self.assertEqual(resolved.variable.name, "h")

    def test_closed_goal_selection_is_stale_even_if_similar_name_exists(self):
        state = have_style_state()
        old_outer_selection = select_goal(state, 0, name="h")

        closed_in_same_snapshot = make_state(
            [state.goals[1]], state_id=state.state_id
        )
        with self.assertRaises(StaleSelectionError):
            resolve_selection(closed_in_same_snapshot, old_outer_selection)

        after_outer_closed = make_state([state.goals[1]], state_id=3)
        with self.assertRaises(StaleSelectionError):
            resolve_selection(after_outer_closed, old_outer_selection)

        later_similar_goal = make_goal(
            "_uniq.999", [Variable(t="P", name="h", internal_name="_uniq.998")]
        )
        later_state = make_state([later_similar_goal], state_id=4)
        with self.assertRaises(StaleSelectionError):
            resolve_selection(later_state, old_outer_selection)

        repeated_repl_id = make_goal(
            "_uniq.25", [Variable(t="Q", name="h", internal_name="_uniq.777")]
        )
        repeated_state = make_state([repeated_repl_id], state_id=7)
        with self.assertRaises(StaleSelectionError):
            resolve_selection(repeated_state, old_outer_selection)

    def test_duplicate_display_name_requires_stable_identity(self):
        goal = make_goal(
            "_uniq.10",
            [
                Variable(t="P", name="h", internal_name="_uniq.11"),
                Variable(t="Q", name="h", internal_name="_uniq.12"),
            ],
        )
        state = make_state([goal])
        with self.assertRaises(AmbiguousSelectionError):
            select_goal(state, 0, name="h")

        selection = select_goal(state, 0, variable_id="_uniq.12")
        resolved = resolve_selection(state, selection)
        self.assertEqual(resolved.variable.t, "Q")

    def test_session_keeps_only_explicit_choice(self):
        state = have_style_state()
        session = SelectionSession()
        session.select(state, 1, name="h")
        self.assertEqual(session.selection.goal_id, "_uniq.27")

        old = select_goal(state, 0, name="h")
        resolved = session.resolve(state, old)
        self.assertEqual(resolved.goal.id, "_uniq.25")

        session.clear()
        self.assertIsNone(session.selection)

    def test_hundreds_of_goals_resolve_with_one_current_scan(self):
        goals = [
            make_goal(f"_uniq-{index}", [Variable(t="P", name=f"g{index}")])
            for index in range(500)
        ]
        state = make_state(goals)
        selection = select_goal(state, goal="_uniq-499")
        resolved = resolve_selection(state, selection)
        self.assertEqual(resolved.index, 499)
        self.assertIs(resolved.goal, goals[499])


class ServerSelectionIntegrationTest(unittest.TestCase):
    def _server_with_fake_run(self):
        server = Server(_sync_init=False)
        calls = []

        async def fake_run(command, payload):
            calls.append((command, payload))
            return {
                "nextStateId": 10,
                "goals": [],
                "messages": [],
                "hasSorry": False,
                "hasUnsafe": False,
            }

        server.run_async = fake_run
        return server, calls

    def test_goal_tactic_uses_stable_selection_index(self):
        state = have_style_state()
        selection = select_goal(state, 1, variable=state.goals[1].variables[1])
        current = make_state([state.goals[1], state.goals[0]], state_id=state.state_id)
        server, calls = self._server_with_fake_run()

        next_state = server.goal_tactic(current, "exact h", selection=selection)
        self.assertTrue(next_state.is_solved)
        self.assertEqual(len(calls), 1)
        command, payload = calls[0]
        self.assertEqual(command, "goal.tactic")
        self.assertEqual(payload["stateId"], current.state_id)
        self.assertEqual(payload["goalId"], 0)
        self.assertEqual(payload["tactic"], "exact h")

    def test_legacy_site_index_remains_unchanged(self):
        state = have_style_state()
        server, calls = self._server_with_fake_run()

        server.goal_tactic(state, "exact h", Site(goal_id=1))
        _, payload = calls[0]
        self.assertEqual(payload["goalId"], 1)

    def test_site_and_selection_are_mutually_exclusive(self):
        state = have_style_state()
        selection = select_goal(state, 0)
        server, _ = self._server_with_fake_run()
        with self.assertRaises(ValueError):
            server.goal_tactic(state, "exact h", Site(goal_id=0), selection=selection)


if __name__ == "__main__":
    unittest.main()

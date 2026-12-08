#!/usr/bin/env python3
"""
Reproduce stable selection for two short shadowed-hypothesis exercises.

The Lean setup uses ``have h : P`` while an outer hypothesis is also named
``h``.  Pantograph returns stable metavariable and free-variable ids in its
JSON context.  This script selects those identities explicitly, views the
second goal before returning to the first, verifies stale selections fail,
and recovers with the current goal.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pantograph.expr import TacticHave, Variable
from pantograph.message import StaleSelectionError, TacticFailure
from pantograph.selection import resolve_selection, select_goal
from pantograph.server import Server


INNER_EXERCISE = {
    "name": "inner-local-item",
    "expr": "forall (P Q : Prop), P -> Q -> P",
    "have_type": "P",
    "wrong_tactic": "exact hQ",
}

OUTER_EXERCISE = {
    "name": "outer-scope-item",
    "expr": "forall (P Q : Prop), Q -> P -> Q",
    "have_type": "Q",
    "wrong_tactic": "exact hQ",
}


def accessible_hypothesis(goal) -> Variable:
    matches = [
        variable
        for variable in goal.variables
        if variable.name == "h" and not variable.is_inaccessible
    ]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one accessible h in {goal.id}, got {matches}")
    return matches[0]


def prepare_exercise(server: Server, exercise: dict):
    state = server.goal_start(exercise["expr"])
    state = server.goal_tactic(state, tactic="intro P Q h hQ")
    state = server.goal_tactic(
        state,
        tactic=TacticHave(branch=exercise["have_type"], binder_name="h"),
    )
    if len(state.goals) != 2:
        raise RuntimeError(f"Expected two layered goals, got {state.goals!r}")

    continuation = next(
        goal
        for goal in state.goals
        if any(variable.name == "h✝" and variable.is_inaccessible for variable in goal.variables)
    )
    proof = next(goal for goal in state.goals if goal.id != continuation.id)
    outer_h = accessible_hypothesis(proof)
    inner_h = accessible_hypothesis(continuation)
    return state, proof, continuation, outer_h, inner_h


def run_inner_exercise(server: Server, exercise: dict) -> None:
    state, proof, continuation, outer_h, inner_h = prepare_exercise(server, exercise)

    viewed_second = select_goal(state, continuation.id, variable=inner_h)
    print(f"[{exercise['name']}] viewed second goal: {viewed_second.description()}")

    selection = select_goal(state, continuation.id, variable=inner_h)
    print(f"[{exercise['name']}] applying inner candidate: {selection.description()}")
    after_inner = server.goal_tactic(state, "exact h", selection=selection)
    if [goal.id for goal in after_inner.goals] != [proof.id]:
        raise AssertionError(
            f"Inner goal {continuation.id} was not discharged; state={after_inner}"
        )
    print(
        f"[{exercise['name']}] Lean response leaves outer proof goal "
        f"{proof.id} with {outer_h.internal_name}"
    )

    remaining = select_goal(after_inner, proof.id, variable_id=outer_h.internal_name)
    completed = server.goal_tactic(after_inner, "exact h", selection=remaining)
    if not completed.is_solved:
        raise AssertionError(f"Outer proof obligation remains: {completed}")
    print(f"[{exercise['name']}] completed using the inner local item")


def run_outer_exercise_and_recovery(server: Server, exercise: dict) -> None:
    state, proof, continuation, outer_h, inner_h = prepare_exercise(server, exercise)

    viewed_second = select_goal(state, continuation.id, variable=inner_h)
    print(f"[{exercise['name']}] first viewed second goal: {viewed_second.description()}")

    outer_selection = select_goal(state, proof.id, variable=outer_h)
    print(f"[{exercise['name']}] returned to first goal: {outer_selection.description()}")
    after_outer = server.goal_tactic(state, "exact h", selection=outer_selection)
    if [goal.id for goal in after_outer.goals] != [continuation.id]:
        raise AssertionError(
            f"Outer proof goal {proof.id} was not discharged; state={after_outer}"
        )
    print(
        f"[{exercise['name']}] outer item {outer_h.internal_name} closed the first "
        f"goal; remaining {continuation.id}"
    )

    try:
        resolve_selection(after_outer, outer_selection)
    except StaleSelectionError as error:
        print(f"[{exercise['name']}] expired old selection rejected: {error}")
    else:
        raise AssertionError("Closed-goal selection was incorrectly accepted")

    raw_error = server.run(
        "goal.tactic",
        {
            "stateId": after_outer.state_id,
            "goalId": 99,
            "tactic": "exact h",
        },
    )
    if raw_error.get("error") != "index":
        raise AssertionError(f"Expected Lean index error, got {raw_error!r}")
    print(f"[{exercise['name']}] actual Lean index failure: {raw_error.get('desc')}")

    current_inner = accessible_hypothesis(after_outer.goals[0])
    current_selection = select_goal(
        after_outer, continuation.id, variable=current_inner
    )
    try:
        server.goal_tactic(
            after_outer, exercise["wrong_tactic"], selection=current_selection
        )
    except TacticFailure as error:
        messages = error.args[0] if error.args else []
        detail = messages[0].data.splitlines()[0] if messages else str(error)
        print(f"[{exercise['name']}] wrong candidate failed safely: {detail}")
    else:
        raise AssertionError("The intentionally wrong candidate unexpectedly succeeded")

    completed = server.goal_tactic(
        after_outer, "exact h", selection=current_selection
    )
    if not completed.is_solved:
        raise AssertionError(f"Correct current goal did not complete: {completed}")
    print(f"[{exercise['name']}] recovered and completed with the current inner goal")


def main() -> None:
    with Server(imports=["Init"]) as server:
        run_inner_exercise(server, INNER_EXERCISE)
        run_outer_exercise_and_recovery(server, OUTER_EXERCISE)
    print("Shadowed hypothesis selection acceptance passed")


if __name__ == "__main__":
    main()

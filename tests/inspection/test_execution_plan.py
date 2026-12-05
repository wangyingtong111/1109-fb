"""Tests for the opt-in executable stage plan."""

from __future__ import annotations

from graphlib import TopologicalSorter

from kedro.inspection import build_execution_plan
from kedro.pipeline import Pipeline, node


def _identity(value):
    return value


def _combine(*values):
    return values[0]


def _round_trip_pipeline(reverse: bool = False) -> Pipeline:
    nodes = [
        node(_identity, "raw", "a_middle", name="pre", namespace="a"),
        node(_identity, "a_middle", "b_middle", name="middle", namespace="b"),
        node(_identity, "b_middle", "out", name="post", namespace="a"),
        node(_identity, "left", "independent_one", name="one", namespace="c"),
        node(_identity, "right", "independent_two", name="two", namespace="c"),
    ]
    return Pipeline(list(reversed(nodes)) if reverse else nodes)


def _by_node(plan) -> dict[str, str]:
    return {node_name: stage.name for stage in plan for node_name in stage.nodes}


class TestExecutablePlan:
    def test_round_trip_is_split_into_runnable_stages(self):
        plan = _round_trip_pipeline().execution_plan()

        assert [stage.namespace for stage in plan if stage.namespace == "a"] == [
            "a",
            "a",
        ]
        assert plan.stage_for_node("a.pre").nodes == ["a.pre"]
        assert plan.stage_for_node("b.middle").nodes == ["b.middle"]
        assert plan.stage_for_node("a.post").nodes == ["a.post"]
        assert plan.stage_for_node("b.middle").dependencies == [
            plan.stage_for_node("a.pre").name
        ]
        assert plan.stage_for_node("a.post").dependencies == [
            plan.stage_for_node("b.middle").name
        ]

    def test_independent_namespace_stays_one_stage(self):
        plan = _round_trip_pipeline().execution_plan()
        independent = next(stage for stage in plan if stage.namespace == "c")

        assert independent.nodes == ["c.one", "c.two"]
        assert independent.dependencies == []

    def test_namespace_without_round_trip_stays_one_stage(self):
        pipe = Pipeline(
            [
                node(_identity, "raw", "first", name="one", namespace="a"),
                node(_identity, "first", "out", name="two", namespace="a"),
            ]
        )

        (group,) = pipe.group_nodes_by("namespace")
        (stage,) = pipe.execution_plan()

        assert group.name == stage.name == "a"
        assert stage.nodes == ["a.one", "a.two"]
        assert stage.namespace == "a"

    def test_stage_names_do_not_depend_on_registration_order(self):
        forward = _round_trip_pipeline().execution_plan()
        reverse = _round_trip_pipeline(reverse=True).execution_plan()

        assert [(s.name, s.nodes, s.dependencies) for s in forward] == [
            (s.name, s.nodes, s.dependencies) for s in reverse
        ]

    def test_source_dependencies_are_preserved(self):
        pipe = _round_trip_pipeline()
        plan = pipe.execution_plan()
        stage_of = _by_node(plan)

        for child, parents in pipe.node_dependencies.items():
            for parent in parents:
                parent_stage = next(s for s in plan if s.name == stage_of[parent.name])
                child_stage = next(s for s in plan if s.name == stage_of[child.name])
                if parent_stage.name == child_stage.name:
                    parent_index = child_stage.nodes.index(parent.name)
                    child_index = child_stage.nodes.index(child.name)
                    assert parent_index < child_index
                else:
                    assert parent_stage.name in child_stage.dependencies

    def test_plan_is_serialisable_and_resolves_namespaces(self):
        plan = build_execution_plan(_round_trip_pipeline())

        serialised = plan.to_dict()
        assert serialised["stages"][0]["namespace"] == "a"
        post_stage = plan.stage_for_node("a.post").name
        assert plan.namespaces_by_stage()[post_stage] == "a"

    def test_group_nodes_by_exposes_the_same_plan(self):
        pipe = _round_trip_pipeline()

        assert pipe.group_nodes_by("execution") == pipe.execution_plan()
        split = pipe.group_nodes_by("namespace", split_cycles=True)
        assert split == pipe.execution_plan()

    def test_independent_external_nodes_do_not_close_a_group_cycle(self):
        pipe = Pipeline(
            [
                node(_identity, "src_a", "d1", name="a1", namespace="a"),
                node(_identity, "d1", "d3", name="a2", namespace="a"),
                node(_identity, "d4", "d6", name="a3", namespace="a"),
                node(_identity, "src_b", "d0", name="b1", namespace="b"),
                node(_identity, "d2", "out", name="b2", namespace="b"),
                node(_combine, ["d0", "d1"], "d2", name="c1", namespace="c"),
                node(_identity, "d0", "d4", name="c2", namespace="c"),
            ]
        )
        plan = pipe.execution_plan()
        graph = {stage.name: set(stage.dependencies) for stage in plan}

        assert tuple(TopologicalSorter(graph).static_order())
        assert len(plan.stages_for_namespace("a")) > 1
        assert len(plan.stages_for_namespace("b")) > 1

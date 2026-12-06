from __future__ import annotations

from typing import Any

import pytest

from kedro.io import AbstractDataset, DataCatalog
from kedro.pipeline import Pipeline, node, pipeline
from kedro.runner import SequentialRunner


class BufferedDataset(AbstractDataset):
    def __init__(self, log: list[tuple[str, str]], name: str, buffer: dict[str, Any]):
        self.log = log
        self.name = name
        self.buffer = buffer

    def _load(self) -> Any:
        self.log.append(("load", self.name))
        return self.buffer["value"]

    def _save(self, data: Any) -> None:
        self.buffer["value"] = data

    def _release(self) -> None:
        self.log.append(("release", self.name))
        self.buffer["releases"] += 1
        self.buffer["value"] = None

    def _describe(self) -> dict[str, Any]:
        return {}


def produce_two_values() -> tuple[str, str]:
    return ("payload", "payload")


def identity(value: Any) -> Any:
    return value


def combine(middle: Any, right: Any) -> tuple[Any, Any]:
    return (middle, right)


def _make_pipeline() -> Pipeline:
    return pipeline(
        [
            node(produce_two_values, None, ["left", "right"], name="upstream"),
            node(identity, "left", "middle", name="last_left"),
            node(combine, ["middle", "right"], "out", name="right_after_middle"),
        ]
    )


def _shared_catalog(log: list[tuple[str, str]], *, alias: bool) -> DataCatalog:
    buffer = {"value": None, "releases": 0}
    if alias:
        shared = BufferedDataset(log, "shared", buffer)
        left = right = shared
    else:
        left = BufferedDataset(log, "left", buffer)
        right = BufferedDataset(log, "right", buffer)
    return DataCatalog(
        {
            "left": left,
            "right": right,
            "middle": BufferedDataset(log, "middle", {"value": None, "releases": 0}),
        }
    )


@pytest.mark.parametrize("is_async", [False, True])
@pytest.mark.parametrize("alias", [False, True], ids=["shared-buffer", "shared-object"])
def test_release_shared_resource_after_last_alias(alias: bool, is_async: bool) -> None:
    log: list[tuple[str, str]] = []
    catalog = _shared_catalog(log, alias=alias)

    result = SequentialRunner(is_async=is_async).run(_make_pipeline(), catalog)

    assert result["out"].load() == ("payload", "payload")
    last_resource_load = max(
        index
        for index, event in enumerate(log)
        if event[0] == "load" and event[1] != "middle"
    )
    middle_release = log.index(("release", "middle"))
    assert middle_release > last_resource_load
    assert sum(1 for event in log if event[0] == "release" and event[1] != "middle") == 1


@pytest.mark.parametrize("is_async", [False, True])
def test_shared_resource_held_by_pipeline_output_is_not_released(is_async: bool) -> None:
    log: list[tuple[str, str]] = []
    buffer = {"value": None, "releases": 0}
    catalog = DataCatalog(
        {
            "left": BufferedDataset(log, "left", buffer),
            "right": BufferedDataset(log, "right", buffer),
        }
    )
    test_pipeline = pipeline(
        [
            node(produce_two_values, None, ["left", "right"], name="upstream"),
            node(identity, "left", "middle", name="last_left"),
            node(identity, "middle", "out", name="finish"),
        ]
    )

    result = SequentialRunner(is_async=is_async).run(test_pipeline, catalog)

    assert buffer["releases"] == 0
    assert result["right"].load() == "payload"

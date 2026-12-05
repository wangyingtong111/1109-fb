"""Tests for grouped ``before_node_run`` input proposals.

The scenarios mirror an incremental ETL pipeline where a backfill plugin and
an audit plugin can both replace the order increment dataset while a third
plugin supplies an independent dimension dataset.  Proposals keep related
datasets (an order increment and its extraction watermark) together and make
conflicts explicit instead of silently mixing datasets from different dates.
"""

import time

import pytest

from kedro.framework.hooks import (
    InputProposal,
    InputProposalConflictError,
    hook_impl,
)
from kedro.framework.hooks.manager import (
    _NullPluginManager,
    _call_before_node_run,
    _create_hook_manager,
    _register_hooks,
)
from kedro.io import DataCatalog, MemoryDataset
from kedro.pipeline import node, pipeline
from kedro.runner import SequentialRunner, Task

ORDERS_5 = [{"order_id": "o-5001", "date": "2026-12-05"}]
WATERMARK_5 = {"date": "2026-12-05", "last_order_id": "o-5001"}
ORDERS_6 = [{"order_id": "o-6001", "date": "2026-12-06"}]
WATERMARK_CATALOG = {"date": "2026-12-04", "last_order_id": "o-4999"}
DIMENSION_PLUGIN = {"regions": ["APAC", "EMEA"]}


def build_fact_partition(orders, watermark, regions):
    return {
        "orders": orders,
        "watermark": watermark,
        "regions": regions,
        "partition_date": watermark["date"],
    }


class SlowLoadingDataset(MemoryDataset):
    """MemoryDataset whose load latency varies per instance."""

    def __init__(self, data, delay):
        super().__init__(data)
        self._delay = delay

    def load(self):
        time.sleep(self._delay)
        return super().load()


class BackfillPlugin:
    """Offers the day-5 order increment together with its watermark."""

    def __init__(self, *, accepted=False):
        self.accepted = accepted
        self.seen_is_async = []

    @hook_impl
    def before_node_run(self, node, catalog, inputs, is_async, run_id):
        self.seen_is_async.append(is_async)
        return InputProposal(
            {"orders": ORDERS_5, "watermark": WATERMARK_5},
            source="backfill-plugin",
            accepted=self.accepted,
        )


class AuditPlugin:
    """Offers only the day-6 order increment."""

    def __init__(self, *, accepted=False):
        self.accepted = accepted

    @hook_impl
    def before_node_run(self, node, catalog, inputs, is_async, run_id):
        return InputProposal(
            {"orders": ORDERS_6},
            source="audit-plugin",
            accepted=self.accepted,
        )


class DimensionPlugin:
    """Offers an independent dimension dataset with no overlap."""

    @hook_impl
    def before_node_run(self, node, catalog, inputs, is_async, run_id):
        return InputProposal({"regions": DIMENSION_PLUGIN}, source="dimension-plugin")


class LegacyDictPlugin:
    """Old-style plugin that still returns a plain dictionary."""

    @hook_impl
    def before_node_run(self, node, catalog, inputs, is_async, run_id):
        return {"orders": [{"order_id": "legacy"}]}


@pytest.fixture
def etl_catalog():
    return DataCatalog(
        {
            "orders": MemoryDataset([{"order_id": "catalog", "date": "2026-12-04"}]),
            "watermark": MemoryDataset(WATERMARK_CATALOG),
            "regions": MemoryDataset({"regions": ["default"]}),
            "fact_partition": MemoryDataset(),
        }
    )


@pytest.fixture
def fact_node():
    return node(
        build_fact_partition,
        ["orders", "watermark", "regions"],
        "fact_partition",
        name="update_fact_partition",
    )


def _hook_manager(*plugins):
    manager = _create_hook_manager()
    _register_hooks(manager, list(plugins))
    return manager


class TestInputProposalContract:
    def test_proposal_keeps_datasets_and_source(self):
        proposal = InputProposal(
            {"orders": ORDERS_5, "watermark": WATERMARK_5},
            source="backfill-plugin",
        )
        assert proposal.datasets == {
            "orders": ORDERS_5,
            "watermark": WATERMARK_5,
        }
        assert proposal.source == "backfill-plugin"
        assert proposal.accepted is False

    def test_proposal_requires_mapping(self):
        with pytest.raises(TypeError, match="datasets must be a mapping"):
            InputProposal([("orders", ORDERS_5)], source="backfill-plugin")

    def test_proposal_requires_non_empty_source(self):
        with pytest.raises(ValueError, match="source must be a non-empty string"):
            InputProposal({"orders": ORDERS_5}, source="")

    def test_hook_responses_are_attributed_to_their_plugin(self):
        manager = _hook_manager(BackfillPlugin(), AuditPlugin())
        responses = _call_before_node_run(
            manager,
            node=None,
            catalog=None,
            inputs={},
            is_async=False,
            run_id=None,
        )
        sources = {source for _, source in responses}
        assert sources == {"BackfillPlugin", "AuditPlugin"}


class TestConflictingProposals:
    def test_node_is_skipped_and_partition_is_not_written(
        self, etl_catalog, fact_node
    ):
        manager = _hook_manager(BackfillPlugin(), AuditPlugin(), DimensionPlugin())

        with pytest.raises(InputProposalConflictError) as exc_info:
            SequentialRunner().run(pipeline([fact_node]), etl_catalog, manager)

        assert exc_info.value.conflicts == {
            "orders": ["audit-plugin", "backfill-plugin"]
        }
        assert "orders" in str(exc_info.value)
        assert "audit-plugin" in str(exc_info.value)
        assert "backfill-plugin" in str(exc_info.value)
        assert not etl_catalog.exists("fact_partition")

    def test_conflict_report_marks_independent_dimension_as_adoptable(
        self, etl_catalog, fact_node
    ):
        manager = _hook_manager(BackfillPlugin(), AuditPlugin(), DimensionPlugin())

        with pytest.raises(InputProposalConflictError) as exc_info:
            SequentialRunner().run(pipeline([fact_node]), etl_catalog, manager)

        assert exc_info.value.adopted_sources == ["dimension-plugin"]

    def test_two_accepted_sources_still_conflict(self, etl_catalog, fact_node):
        manager = _hook_manager(
            BackfillPlugin(accepted=True), AuditPlugin(accepted=True)
        )

        with pytest.raises(InputProposalConflictError) as exc_info:
            SequentialRunner().run(pipeline([fact_node]), etl_catalog, manager)

        assert exc_info.value.conflicts["orders"] == [
            "audit-plugin",
            "backfill-plugin",
        ]

    def test_legacy_dict_against_proposal_is_reported_with_source(
        self, etl_catalog, fact_node
    ):
        manager = _hook_manager(LegacyDictPlugin(), BackfillPlugin())

        with pytest.raises(InputProposalConflictError) as exc_info:
            SequentialRunner().run(pipeline([fact_node]), etl_catalog, manager)

        conflict = exc_info.value.conflicts["orders"]
        assert "backfill-plugin" in conflict
        assert "before_node_run dict response" in conflict


class TestAcceptedProposal:
    def test_accepted_day5_proposal_feeds_one_coherent_batch(
        self, etl_catalog, fact_node
    ):
        manager = _hook_manager(
            BackfillPlugin(accepted=True), AuditPlugin(), DimensionPlugin()
        )

        result = SequentialRunner().run(
            pipeline([fact_node]), etl_catalog, manager
        )

        saved = result["fact_partition"].load()
        assert saved["orders"] == ORDERS_5
        assert saved["watermark"] == WATERMARK_5
        assert saved["regions"] == DIMENSION_PLUGIN
        assert saved["partition_date"] == "2026-12-05"

    def test_save_hooks_observe_the_real_partition(self, etl_catalog, fact_node):
        saved_payloads = []

        class SaveSpy:
            @hook_impl
            def before_dataset_saved(self, dataset_name, data, node):
                if dataset_name == "fact_partition":
                    saved_payloads.append(data)

        manager = _hook_manager(
            BackfillPlugin(accepted=True), AuditPlugin(), DimensionPlugin(), SaveSpy()
        )

        SequentialRunner().run(pipeline([fact_node]), etl_catalog, manager)

        assert saved_payloads == [
            {
                "orders": ORDERS_5,
                "watermark": WATERMARK_5,
                "regions": DIMENSION_PLUGIN,
                "partition_date": "2026-12-05",
            }
        ]

    def test_single_proposal_runs_without_explicit_acceptance(
        self, etl_catalog, fact_node
    ):
        manager = _hook_manager(BackfillPlugin(), DimensionPlugin())

        result = SequentialRunner().run(
            pipeline([fact_node]), etl_catalog, manager
        )

        saved = result["fact_partition"].load()
        assert saved["orders"] == ORDERS_5
        assert saved["watermark"] == WATERMARK_5


class TestAsyncRunnerDecision:
    @pytest.mark.parametrize("is_async", [False, True])
    def test_same_decision_regardless_of_load_completion_order(
        self, fact_node, is_async
    ):
        catalog = DataCatalog(
            {
                # orders finishes last, watermark first: completion order
                # differs from the node input declaration order.
                "orders": SlowLoadingDataset(
                    [{"order_id": "catalog"}], delay=0.25
                ),
                "watermark": SlowLoadingDataset(WATERMARK_CATALOG, delay=0.01),
                "regions": SlowLoadingDataset(
                    {"regions": ["default"]}, delay=0.08
                ),
                "fact_partition": MemoryDataset(),
            }
        )
        backfill = BackfillPlugin(accepted=True)
        manager = _hook_manager(backfill, AuditPlugin(), DimensionPlugin())

        result = SequentialRunner(is_async=is_async).run(
            pipeline([fact_node]), catalog, manager
        )

        saved = result["fact_partition"].load()
        assert saved["orders"] == ORDERS_5
        assert saved["watermark"] == WATERMARK_5
        assert saved["regions"] == DIMENSION_PLUGIN
        assert backfill.seen_is_async == [is_async]

    def test_async_conflict_also_skips_node_and_writes(self, fact_node):
        catalog = DataCatalog(
            {
                "orders": SlowLoadingDataset([{"order_id": "catalog"}], 0.2),
                "watermark": SlowLoadingDataset(WATERMARK_CATALOG, 0.01),
                "regions": SlowLoadingDataset({"regions": ["default"]}, 0.05),
                "fact_partition": MemoryDataset(),
            }
        )
        manager = _hook_manager(BackfillPlugin(), AuditPlugin(), DimensionPlugin())

        with pytest.raises(InputProposalConflictError):
            SequentialRunner(is_async=True).run(
                pipeline([fact_node]), catalog, manager
            )

        assert not catalog.exists("fact_partition")


class TestLegacyDictBehaviour:
    def test_plain_dict_responses_keep_key_by_key_merge(
        self, etl_catalog, fact_node
    ):
        class WatermarkOverride:
            @hook_impl
            def before_node_run(self, node, catalog, inputs, is_async, run_id):
                return {"watermark": {"date": "legacy", "last_order_id": "x"}}

        manager = _hook_manager(LegacyDictPlugin(), WatermarkOverride())

        result = SequentialRunner().run(
            pipeline([fact_node]), etl_catalog, manager
        )

        saved = result["fact_partition"].load()
        assert saved["orders"] == [{"order_id": "legacy"}]
        assert saved["watermark"] == {
            "date": "legacy",
            "last_order_id": "x",
        }

    def test_invalid_response_type_still_raises_type_error(
        self, etl_catalog, fact_node
    ):
        class BrokenPlugin:
            @hook_impl
            def before_node_run(self, node, catalog, inputs, is_async, run_id):
                return object()

        manager = _hook_manager(BrokenPlugin())

        with pytest.raises(TypeError, match="InputProposal"):
            SequentialRunner().run(pipeline([fact_node]), etl_catalog, manager)

    def test_null_plugin_manager_returns_empty_overrides(self, fact_node, etl_catalog):
        additional = Task._collect_inputs_from_hook(
            node=fact_node,
            catalog=etl_catalog,
            inputs={"orders": [], "watermark": {}, "regions": {}},
            is_async=False,
            hook_manager=_NullPluginManager(),
        )
        assert additional == {}

    def test_accepted_proposal_overrides_legacy_dict(
        self, etl_catalog, fact_node
    ):
        manager = _hook_manager(
            LegacyDictPlugin(), BackfillPlugin(accepted=True), DimensionPlugin()
        )

        result = SequentialRunner().run(
            pipeline([fact_node]), etl_catalog, manager
        )

        saved = result["fact_partition"].load()
        assert saved["orders"] == ORDERS_5
        assert saved["watermark"] == WATERMARK_5

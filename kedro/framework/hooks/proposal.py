"""Input proposals returned by ``before_node_run`` hooks.

A plain ``dict`` returned from ``before_node_run`` is merged key by key, so
two hooks can silently combine datasets from unrelated sources (for example
one day's orders with another day's extraction watermark).  An
``InputProposal`` keeps the datasets that must stay together in a single
group and records where the group came from, letting the runner detect
conflicts instead of mixing inputs.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


class InputProposal:
    """A grouped proposal of node input datasets from a single source.

    Every dataset listed in an ``InputProposal`` is offered as one unit: the
    runner either adopts the whole group or none of it.  This prevents the
    per-key merging applied to plain dictionary hook responses from combining
    datasets that belong together (such as an order increment and its
    extraction watermark) with datasets proposed by another plugin.

    Args:
        datasets: Mapping of dataset names to the values offered for the
            node inputs.
        source: Identifier of the plugin or operation that produced the
            proposal, for example ``"backfill-plugin"``.  Used in conflict
            reports and to select a proposal explicitly.
        accepted: Whether the proposal has been explicitly accepted.  When
            several proposals touch the same dataset, only an accepted
            proposal may be adopted; otherwise the node is not run.
    """

    def __init__(
        self,
        datasets: Mapping[str, Any],
        source: str,
        *,
        accepted: bool = False,
    ) -> None:
        if not isinstance(datasets, Mapping):
            raise TypeError(
                "'InputProposal' datasets must be a mapping of dataset names "
                f"to values, got '{type(datasets).__name__}' instead."
            )
        if not isinstance(source, str) or not source:
            raise ValueError(
                "'InputProposal' source must be a non-empty string naming "
                "the plugin or operation that produced the proposal."
            )
        self.datasets: dict[str, Any] = dict(datasets)
        self.source = source
        self.accepted = accepted

    def __repr__(self) -> str:
        names = ", ".join(sorted(self.datasets))
        status = "accepted" if self.accepted else "pending"
        return (
            f"InputProposal(source={self.source!r}, datasets=[{names}], "
            f"status={status})"
        )


class InputProposalConflictError(Exception):
    """Raised when competing input proposals cannot be resolved.

    The error is raised before the node runs and before any output dataset is
    written, so a batch with mixed sources never reaches the node or the
    ``DataCatalog``.  ``conflicts`` maps every disputed dataset name to the
    sources that offered it.

    Args:
        node_name: Name of the node whose inputs are in conflict.
        conflicts: Mapping of dataset names to the ordered list of sources
            that proposed a value for them.
        adopted_sources: Sources whose proposals were adopted without
            conflict.
    """

    def __init__(
        self,
        node_name: str,
        conflicts: Mapping[str, list[str]],
        adopted_sources: list[str] | None = None,
    ) -> None:
        self.node_name = node_name
        self.conflicts: dict[str, list[str]] = {
            name: list(sources) for name, sources in conflicts.items()
        }
        self.adopted_sources = list(adopted_sources or [])
        lines = [
            f"Conflicting input proposals for node '{node_name}':",
            *[
                f"  - dataset '{name}': offered by {', '.join(sources)}"
                for name, sources in sorted(self.conflicts.items())
            ],
            "Accept a single proposal explicitly by returning it with "
            "`accepted=True` from 'before_node_run'.",
        ]
        super().__init__("\n".join(lines))

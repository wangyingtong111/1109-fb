"""Per-round records, on-disk archives and the bounded-memory registry.

The registry keeps *metadata and metrics* for every round (including
rejected ones) and archives the solution plus the exact CSR system to
``results/rounds/<round_id>.npz``.  It never stores AMG hierarchies: the
workflow holds at most one active hierarchy generation at a time, so a
100+ round run cannot accumulate a full coarse stack per round.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np


STATUS_ACCEPTED = "accepted"
STATUS_REJECTED = "rejected"

DECISION_INITIAL_FRESH = "initial_fresh"
DECISION_REUSE_CONFIRMED = "reuse_confirmed"
DECISION_REBUILD_CONNECTIVITY = "rebuild_after_connectivity_confirmation"
DECISION_REBUILD_UNHEALTHY = "rebuild_after_unhealthy_probe"
DECISION_REJECTED = "rejected"
DECISION_DUAL_INIT = "dual_initial_check"


@dataclass
class RoundRecord:
    """External, serializable view of one parameter round."""

    round_id: str
    index: int
    status: str
    decision: str
    params: dict[str, Any]
    advisory: str = ""
    reason: str = ""
    signature_before: list[int] | None = None
    signature_after: list[int] | None = None
    changed_fraction: float = 0.0
    construction: dict[str, Any] = field(default_factory=dict)
    confirmation: dict[str, Any] = field(default_factory=dict)
    solve: dict[str, Any] = field(default_factory=dict)
    verification: dict[str, Any] = field(default_factory=dict)
    archive: dict[str, str] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


class RoundRegistry:
    """Ordered round ledger with query and archive support."""

    def __init__(self, archive_dir: str | Path | None = None) -> None:
        self.records: dict[str, RoundRecord] = {}
        self.order: list[str] = []
        self.archive_dir = Path(archive_dir) if archive_dir is not None else None
        if self.archive_dir is not None:
            self.archive_dir.mkdir(parents=True, exist_ok=True)
        self.active_generation: int | None = None
        self.active_stack_bytes: int = 0

    def add(self, record: RoundRecord) -> RoundRecord:
        if record.round_id in self.records:
            raise ValueError(f"duplicate round id {record.round_id!r}")
        self.records[record.round_id] = record
        self.order.append(record.round_id)
        return record

    def get(self, round_id: str) -> RoundRecord:
        return self.records[round_id]

    def query(self, round_id: str) -> RoundRecord | None:
        """Return a round record, or ``None`` for unknown ids."""
        return self.records.get(round_id)

    @property
    def accepted_ids(self) -> list[str]:
        return [
            rid for rid in self.order
            if self.records[rid].status == STATUS_ACCEPTED
        ]

    @property
    def rejected_ids(self) -> list[str]:
        return [
            rid for rid in self.order
            if self.records[rid].status == STATUS_REJECTED
        ]

    @property
    def last_accepted_id(self) -> str | None:
        ids = self.accepted_ids
        return ids[-1] if ids else None

    def last_good(self) -> RoundRecord | None:
        rid = self.last_accepted_id
        return self.records[rid] if rid is not None else None

    def retained_hierarchy_count(self) -> int:
        """The registry itself never owns a hierarchy."""
        return 0

    def write_ledger_json(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "n_rounds": len(self.order),
            "accepted": len(self.accepted_ids),
            "rejected": len(self.rejected_ids),
            "active_generation": self.active_generation,
            "active_stack_bytes": self.active_stack_bytes,
            "records": [self.records[rid].to_json() for rid in self.order],
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")

    def write_ledger_csv(self, path: str | Path) -> None:
        import csv

        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        columns = [
            "index", "round_id", "status", "decision", "advisory",
            "gate_q", "seg_k", "derived_gate_k", "gate_active",
            "n_components", "probe_rho_tail", "probe_res_final",
            "solve_iterations", "solve_method", "q_key", "q_reference",
            "q_rel_error", "fingerprint_match", "reason",
        ]
        with path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns)
            writer.writeheader()
            for rid in self.order:
                rec = self.records[rid]
                params = rec.params
                conn = rec.signature_after or rec.signature_before
                conf = rec.confirmation or {}
                solve = rec.solve or {}
                ver = rec.verification or {}
                writer.writerow({
                    "index": rec.index,
                    "round_id": rec.round_id,
                    "status": rec.status,
                    "decision": rec.decision,
                    "advisory": rec.advisory,
                    "gate_q": params.get("gate_q"),
                    "seg_k": params.get("seg_k"),
                    "derived_gate_k": params.get("derived_gate_k"),
                    "gate_active": conn[0] if conn else "",
                    "n_components": conn[1] if conn else "",
                    "probe_rho_tail": conf.get("rho_tail", ""),
                    "probe_res_final": conf.get("residual_final", ""),
                    "solve_iterations": solve.get("iterations", ""),
                    "solve_method": solve.get("method", ""),
                    "q_key": ver.get("q_key", ""),
                    "q_reference": ver.get("q_reference", ""),
                    "q_rel_error": ver.get("q_rel_error", ""),
                    "fingerprint_match": ver.get("fingerprint_match", ""),
                    "reason": rec.reason,
                })

    def archive_round(
        self,
        round_id: str,
        system,
        solution: np.ndarray,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        """Persist the round's exact system, solution and metadata."""
        if self.archive_dir is None:
            return {}
        npz_path = self.archive_dir / f"{round_id}.npz"
        json_path = self.archive_dir / f"{round_id}.json"
        A = system.A.tocsr()
        np.savez_compressed(
            npz_path,
            solution=np.asarray(solution, dtype=np.float64),
            A_indptr=np.asarray(A.indptr, dtype=np.int64),
            A_indices=np.asarray(A.indices, dtype=np.int64),
            A_data=np.asarray(A.data, dtype=np.float64),
            A_shape=np.asarray(A.shape, dtype=np.int64),
            b=np.asarray(system.b, dtype=np.float64),
            gate_flux=np.asarray(
                [(p, q, g) for p, q, g in system.geom["gate_flux"]],
                dtype=np.float64,
            ),
            geom_json=json.dumps(
                {k: v for k, v in system.geom.items()
                 if k not in ("gate_flux",)}
            ),
            fingerprint=system.fingerprint,
        )
        meta = {
            "round_id": round_id,
            "params": system.params.to_json(),
            "fingerprint": system.fingerprint,
            "connectivity": system.connectivity,
            **(extra or {}),
        }
        json_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        return {"npz": str(npz_path), "json": str(json_path)}

    def load_archive(self, round_id: str) -> dict[str, Any]:
        """Load an archived round (system arrays + solution + metadata)."""
        if self.archive_dir is None:
            raise RuntimeError("registry has no archive directory")
        npz_path = self.archive_dir / f"{round_id}.npz"
        json_path = self.archive_dir / f"{round_id}.json"
        if not npz_path.is_file() or not json_path.is_file():
            raise KeyError(f"no archive for round {round_id!r}")
        with np.load(npz_path, allow_pickle=False) as data:
            shape = tuple(int(v) for v in data["A_shape"])
            import scipy.sparse as sp

            A = sp.csr_matrix(
                (data["A_data"], data["A_indices"], data["A_indptr"]),
                shape=shape,
            )
            geom = json.loads(str(data["geom_json"]))
            geom["gate_flux"] = [
                (int(row[0]), int(row[1]), float(row[2]))
                for row in data["gate_flux"]
            ]
            return {
                "A": A,
                "b": data["b"],
                "solution": data["solution"],
                "geom": geom,
                "fingerprint": str(data["fingerprint"]),
                "meta": json.loads(json_path.read_text(encoding="utf-8")),
            }

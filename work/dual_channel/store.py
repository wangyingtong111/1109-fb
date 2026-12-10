"""Persistent storage of proof claims.

A claim record captures everything the claim actually depends on: the theorem
statement, its tactic script, the kernel-produced proof expression, the
direction it belongs to, and a digest of the exact input batch (original
sequence plus marker value).  Records survive across sessions in a JSON file;
the accompanying Lean environment snapshot is referenced by path.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

from .channel import Direction, ProofStatus


def batch_digest(events: tuple, marker) -> str:
    """Stable digest of the exact original sequence and marker value."""
    payload = json.dumps(
        {"events": list(events), "marker": marker},
        ensure_ascii=False,
        sort_keys=True,
        default=repr,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class ClaimRecord:
    claim_id: str
    direction: str
    statement: str
    tactic: str
    status: str
    proof_root: Optional[str]
    batch_digest: str
    marker_repr: str
    events_repr: str
    env_snapshot: Optional[str] = None


class ClaimStore:
    """File-backed claim log that never downgrades a completed direction."""

    def __init__(self, path: str | os.PathLike):
        self.path = Path(path)
        self._records: dict[str, ClaimRecord] = {}
        if self.path.exists():
            self._load()

    def _load(self) -> None:
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        for item in raw.get("claims", []):
            record = ClaimRecord(**item)
            self._records[record.claim_id] = record

    def save(self) -> None:
        payload = {
            "version": 1,
            "claims": [asdict(record) for record in self._records.values()],
        }
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, self.path)

    def get(self, claim_id: str) -> Optional[ClaimRecord]:
        return self._records.get(claim_id)

    def all_records(self) -> list[ClaimRecord]:
        return list(self._records.values())

    def by_direction(self, direction: Direction) -> list[ClaimRecord]:
        key = direction.value
        return [r for r in self._records.values() if r.direction == key]

    def is_proved(self, claim_id: str) -> bool:
        record = self._records.get(claim_id)
        return record is not None and record.status == ProofStatus.PROVED.value

    def put(self, record: ClaimRecord) -> None:
        """Insert or update a record while preserving a completed proof.

        A later ``PENDING`` or ``FAILED`` observation can never overwrite an
        already ``PROVED`` claim, so work remaining on one direction does not
        disturb the finished direction.
        """
        previous = self._records.get(record.claim_id)
        if (
            previous is not None
            and previous.status == ProofStatus.PROVED.value
            and record.status != ProofStatus.PROVED.value
        ):
            return
        self._records[record.claim_id] = record

    def proved_claim_ids(self) -> set[str]:
        return {
            claim_id
            for claim_id, record in self._records.items()
            if record.status == ProofStatus.PROVED.value
        }

    def attach_env_snapshot(self, env_path: str) -> None:
        for record in self._records.values():
            record.env_snapshot = str(Path(env_path).resolve())

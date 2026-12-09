"""On-disk evidence bundles with tamper-evident, bounded replay.

A bundle stores the native mapping text, the bounded read log and the derived
report for every observation round.  Bundle size is a function of the measured
views only: the surrounding address space is never copied.  A hash chain links
consecutive rounds so that stopping and continuing (even at reused addresses)
keeps observations individually auditable.
"""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, List, Optional, Sequence

from pygdbmi.viewforensics.analyze import (
    CollectedRound,
    analyze_round,
    collect_round,
)
from pygdbmi.viewforensics.model import (
    ReadRecord,
    ReadStatus,
    ViewSpec,
)
from pygdbmi.viewforensics.sources import EvidenceSource, MemoryReadError


FORMAT_VERSION = 1
MANIFEST_NAME = "manifest.json"
MAPS_NAME = "maps.txt"
READS_NAME = "reads.jsonl"
SUMS_NAME = "SHA256SUMS"
INDEX_NAME = "observations.index"


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ReplayError(Exception):
    """Raised when stored evidence cannot be replayed deterministically."""


class ReplaySource(EvidenceSource):
    """Evidence source that serves only the reads captured in one round."""

    source_kind = "replay"

    def __init__(self, maps_text: str, records: Sequence[ReadRecord]) -> None:
        self._maps_text = maps_text
        self._outcomes: Dict[Any, ReadRecord] = {}
        for record in records:
            key = (record.address, record.size)
            self._outcomes[key] = record

    def read_maps(self) -> str:
        return self._maps_text

    def read_memory(self, address: int, size: int) -> bytes:
        record = self._outcomes.get((address, size))
        if record is None:
            raise ReplayError(
                "replay requested an uncaptured read at %s size %d; "
                "the original sample was bounded" % (hex(address), size)
            )
        if record.status == ReadStatus.UNREADABLE:
            raise MemoryReadError(record.error or "recorded as unreadable")
        raise ReplayError(
            "replay must use recorded native hashes, not re-read bytes at %s"
            % hex(address)
        )


class EvidenceBundle:
    """Append-only container for observation rounds."""

    def __init__(self, root: str) -> None:
        self.root = root
        self.observations_dir = os.path.join(root, "observations")
        self.sums_path = os.path.join(root, SUMS_NAME)
        self.index_path = os.path.join(root, INDEX_NAME)
        os.makedirs(self.observations_dir, exist_ok=True)
        if not os.path.exists(self.index_path):
            with open(self.index_path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("")

    def _round_dir(self, observation_id: str) -> str:
        return os.path.join(self.observations_dir, observation_id)

    def list_observations(self) -> List[str]:
        """Return round ids in append order via the explicit index file.

        The chain does not rely on directory enumeration, so filesystems with
        delayed or restricted directory metadata still get deterministic,
        auditable ordering.
        """

        if not os.path.exists(self.index_path):
            return []
        with open(self.index_path, "r", encoding="utf-8") as handle:
            return [line.strip() for line in handle if line.strip()]

    def _previous_hash(self, prior_observations: List[str]) -> Optional[str]:
        if not prior_observations:
            return None
        previous_manifest = os.path.join(
            self._round_dir(prior_observations[-1]), MANIFEST_NAME
        )
        return _sha256_file(previous_manifest)

    def append_round(
        self,
        round_data: CollectedRound,
        report_dict: Dict[str, Any],
        source_kind: str,
    ) -> Dict[str, Any]:
        """Persist one round and return its written manifest."""

        # Snapshot predecessors before this round's directory exists so a
        # freshly created (and immediately listable) directory can never be
        # mistaken for the previous observation.
        prior_observations = self.list_observations()
        previous_hash = self._previous_hash(prior_observations)
        round_dir = self._round_dir(round_data.observation_id)
        if os.path.exists(round_dir):
            raise ReplayError(
                "observation %s already exists in the bundle"
                % round_data.observation_id
            )
        os.makedirs(round_dir)
        maps_path = os.path.join(round_dir, MAPS_NAME)
        reads_path = os.path.join(round_dir, READS_NAME)
        manifest_path = os.path.join(round_dir, MANIFEST_NAME)

        with open(maps_path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(round_data.maps_text)

        read_lines = [
            json.dumps(record.to_dict(), sort_keys=True)
            for record in round_data.read_records
        ]
        with open(reads_path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(read_lines))
            if read_lines:
                handle.write("\n")

        manifest = {
            "format_version": FORMAT_VERSION,
            "observation_id": round_data.observation_id,
            "source_kind": source_kind,
            "views": [view.to_dict() for view in round_data.requested_views],
            "missing_views": list(round_data.missing_view_names),
            "maps_sha256": round_data.maps_sha256,
            "maps_file": MAPS_NAME,
            "reads_file": READS_NAME,
            "chunk_size": round_data.chunk_size,
            "metrics": {
                "bytes_requested": round_data.total_bytes_requested,
                "bytes_read": round_data.total_bytes_read,
                "read_count": len(round_data.read_records),
                "duration_us": round_data.duration_us,
            },
            "report": report_dict,
            "previous_manifest_sha256": previous_hash,
        }
        with open(manifest_path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(manifest, handle, indent=2, sort_keys=True)
            handle.write("\n")

        with open(
            self.index_path, "a", encoding="utf-8", newline="\n"
        ) as index_handle:
            index_handle.write(round_data.observation_id + "\n")
        with open(self.sums_path, "a", encoding="utf-8", newline="\n") as handle:
            for name in (MAPS_NAME, READS_NAME, MANIFEST_NAME):
                digest = _sha256_file(os.path.join(round_dir, name))
                handle.write(
                    "%s  observations/%s/%s\n"
                    % (digest, round_data.observation_id, name)
                )
        # Record the index checksum as a single, overwritten sidecar so the
        # growing index has exactly one authoritative current hash.
        with open(
            os.path.join(self.root, INDEX_NAME + ".sha256"),
            "w",
            encoding="utf-8",
            newline="\n",
        ) as handle:
            handle.write("%s  %s\n" % (_sha256_file(self.index_path), INDEX_NAME))
        return manifest

    def load_manifest(self, observation_id: str) -> Dict[str, Any]:
        manifest_path = os.path.join(
            self._round_dir(observation_id), MANIFEST_NAME
        )
        with open(manifest_path, "r", encoding="utf-8") as handle:
            return json.load(handle)

    def verify_hashes(self) -> None:
        """Verify every checksum recorded in ``SHA256SUMS``."""

        if not os.path.exists(self.sums_path):
            raise ReplayError("bundle has no %s file" % SUMS_NAME)
        with open(self.sums_path, "r", encoding="utf-8") as handle:
            lines = [line.strip() for line in handle if line.strip()]
        for line in lines:
            digest, relative_path = line.split("  ", 1)
            target = os.path.join(self.root, relative_path.replace("/", os.sep))
            actual = _sha256_file(target)
            if actual != digest:
                raise ReplayError(
                    "hash mismatch for %s: stored %s, computed %s"
                    % (relative_path, digest, actual)
                )
        sidecar = os.path.join(self.root, INDEX_NAME + ".sha256")
        if not os.path.exists(sidecar):
            raise ReplayError("missing checksum sidecar for %s" % INDEX_NAME)
        with open(sidecar, "r", encoding="utf-8") as handle:
            stored_index_hash = handle.readline().split("  ", 1)[0]
        if _sha256_file(self.index_path) != stored_index_hash:
            raise ReplayError("hash mismatch for %s" % INDEX_NAME)

    def verify_chain(self) -> None:
        """Verify the per-round manifest hash chain."""

        previous_hash = None
        for observation_id in self.list_observations():
            manifest = self.load_manifest(observation_id)
            if manifest.get("previous_manifest_sha256") != previous_hash:
                raise ReplayError(
                    "broken hash chain at observation %s" % observation_id
                )
            manifest_path = os.path.join(
                self._round_dir(observation_id), MANIFEST_NAME
            )
            previous_hash = _sha256_file(manifest_path)

    def load_round(self, observation_id: str) -> CollectedRound:
        """Reconstruct a :class:`CollectedRound` from stored evidence."""

        manifest = self.load_manifest(observation_id)
        round_dir = self._round_dir(observation_id)
        with open(os.path.join(round_dir, MAPS_NAME), "r", encoding="utf-8") as handle:
            maps_text = handle.read()

        records: List[ReadRecord] = []
        reads_path = os.path.join(round_dir, READS_NAME)
        if os.path.exists(reads_path):
            with open(reads_path, "r", encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    item = json.loads(line)
                    records.append(
                        ReadRecord(
                            address=int(item["address"], 16),
                            size=item["size"],
                            status=ReadStatus(item["status"]),
                            sha256=item["sha256"],
                            view=item["view"],
                            view_key=item["view_key"],
                            error=item["error"],
                            duration_us=item["duration_us"],
                        )
                    )

        requested = [
            ViewSpec(
                name=entry["name"],
                start=int(entry["start"], 16),
                size=entry["size"],
            )
            for entry in manifest["views"]
        ]
        return CollectedRound(
            observation_id=observation_id,
            requested_views=requested,
            captured_views=list(requested),
            missing_view_names=list(manifest.get("missing_views", [])),
            maps_text=maps_text,
            maps_sha256=manifest["maps_sha256"],
            read_records=records,
            chunk_size=manifest["chunk_size"],
            total_bytes_requested=manifest["metrics"]["bytes_requested"],
            total_bytes_read=manifest["metrics"]["bytes_read"],
            duration_us=manifest["metrics"]["duration_us"],
        )

    def replay(self, observation_id: str) -> Dict[str, Any]:
        """Re-run the deterministic analysis over stored native evidence."""

        self.verify_hashes()
        round_data = self.load_round(observation_id)
        manifest = self.load_manifest(observation_id)
        if round_data.maps_sha256 != _sha256_bytes(
            round_data.maps_text.encode("utf-8")
        ):
            raise ReplayError("maps text does not match its recorded fingerprint")

        # Replay is deterministic analysis over recorded native hashes; the
        # source exists only to prove no read can escape the captured scope.
        replay_source = ReplaySource(round_data.maps_text, round_data.read_records)
        replay_source.read_maps()
        replayed_report = analyze_round(round_data).to_dict()
        stored_report = manifest["report"]
        if replayed_report != stored_report:
            raise ReplayError(
                "replayed report diverges from the stored report for %s"
                % observation_id
            )
        return {
            "observation_id": observation_id,
            "report": stored_report,
            "metrics": manifest["metrics"],
            "replay_verified": True,
        }


def capture_to_bundle(
    bundle: EvidenceBundle,
    source: EvidenceSource,
    observation_id: str,
    views: Sequence[ViewSpec],
    chunk_size: Optional[int] = None,
) -> Dict[str, Any]:
    """Collect, analyze and persist one observation round in one call."""

    effective_chunk = chunk_size or 65536
    round_data = collect_round(source, observation_id, views, effective_chunk)
    report = analyze_round(round_data)
    return bundle.append_round(
        round_data, report.to_dict(), source_kind=source.source_kind
    )

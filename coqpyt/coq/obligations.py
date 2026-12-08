"""Declaration-scoped tracking of Coq ``Program`` obligations.

CoqPyt already records obligation commands as :class:`~coqpyt.coq.structs.ProofTerm`
objects linked to their owning ``Program`` declaration, and the LSP goal
answers carry the authoritative obligation inventory of every program.  This
module reconciles those sources into a stable registry that can be queried by
declaration, so that every obligation can be classified as pending, closed or
hard-to-locate without relying on the single currently active goal.

Identity rules
--------------

An obligation is identified by ``(owner full name, Coq obligation index,
owner definition fingerprint)`` together with the range of the command that
handles it.  Displayed goal text is never part of the identity: two
obligations that print exactly the same type remain distinct records.  The
registry is built from a deterministic owner/source ordering, so querying the
second declaration before the first cannot swap their records.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Union

from coqpyt.coq.structs import TermType

if TYPE_CHECKING:
    from coqpyt.coq.proof_file import ProofFile
    from coqpyt.coq.structs import ProofTerm, Term
    from coqpyt.coq.lsp.structs import Range


class ObligationStatus(str, Enum):
    """Lifecycle state of a single program obligation."""

    PENDING = "pending"
    """The obligation is still unresolved (no completed proof)."""

    CLOSED = "closed"
    """The obligation was solved by a finished ``Qed``/``Defined`` proof or by
    the automatic obligation tactic."""

    ADMITTED = "admitted"
    """The obligation proof ended with ``Admitted`` (closed with an axiom, not
    with a real proof)."""

    UNLOCATED = "unlocated"
    """Coq reports the obligation but CoqPyt cannot anchor it to an owner
    declaration or a source command."""


_OBLIGATION_HEADER_RE = re.compile(
    r"^\s*(?:Obligation|Next\s+Obligation)\b"
    r"(?:\s+(?P<index>\d+))?"
    r"(?:\s+of\s+(?P<owner>[A-Za-z_][\w'.]*))?"
    r"(?:\s*:\s*(?P<type>.*?))?"
    r"(?:\s+with\s+.*)?\.\s*$",
    re.IGNORECASE | re.DOTALL,
)

_OBLIGATION_MESSAGE_RE = re.compile(
    r"Obligation\s+(?P<index>\d+)\s+of\s+(?P<owner>[A-Za-z_][\w'.]*)\s*:\s*(?P<type>.*)",
    re.DOTALL,
)

_OBLIGATION_MESSAGE_NO_OWNER_RE = re.compile(
    r"Obligation\s+(?P<index>\d+)\s*:\s*(?P<type>.*)",
    re.DOTALL,
)

_INTERNAL_INDEX_RE = re.compile(r"_obligation_(\d+)$")


def normalize_text(text: Optional[str]) -> str:
    """Collapse whitespace so goal types/messages can be compared robustly."""

    if text is None:
        return ""
    return " ".join(text.split())


def parse_obligation_header(text: str) -> Dict[str, Any]:
    """Parse an ``Obligation``/``Next Obligation`` command header.

    Returns a dict with ``index`` (``Optional[int]``), ``owner``
    (``Optional[str]``) and ``is_next`` (``bool``).
    """

    normalized = normalize_text(text)
    match = _OBLIGATION_HEADER_RE.match(normalized)
    if match is None:
        return {"index": None, "owner": None, "is_next": normalized.startswith("Next")}
    index_raw = match.group("index")
    return {
        "index": int(index_raw) if index_raw is not None else None,
        "owner": match.group("owner"),
        "is_next": normalized.lower().startswith("next"),
    }


def parse_obligation_messages(messages: Sequence[str]) -> Dict[tuple, str]:
    """Extract ``(owner, index) -> normalized obligation type`` from Coq messages."""

    result: Dict[tuple, str] = {}
    for message in messages:
        if not message:
            continue
        for match in _OBLIGATION_MESSAGE_RE.finditer(message):
            key = (match.group("owner"), int(match.group("index")))
            result[key] = normalize_text(match.group("type")).rstrip(".").strip()
        for match in _OBLIGATION_MESSAGE_NO_OWNER_RE.finditer(message):
            key = (None, int(match.group("index")))
            result.setdefault(key, normalize_text(match.group("type")).rstrip(".").strip())
    return result


def parse_program_inventory(program: Any) -> List[Dict[str, Any]]:
    """Parse the raw ``GoalAnswer.program`` structure from coq-lsp.

    Each entry is ``[["Id", "<owner>"], {"remaining": int, "obligations": [...]}]``.
    The parser is defensive because the wire format is loosely typed across
    Coq/coq-lsp versions.
    """

    entries: List[Dict[str, Any]] = []
    if not isinstance(program, list):
        return entries
    for entry in program:
        if not isinstance(entry, list) or len(entry) < 2:
            continue
        owner_ref, info = entry[0], entry[1]
        owner = None
        if isinstance(owner_ref, list) and owner_ref:
            owner = owner_ref[-1] if isinstance(owner_ref[-1], str) else None
        elif isinstance(owner_ref, str):
            owner = owner_ref
        if not owner or not isinstance(info, dict):
            continue
        for obligation in info.get("obligations", []) or []:
            if not isinstance(obligation, dict):
                continue
            internal_name = None
            name_ref = obligation.get("name")
            if isinstance(name_ref, list) and name_ref:
                internal_name = name_ref[-1] if isinstance(name_ref[-1], str) else None
            elif isinstance(name_ref, str):
                internal_name = name_ref
            index = None
            if internal_name:
                index_match = _INTERNAL_INDEX_RE.search(internal_name)
                if index_match:
                    index = int(index_match.group(1))
            if index is None:
                continue
            entries.append(
                {
                    "owner": owner,
                    "index": index,
                    "internal_name": internal_name,
                    "solved": bool(obligation.get("solved", False)),
                    "remaining": info.get("remaining"),
                    "loc": obligation.get("loc"),
                }
            )
    return entries


def owner_fingerprint(owner_text: str) -> str:
    """Short content fingerprint used to detect regenerated obligations."""

    return hashlib.sha1(normalize_text(owner_text).encode("utf-8")).hexdigest()[:10]


@dataclass
class ObligationOwner:
    """The declaration that owns one or more program obligations."""

    name: str
    """Short name as written in the source (e.g. ``first_box``)."""

    full_name: str
    """Module-qualified name used by CoqPyt's context (e.g. ``Mod.first_box``)."""

    text: str = ""
    """Short textual representation of the Program command."""

    line: Optional[int] = None
    """1-based source line of the Program command, when known."""

    range: Optional["Range"] = None
    """AST range of the Program command, when known."""

    fingerprint: str = ""
    """Fingerprint of the declaration text; changes when the definition is edited."""

    term: Optional["Term"] = field(default=None, repr=False)
    """The CoqPyt term representing the declaration, when available."""

    @property
    def key(self) -> str:
        return self.full_name

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "full_name": self.full_name,
            "text": self.text,
            "line": self.line,
            "fingerprint": self.fingerprint,
        }


@dataclass
class ObligationRecord:
    """A single obligation associated with an :class:`ObligationOwner`."""

    owner: ObligationOwner
    index: int
    status: ObligationStatus
    stable_id: str

    label: str = ""
    """Human-readable header, e.g. ``Obligation 2 of first_box``."""

    goal: Optional[str] = None
    """Best-effort displayed goal/type text (never used for identity)."""

    internal_name: Optional[str] = None
    """Coq's internal obligation constant (e.g. ``first_box_obligation_2``)."""

    located: bool = True
    """Whether the obligation is anchored to a source declaration/command."""

    command_text: Optional[str] = None
    """Text of the ``Obligation``/``Next Obligation`` command handling it."""

    command_range: Optional["Range"] = None
    """AST range of the handling command, when a source proof exists."""

    line: Optional[int] = None
    """Primary 1-based source line (handling command, else owner declaration)."""

    solved_by_coq: Optional[bool] = None
    """The ``solved`` flag reported by the coq-lsp program inventory."""

    proof: Optional["ProofTerm"] = field(default=None, repr=False)
    """The tracked CoqPyt obligation proof, when present in the file."""

    matched_inventory: bool = True

    @property
    def is_pending(self) -> bool:
        return self.status == ObligationStatus.PENDING

    @property
    def is_closed(self) -> bool:
        return self.status == ObligationStatus.CLOSED

    @property
    def is_admitted(self) -> bool:
        return self.status == ObligationStatus.ADMITTED

    @property
    def is_unlocated(self) -> bool:
        return self.status == ObligationStatus.UNLOCATED or not self.located

    @property
    def location(self) -> Optional[Dict[str, Any]]:
        if self.line is None and self.command_range is None and self.owner.range is None:
            return None
        return {
            "line": self.line,
            "command": normalize_text(self.command_text) if self.command_text else None,
            "owner_line": self.owner.line,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "stable_id": self.stable_id,
            "owner": self.owner.full_name,
            "owner_name": self.owner.name,
            "index": self.index,
            "label": self.label,
            "status": self.status.value,
            "goal": self.goal,
            "internal_name": self.internal_name,
            "located": self.located,
            "line": self.line,
            "command": normalize_text(self.command_text) if self.command_text else None,
            "solved_by_coq": self.solved_by_coq,
        }

    def __repr__(self) -> str:
        return (
            f"ObligationRecord({self.owner.full_name}#{self.index}, "
            f"{self.status.value}, line={self.line})"
        )


class ObligationRegistry:
    """Declaration-indexed collection of :class:`ObligationRecord` objects.

    The registry is immutable in its ordering guarantees: records are stored
    in source order grouped by owner, and every query returns fresh lists.
    Querying owners in reverse order never changes the records.
    """

    def __init__(
        self,
        file_path: str,
        owners: Sequence[ObligationOwner],
        records: Sequence[ObligationRecord],
    ):
        self.file_path = file_path
        self._owners: List[ObligationOwner] = list(owners)
        self._records: List[ObligationRecord] = list(records)
        self._by_full: Dict[str, List[ObligationRecord]] = {}
        self._by_short: Dict[str, List[ObligationRecord]] = {}
        for record in self._records:
            self._by_full.setdefault(record.owner.full_name, []).append(record)
            self._by_short.setdefault(record.owner.name, []).append(record)
        for records_for_owner in self._by_full.values():
            records_for_owner.sort(key=lambda record: (record.index, record.line or 0))

    @property
    def owners(self) -> List[ObligationOwner]:
        """Owner declarations in source order."""

        return list(self._owners)

    @property
    def records(self) -> List[ObligationRecord]:
        """All obligation records in deterministic source/owner order."""

        return list(self._records)

    @property
    def pending(self) -> List[ObligationRecord]:
        return [record for record in self._records if record.is_pending]

    @property
    def closed(self) -> List[ObligationRecord]:
        return [record for record in self._records if record.is_closed]

    @property
    def admitted(self) -> List[ObligationRecord]:
        return [record for record in self._records if record.is_admitted]

    @property
    def unlocated(self) -> List[ObligationRecord]:
        return [record for record in self._records if record.is_unlocated]

    def owner_names(self) -> List[str]:
        """Full owner names in source order."""

        return [owner.full_name for owner in self._owners]

    def resolve_owner(self, declaration: Union[str, ObligationOwner, "Term"]) -> Optional[ObligationOwner]:
        """Resolve a declaration reference (name, owner object or Term)."""

        if isinstance(declaration, ObligationOwner):
            return next(
                (owner for owner in self._owners if owner.full_name == declaration.full_name),
                declaration,
            )
        term = getattr(declaration, "step", None)
        if term is not None and hasattr(declaration, "type"):
            term_range = getattr(declaration, "ast", None)
            for owner in self._owners:
                if owner.term is declaration or (
                    owner.range is not None and term_range is not None
                    and owner.range == term_range
                ):
                    return owner
            text = normalize_text(getattr(declaration, "text", ""))
            for owner in self._owners:
                if text and normalize_text(owner.text) == text:
                    return owner
        if isinstance(declaration, str):
            name = declaration.strip()
            if name in self._by_full:
                return next(owner for owner in self._owners if owner.full_name == name)
            if name in self._by_short and len({r.owner.full_name for r in self._by_short[name]}) == 1:
                full_name = self._by_short[name][0].owner.full_name
                return next(owner for owner in self._owners if owner.full_name == full_name)
            suffix = "." + name
            matches = [owner for owner in self._owners if owner.full_name.endswith(suffix)]
            if len(matches) == 1:
                return matches[0]
            short_matches = [owner for owner in self._owners if owner.name == name]
            if len(short_matches) == 1:
                return short_matches[0]
        return None

    def for_owner(
        self, declaration: Union[str, ObligationOwner, "Term"]
    ) -> List[ObligationRecord]:
        """Return the obligations of one declaration, ordered by index.

        The check scope is limited to the resolved owner; no other
        declaration's records are returned.  The result is a fresh list and
        is independent of the order in which owners are queried.
        """

        owner = self.resolve_owner(declaration)
        if owner is None:
            return []
        return list(self._by_full.get(owner.full_name, []))

    def by_owner(self) -> Dict[str, List[ObligationRecord]]:
        """Return ``{owner full name: [records]}`` in owner source order."""

        return {
            owner.full_name: list(self._by_full.get(owner.full_name, []))
            for owner in self._owners
            if owner.full_name in self._by_full
        }

    def get(self, stable_id: str) -> Optional[ObligationRecord]:
        return next((record for record in self._records if record.stable_id == stable_id), None)

    def summary(self) -> Dict[str, int]:
        return {
            "owners": len(self._owners),
            "total": len(self._records),
            "pending": len(self.pending),
            "closed": len(self.closed),
            "admitted": len(self.admitted),
            "unlocated": len(self.unlocated),
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file_path": self.file_path,
            "summary": self.summary(),
            "owners": [owner.to_dict() for owner in self._owners],
            "obligations": [record.to_dict() for record in self._records],
        }

    def format_report(self) -> str:
        """Render a human-readable, declaration-grouped obligation report."""

        status_marks = {
            ObligationStatus.PENDING: "[ ] pending",
            ObligationStatus.CLOSED: "[x] closed",
            ObligationStatus.ADMITTED: "[~] admitted",
            ObligationStatus.UNLOCATED: "[?] unlocated",
        }
        lines = [f"Obligations of {self.file_path} ({self.summary()['total']} total)"]
        for owner in self._owners:
            records = self._by_full.get(owner.full_name, [])
            if not records:
                continue
            lines.append(f"\n{owner.full_name}" + (f"  (line {owner.line})" if owner.line else ""))
            for record in records:
                mark = status_marks[record.status]
                goal = f"  -- {record.goal}" if record.goal else ""
                location = f"  @line {record.line}" if record.line else ""
                lines.append(f"  {mark}  #{record.index} {record.label or ''}{location}{goal}")
        for record in self.unlocated:
            if any(owner.full_name == record.owner.full_name for owner in self._owners):
                continue
            lines.append(
                f"\n[?] {record.label or f'obligation #{record.index}'} "
                f"(owner={record.owner.full_name or '?'}) -- hard to locate"
            )
        return "\n".join(lines)

    def __len__(self) -> int:
        return len(self._records)

    def __iter__(self):
        return iter(self._records)


def _range_line(rng: Optional["Range"]) -> Optional[int]:
    return rng.start.line + 1 if rng is not None else None


def _term_full_name(context: Any, term: "Term") -> Optional[str]:
    """Find the context key (module-qualified name) whose value is ``term``."""

    terms = getattr(context, "terms", {})
    for name, candidate in terms.items():
        if candidate is term:
            return name
    return None


def _collect_owners(pf: "ProofFile") -> List[ObligationOwner]:
    """Enumerate Program Definition declarations that introduce obligations."""

    owners: List[ObligationOwner] = []
    seen_ranges = set()
    for step in pf.steps:
        is_program_attr = False
        try:
            for attr in pf.context.attrs(step):
                value = attr.get("v") if isinstance(attr, dict) else None
                if isinstance(value, list) and value and value[0] == "program":
                    is_program_attr = True
                    break
        except Exception:
            is_program_attr = False
        if not is_program_attr:
            continue
        if pf.context.term_type(step) != TermType.DEFINITION:
            # Program Lemma/Theorem enter proof mode directly; they are not
            # obligation owners.
            continue
        range_key = (
            step.ast.range.start.line,
            step.ast.range.start.character,
            step.ast.range.end.line,
            step.ast.range.end.character,
        )
        if range_key in seen_ranges:
            continue
        seen_ranges.add(range_key)
        term = None
        full_name = None
        for candidate in pf.context.terms.values():
            if candidate.ast.range == step.ast.range and candidate.file_path == pf.path:
                term = candidate
                break
        if term is not None:
            full_name = _term_full_name(pf.context, term)
        short_name = None
        if term is not None:
            names = [
                name
                for name in pf.context.terms.keys()
                if pf.context.terms[name] is term
            ]
            if names:
                full_name = full_name or max(names, key=len)
                short_name = names[-1].split(".")[-1]
        if not full_name:
            # Fall back to the identifier carried by the AST/step text.
            header = normalize_text(step.short_text)
            match = re.search(r"Definition\s+([A-Za-z_][\w'.]*)", header)
            short_name = match.group(1).split(".")[-1] if match else "unknown"
            full_name = pf.context.append_module_prefix(short_name)
        if short_name is None:
            short_name = full_name.split(".")[-1]
        owners.append(
            ObligationOwner(
                name=short_name,
                full_name=full_name,
                text=normalize_text(step.short_text),
                line=_range_line(step.ast.range),
                range=step.ast.range,
                fingerprint=owner_fingerprint(step.text),
                term=term,
            )
        )
    return owners


def _inventory_snapshots(pf: "ProofFile", owner_steps: List[ObligationOwner]) -> List[List[Dict[str, Any]]]:
    """Collect program inventories from the final position and owner steps."""

    snapshots: List[List[Dict[str, Any]]] = []
    owner_ids = {owner.full_name.split(".")[-1] for owner in owner_steps}
    owner_ids.update(owner.full_name for owner in owner_steps)

    def query(position):
        try:
            answer = pf.goals_at(position)
        except Exception:
            return []
        if answer is None:
            return []
        return parse_program_inventory(getattr(answer, "program", None))

    if pf.steps:
        final = query(pf.steps[-1].ast.range.end)
        if final:
            snapshots.append(final)
            seen_owners = {item["owner"] for item in final}
            # The final position normally carries every program with its
            # latest solved flags.  Only query owner positions when the final
            # answer is degraded and misses known owners.
            if owner_ids and owner_ids.issubset(seen_owners | {o.split(".")[-1] for o in seen_owners}):
                return snapshots
    for owner in owner_steps:
        if owner.range is not None:
            parsed = query(owner.range.end)
            if parsed:
                snapshots.append(parsed)
    return snapshots


def _merge_inventory(snapshots: Sequence[Sequence[Dict[str, Any]]]) -> Dict[tuple, Dict[str, Any]]:
    merged: Dict[tuple, Dict[str, Any]] = {}
    for snapshot in snapshots:
        for item in snapshot:
            key = (item["owner"], item["index"])
            current = merged.get(key)
            if current is None:
                merged[key] = dict(item)
            else:
                current["solved"] = bool(current.get("solved")) or bool(item.get("solved"))
                if item.get("internal_name"):
                    current["internal_name"] = item["internal_name"]
                if item.get("loc") is not None:
                    current["loc"] = item["loc"]
                if item.get("remaining") is not None:
                    current["remaining"] = item["remaining"]
    return merged


def _tracked_obligation_proofs(pf: "ProofFile") -> List[Dict[str, Any]]:
    tracked: List[Dict[str, Any]] = []
    for proof in list(pf.proofs) + list(pf.open_proofs):
        if proof.type != TermType.OBLIGATION:
            continue
        # Use object identity: Term equality is text-based and two obligation
        # commands can share identical header/display text.
        is_closed_collection = any(candidate is proof for candidate in pf.proofs)
        is_open_collection = any(candidate is proof for candidate in pf.open_proofs)
        admitted = bool(
            proof.steps
            and "Admitted" in getattr(proof.steps[-1].step, "short_text", "")
        )
        if not is_closed_collection:
            state = ObligationStatus.PENDING
        elif admitted:
            state = ObligationStatus.ADMITTED
        else:
            state = ObligationStatus.CLOSED
        if not is_closed_collection and not is_open_collection:
            # Defensive fallback: keep an orphan tracked obligation visible.
            state = ObligationStatus.PENDING
        tracked.append(
            {
                "proof": proof,
                "state": state,
                "header": proof.text,
                "range": proof.ast.range,
                "owner_term": proof.program,
                "parsed": parse_obligation_header(proof.text),
            }
        )
    return tracked


def _goal_text_from_proof(proof: "ProofTerm") -> Optional[str]:
    for step in proof.steps:
        goals = getattr(step, "_goals", None)
        try:
            answer = step.goals
        except Exception:
            continue
        if answer is not None and getattr(answer, "goals", None) and answer.goals.goals:
            return normalize_text(answer.goals.goals[0].ty)
    return None


def build_registry_from_proof_file(pf: "ProofFile") -> ObligationRegistry:
    """Build an :class:`ObligationRegistry` from a executed :class:`ProofFile`.

    This only reads the already-executed CoqPyt state and issues read-only
    ``proof/goals`` queries; it never re-executes the file.
    """

    owners = _collect_owners(pf)
    owner_by_full = {owner.full_name: owner for owner in owners}
    owner_by_short = {owner.name: owner for owner in owners}

    snapshots = _inventory_snapshots(pf, owners)
    inventory = _merge_inventory(snapshots)

    messages: List[str] = []
    try:
        for diagnostic in pf.diagnostics:
            messages.append(getattr(diagnostic, "message", ""))
    except Exception:
        messages = []
    message_types = parse_obligation_messages(messages)

    tracked = _tracked_obligation_proofs(pf)

    def resolve_owner_name(raw_owner: Optional[str]) -> Optional[str]:
        if not raw_owner:
            return None
        if raw_owner in owner_by_full:
            return raw_owner
        if raw_owner in owner_by_short:
            return owner_by_short[raw_owner].full_name
        try:
            prefixed = pf.context.append_module_prefix(raw_owner)
            if prefixed in owner_by_full:
                return prefixed
            term = pf.context.get_term(raw_owner)
            if term is not None:
                full = _term_full_name(pf.context, term)
                if full in owner_by_full:
                    return full
        except Exception:
            pass
        suffix = "." + raw_owner
        matches = [name for name in owner_by_full if name.endswith(suffix)]
        if len(matches) == 1:
            return matches[0]
        return raw_owner if raw_owner in [o.full_name for o in owners] else None

    records: List[ObligationRecord] = []
    used_tracked = set()

    def stable_id(owner_full: str, index: int, fingerprint: str) -> str:
        return f"{pf.path}::{owner_full}#{index}@{fingerprint}"

    def make_record(
        owner: Optional[ObligationOwner],
        owner_full: str,
        index: int,
        status: ObligationStatus,
        *,
        goal: Optional[str] = None,
        internal_name: Optional[str] = None,
        located: bool = True,
        tracked_item: Optional[Dict[str, Any]] = None,
        solved_by_coq: Optional[bool] = None,
        label: Optional[str] = None,
        matched_inventory: bool = True,
    ) -> ObligationRecord:
        fingerprint = owner.fingerprint if owner is not None else owner_fingerprint(owner_full)
        if label is None and tracked_item is not None:
            label = normalize_text(tracked_item["header"])
        if label is None:
            label = f"Obligation {index} of {owner.name if owner else owner_full}"
        command_range = tracked_item["range"] if tracked_item else None
        command_text = tracked_item["header"] if tracked_item else None
        line = _range_line(command_range) if command_range is not None else (
            owner.line if owner is not None else None
        )
        return ObligationRecord(
            owner=owner or ObligationOwner(name=owner_full.split(".")[-1], full_name=owner_full),
            index=index,
            status=status,
            stable_id=stable_id(owner_full, index, fingerprint),
            label=label,
            goal=goal,
            internal_name=internal_name,
            located=located and owner is not None,
            command_text=command_text,
            command_range=command_range,
            line=line,
            solved_by_coq=solved_by_coq,
            proof=tracked_item["proof"] if tracked_item else None,
            matched_inventory=matched_inventory,
        )

    # Index tracked proofs by resolved (owner, explicit index) and by owner.
    tracked_by_key: Dict[tuple, List[int]] = {}
    tracked_by_owner: Dict[str, List[int]] = {}
    for track_index, item in enumerate(tracked):
        parsed = item["parsed"]
        owner_full = None
        owner_term = item["owner_term"]
        if owner_term is not None:
            owner_full = _term_full_name(pf.context, owner_term)
            if owner_full not in owner_by_full:
                matched = next(
                    (o for o in owners if o.term is owner_term or o.range == owner_term.ast.range),
                    None,
                )
                if matched is not None:
                    owner_full = matched.full_name
        if owner_full is None and parsed["owner"]:
            owner_full = resolve_owner_name(parsed["owner"])
        if owner_full is None:
            goals_owner = _owner_from_goals(pf, item["range"])
            owner_full = resolve_owner_name(goals_owner) if goals_owner else None
        item["owner_full"] = owner_full
        if owner_full:
            tracked_by_owner.setdefault(owner_full, []).append(track_index)
        if owner_full is not None and parsed["index"] is not None:
            tracked_by_key.setdefault((owner_full, parsed["index"]), []).append(track_index)

    # 1) Canonical records from the Coq inventory.
    for (raw_owner, index), item in sorted(inventory.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        owner_full = resolve_owner_name(raw_owner) or raw_owner
        owner = owner_by_full.get(owner_full)
        message_goal = message_types.get((raw_owner, index)) or message_types.get((None, index))

        track_index = None
        candidates = tracked_by_key.get((owner_full, index)) or tracked_by_key.get((raw_owner, index))
        if candidates:
            track_index = candidates[0]
        elif owner_full in tracked_by_owner:
            # ``Next Obligation`` commands lack an explicit index: pair them
            # with inventory obligations by matching the displayed goal type.
            for candidate_index in tracked_by_owner[owner_full]:
                if candidate_index in used_tracked:
                    continue
                candidate = tracked[candidate_index]
                candidate_goal = _goal_text_from_proof(candidate["proof"])
                if message_goal and candidate_goal and _goals_match(message_goal, candidate_goal):
                    track_index = candidate_index
                    break
            if track_index is None:
                for candidate_index in tracked_by_owner[owner_full]:
                    if candidate_index not in used_tracked:
                        track_index = candidate_index
                        break

        tracked_item = tracked[track_index] if track_index is not None else None
        if track_index is not None:
            used_tracked.add(track_index)
            status = tracked_item["state"]
            goal = message_goal or _goal_text_from_proof(tracked_item["proof"])
        else:
            goal = message_goal
            if item.get("solved"):
                status = ObligationStatus.CLOSED
            else:
                status = ObligationStatus.PENDING

        records.append(
            make_record(
                owner,
                owner_full,
                index,
                status,
                goal=goal,
                internal_name=item.get("internal_name"),
                located=owner is not None,
                tracked_item=tracked_item,
                solved_by_coq=item.get("solved"),
            )
        )

    # 2) Tracked obligation commands not represented in the current inventory
    #    (e.g. stale after an edit, or unresolvable) become explicit records.
    for track_index, item in enumerate(tracked):
        if track_index in used_tracked:
            continue
        owner_full = item.get("owner_full")
        parsed = item["parsed"]
        index = parsed["index"]
        if index is None:
            owner_records = [r for r in records if r.owner.full_name == owner_full]
            index = max((r.index for r in owner_records), default=0) + 1
        owner = owner_by_full.get(owner_full) if owner_full else None
        goal = _goal_text_from_proof(item["proof"])
        message_goal = message_types.get((owner_full and owner.name, index))
        if message_goal:
            goal = goal or message_goal
        records.append(
            make_record(
                owner,
                owner_full or "?",
                index,
                item["state"],
                goal=goal,
                located=owner is not None,
                tracked_item=item,
                matched_inventory=False,
            )
        )

    # 3) Coq obligation messages without any inventory/command anchor are the
    #    hard-to-locate records.
    anchored = {
        (record.owner.name, record.index)
        for record in records
        if record.owner is not None
    }
    for (raw_owner, index), goal in message_types.items():
        if raw_owner is None:
            continue
        if (raw_owner, index) in anchored:
            continue
        if any(r.index == index and raw_owner in (r.owner.full_name, r.owner.name) for r in records):
            continue
        records.append(
            make_record(
                None,
                raw_owner,
                index,
                ObligationStatus.UNLOCATED,
                goal=goal,
                located=False,
                label=f"Obligation {index} of {raw_owner}",
                matched_inventory=False,
            )
        )

    # Deterministic global order: owner source order, then index, then line.
    owner_order = {owner.full_name: i for i, owner in enumerate(owners)}
    records.sort(
        key=lambda record: (
            owner_order.get(record.owner.full_name, len(owner_order) + 1),
            record.index,
            record.line or 0,
            record.stable_id,
        )
    )
    return ObligationRegistry(pf.path, owners, records)


def _owner_from_goals(pf: "ProofFile", command_range: "Range") -> Optional[str]:
    try:
        answer = pf.goals_at(command_range.end)
    except Exception:
        return None
    if answer is None:
        return None
    inventory = parse_program_inventory(getattr(answer, "program", None))
    if not inventory:
        return None
    return inventory[0]["owner"]


def _goals_match(message_goal: str, proof_goal: str) -> bool:
    """Compare obligation types ignoring the leading ``forall`` binders and
    whitespace/parenthesis differences enough for pairing ``Next`` commands."""

    def loose(text: str) -> str:
        text = normalize_text(text)
        text = re.sub(r"^forall\s+([^.]+)\.\s*", "", text)
        text = text.replace("(", "").replace(")", "").replace(" ", "")
        return text.lower()

    left, right = loose(message_goal), loose(proof_goal)
    return left == right or left in right or right in left


def query_obligations(
    file_path: str,
    owner: Optional[Union[str, ObligationOwner, "Term"]] = None,
    *,
    run: bool = True,
    timeout: int = 60,
    use_disk_cache: bool = False,
    coq_lsp: str = "coq-lsp",
    coqtop: str = "coqtop",
) -> Union[ObligationRegistry, List[ObligationRecord]]:
    """Open a Coq file with CoqPyt and query its obligation registry.

    This is a one-call convenience entry point for scripts and external
    tools.  The file is executed once; all subsequent queries on the returned
    :class:`ObligationRegistry` are in-memory.  Pass ``owner`` to limit the
    analysis result to a single declaration (the Coq file itself is still
    checked once by coq-lsp, but no other owner's records are returned).
    """

    from coqpyt.coq.proof_file import ProofFile

    with ProofFile(
        file_path,
        timeout=timeout,
        use_disk_cache=use_disk_cache,
        coq_lsp=coq_lsp,
        coqtop=coqtop,
    ) as proof_file:
        if run:
            proof_file.run()
        registry = proof_file.obligation_registry()
        if owner is not None:
            return registry.for_owner(owner)
        return registry

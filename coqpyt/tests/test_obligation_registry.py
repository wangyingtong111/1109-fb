"""Unit tests for the declaration-scoped obligation registry.

These tests do not require coq-lsp or Coq; they exercise parsing, stable
identity and order-independent query semantics with synthetic records.
"""

from types import SimpleNamespace

from coqpyt.coq.obligations import (
    ObligationOwner,
    ObligationRecord,
    ObligationRegistry,
    ObligationStatus,
    build_registry_from_proof_file,
    parse_obligation_header,
    parse_obligation_messages,
    parse_program_inventory,
)
from coqpyt.coq.lsp.structs import Position, Range, RangedSpan
from coqpyt.coq.lsp.structs import FlecheDocument
from coqpyt.coq.structs import ProofTerm, Step, Term, TermType

PATH = "/tmp/scenario/obligation_sample.v"


def _rng(line, char=0, end_line=None, end_char=None):
    return Range(Position(line, char), Position(end_line if end_line is not None else line,
                                             end_char if end_char is not None else char + 1))


def _range_key(rng):
    return (rng.start.line, rng.start.character, rng.end.line, rng.end.character)


def _step(text, line, end_line=None):
    return Step(text, " ".join(text.split()), RangedSpan(_rng(line, 0, end_line), None))


class _FakeContext:
    def __init__(self, terms, program_ranges, obligation_ranges):
        self._terms = terms
        self._program_ranges = {_range_key(r) for r in program_ranges}
        self._obligation_ranges = {_range_key(r) for r in obligation_ranges}

    @property
    def terms(self):
        return self._terms

    def attrs(self, step):
        key = _range_key(step.ast.range)
        return [{"v": ["program"]}] if key in self._program_ranges else []

    def term_type(self, step):
        key = _range_key(step.ast.range)
        if key in self._program_ranges:
            return TermType.DEFINITION
        if key in self._obligation_ranges:
            return TermType.OBLIGATION
        return TermType.OTHER

    def append_module_prefix(self, name):
        return name

    def get_term(self, name):
        return self._terms.get(name)


class _FakeProofFile:
    def __init__(self, steps, context, proofs, open_proofs, diagnostics, program):
        self.path = PATH
        self.steps = steps
        self.context = context
        self.proofs = proofs
        self.open_proofs = open_proofs
        self.diagnostics = [SimpleNamespace(message=message) for message in diagnostics]
        self._program = program
        self.goal_calls = 0

    def goals_at(self, position):
        self.goal_calls += 1
        return SimpleNamespace(program=self._program, goals=None)


def _wire_program():
    return [
        [["Id", "first_box"], {"remaining": 1, "obligations": [
            {"name": ["Id", "first_box_obligation_1"], "solved": True},
            {"name": ["Id", "first_box_obligation_2"], "solved": False},
        ]}],
        [["Id", "second_box"], {"remaining": 0, "obligations": [
            {"name": ["Id", "second_box_obligation_1"], "solved": True},
            {"name": ["Id", "second_box_obligation_2"], "solved": True},
        ]}],
    ]


def _obligation_proof(header, line, owner_term, closed=True):
    step = _step(header, line)
    term = Term(step, TermType.OBLIGATION, PATH, [])
    qed = SimpleNamespace(step=SimpleNamespace(short_text="Qed."), goals=None)
    return ProofTerm(term, [], [qed] if closed else [], owner_term), step


def _owner(name, line=1, fingerprint=None):
    return ObligationOwner(
        name=name,
        full_name=name,
        text=f"Program Definition {name} ...",
        line=line,
        fingerprint=fingerprint or f"fp-{name}",
    )


def _record(owner, index, status, goal, line=None):
    return ObligationRecord(
        owner=owner,
        index=index,
        status=status,
        stable_id=f"file.v::{owner.full_name}#{index}@{owner.fingerprint}",
        label=f"Obligation {index} of {owner.name}",
        goal=goal,
        line=line if line is not None else 10 + index,
    )


def test_parse_program_inventory_shape():
    program = [
        [
            ["Id", "first_box"],
            {
                "remaining": 1,
                "obligations": [
                    {
                        "name": ["Id", "first_box_obligation_1"],
                        "solved": True,
                    },
                    {
                        "name": ["Id", "first_box_obligation_2"],
                        "solved": False,
                    },
                ],
            },
        ],
        [
            ["Id", "second_box"],
            {
                "remaining": 2,
                "obligations": [
                    {"name": ["Id", "second_box_obligation_1"], "solved": False},
                ],
            },
        ],
    ]
    inventory = parse_program_inventory(program)
    assert [(item["owner"], item["index"], item["solved"]) for item in inventory] == [
        ("first_box", 1, True),
        ("first_box", 2, False),
        ("second_box", 1, False),
    ]


def test_parse_obligation_header_variants():
    assert parse_obligation_header("Obligation 2 of first_box.") == {
        "index": 2,
        "owner": "first_box",
        "is_next": False,
    }
    assert parse_obligation_header("Next Obligation of second_box.") == {
        "index": None,
        "owner": "second_box",
        "is_next": True,
    }
    parsed = parse_obligation_header("Next Obligation with reflexivity.")
    assert parsed["index"] is None and parsed["owner"] is None and parsed["is_next"]


def test_parse_obligation_messages_extracts_types():
    messages = [
        "first_box has type-checked, generating 2 obligations",
        "Obligation 1 of first_box:\n(forall n : nat, 0 = n -> (fun x => x = 0) 0).",
        "Obligation 2 of first_box:\n(forall n m : nat, S m = n -> S m = S m).",
    ]
    types = parse_obligation_messages(messages)
    assert types[("first_box", 1)].startswith("(forall n : nat")
    assert "S m = S m" in types[("first_box", 2)]


def test_identical_goal_text_does_not_merge_records():
    first = _owner("first_box", line=1, fingerprint="aaa")
    second = _owner("second_box", line=9, fingerprint="bbb")
    identical_goal = "forall n : nat, 0 = n -> 0 = 0"
    records = [
        _record(first, 1, ObligationStatus.CLOSED, identical_goal, line=20),
        _record(first, 2, ObligationStatus.PENDING, "S m = S m", line=30),
        _record(second, 1, ObligationStatus.CLOSED, identical_goal, line=40),
        _record(second, 2, ObligationStatus.CLOSED, "S m = S m", line=50),
    ]
    registry = ObligationRegistry("sample.v", [first, second], records)

    first_records = registry.for_owner("first_box")
    second_records = registry.for_owner("second_box")

    assert [r.index for r in first_records] == [1, 2]
    assert [r.index for r in second_records] == [1, 2]
    assert first_records[0].goal == second_records[0].goal
    assert first_records[0].stable_id != second_records[0].stable_id
    assert len({r.stable_id for r in registry.records}) == 4


def test_reverse_query_order_is_stable():
    first = _owner("first_box")
    second = _owner("second_box")
    records = [
        _record(first, 1, ObligationStatus.CLOSED, "g1"),
        _record(first, 2, ObligationStatus.PENDING, "g2"),
        _record(second, 1, ObligationStatus.PENDING, "g3"),
        _record(second, 2, ObligationStatus.CLOSED, "g4"),
    ]
    registry = ObligationRegistry("sample.v", [first, second], records)

    queried_second_first = registry.for_owner("second_box")
    queried_first_after = registry.for_owner("first_box")

    assert [r.status for r in queried_second_first] == [
        ObligationStatus.PENDING,
        ObligationStatus.CLOSED,
    ]
    assert [r.status for r in queried_first_after] == [
        ObligationStatus.CLOSED,
        ObligationStatus.PENDING,
    ]

    again_second = registry.for_owner("second_box")
    assert [r.stable_id for r in again_second] == [r.stable_id for r in queried_second_first]

    by_owner = registry.by_owner()
    assert list(by_owner.keys()) == ["first_box", "second_box"]
    assert [r.status for r in by_owner["second_box"]] == [
        ObligationStatus.PENDING,
        ObligationStatus.CLOSED,
    ]


def test_pending_closed_unlocated_buckets():
    owner = _owner("prog")
    records = [
        _record(owner, 1, ObligationStatus.PENDING, "p"),
        _record(owner, 2, ObligationStatus.CLOSED, "c"),
        _record(owner, 3, ObligationStatus.ADMITTED, "a"),
        ObligationRecord(
            owner=ObligationOwner(name="orphan", full_name="orphan"),
            index=1,
            status=ObligationStatus.UNLOCATED,
            stable_id="orphan#1",
            located=False,
        ),
    ]
    registry = ObligationRegistry("f.v", [owner, ObligationOwner("orphan", "orphan")], records)
    assert [r.index for r in registry.pending] == [1]
    assert [r.index for r in registry.closed] == [2]
    assert [r.index for r in registry.admitted] == [3]
    assert [r.owner.full_name for r in registry.unlocated] == ["orphan"]
    assert registry.summary()["total"] == 4


def test_document_span_ast_normalization_across_coq_lsp_versions():
    range_dict = {
        "start": {"line": 0, "character": 0},
        "end": {"line": 0, "character": 10},
    }
    completed = {
        "status": "Yes",
        "range": range_dict,
    }
    vernac_record = {"expr": ["tag", ["VernacStartTheoremProof", ["Lemma", ["foo"]]]],
                     "attrs": []}

    # coq-lsp <= 0.2.3: AST wrapper under the legacy "span" key.
    legacy = {"spans": [{"range": range_dict, "span": {"v": vernac_record}}],
              "completed": completed}
    legacy_doc = FlecheDocument.parse(legacy)
    assert legacy_doc.spans[0].span == {"v": vernac_record}

    # coq-lsp >= 0.2.4: bare vernac record under the "ast" key (requested).
    new = {"spans": [{"range": range_dict, "ast": vernac_record}],
           "completed": completed}
    new_doc = FlecheDocument.parse(new)
    assert new_doc.spans[0].span == {"v": vernac_record}

    # Missing AST stays None (callers degrade to empty expressions).
    missing = {"spans": [{"range": range_dict}], "completed": completed}
    assert FlecheDocument.parse(missing).spans[0].span is None


def test_builder_reconciles_inventory_proofs_and_messages():
    first_program_step = _step(
        "Program Definition first_box (n : nat) : { x : nat | x = n } := match n with "
        "| 0 => 0 | S m => S m end.", 10, 14)
    second_program_step = _step(
        "Program Definition second_box (n : nat) : { x : nat | x = n } := match n with "
        "| 0 => 0 | S m => S m end.", 20, 24)
    first_owner = Term(first_program_step, TermType.DEFINITION, PATH, [])
    second_owner = Term(second_program_step, TermType.DEFINITION, PATH, [])
    terms = {"first_box": first_owner, "second_box": second_owner}

    p_f1, s_f1 = _obligation_proof("Obligation 1 of first_box.", 40, first_owner)
    p_s1, s_s1 = _obligation_proof("Obligation 1 of second_box.", 30, second_owner)
    p_s2, s_s2 = _obligation_proof("Obligation 2 of second_box.", 33, second_owner)
    p_f2_open, s_f2 = _obligation_proof("Obligation 2 of first_box.", 50, first_owner, closed=False)

    steps = [
        first_program_step, second_program_step,
        s_s1, s_s2, s_f1, s_f2,
    ]
    context = _FakeContext(
        terms,
        [first_program_step.ast.range, second_program_step.ast.range],
        [s_f1.ast.range, s_f2.ast.range, s_s1.ast.range, s_s2.ast.range],
    )
    diagnostics = [
        "Obligation 1 of first_box:\n(forall n : nat, 0 = n -> (fun x => x = 0) 0).",
        "Obligation 2 of first_box:\n(forall n m : nat, S m = n -> (fun x => x = S m) (S m)).",
        "Obligation 1 of second_box:\n(forall n : nat, 0 = n -> (fun x => x = 0) 0).",
        "Obligation 2 of second_box:\n(forall n m : nat, S m = n -> (fun x => x = S m) (S m)).",
    ]
    pf = _FakeProofFile(
        steps, context, [p_s1, p_s2, p_f1], [p_f2_open], diagnostics, _wire_program()
    )

    registry = build_registry_from_proof_file(pf)

    assert registry.owner_names() == ["first_box", "second_box"]
    first = registry.for_owner("first_box")
    second = registry.for_owner("second_box")
    assert [(r.index, r.status) for r in first] == [
        (1, ObligationStatus.CLOSED),
        (2, ObligationStatus.PENDING),
    ]
    assert [(r.index, r.status) for r in second] == [
        (1, ObligationStatus.CLOSED),
        (2, ObligationStatus.CLOSED),
    ]
    # Identical goal text across owners still yields distinct identities.
    assert first[0].goal == second[0].goal
    assert first[0].stable_id != second[0].stable_id
    assert first[1].proof is p_f2_open
    assert registry.pending[0].stable_id == first[1].stable_id
    # Reverse query order is stable.
    assert [r.status for r in registry.for_owner("second_box")] == [
        ObligationStatus.CLOSED,
        ObligationStatus.CLOSED,
    ]
    assert [r.status for r in registry.for_owner("first_box")] == [
        ObligationStatus.CLOSED,
        ObligationStatus.PENDING,
    ]

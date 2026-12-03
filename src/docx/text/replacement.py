"""Run-aware replacement of literal text fragments.

A template placeholder such as ``{case_no}`` is often split across several runs
after the template was edited in Word, for example ``"{cas"`` in one run and
``"e_no}"`` in the next. Replacing it by flattening ``Paragraph.text`` and
writing the result back through the ``Paragraph.text`` setter rebuilds the whole
paragraph into a single run, discarding bold/italic/underline formatting and
the structure of any hyperlinks and their package relationships.

This module instead maps every character of the concatenated paragraph text back
to the exact ``<w:t>`` node that carries it and rewrites only the text nodes
covered by a match. The replacement is written into the first text node of the
matched range, so it inherits the direct character formatting of the business
fragment the placeholder originally belonged to; every other run, style,
hyperlink and relationship is left untouched.

A match is only accepted inside a single content boundary. The direct runs of a
paragraph form one boundary and each ``<w:hyperlink>`` element forms its own
boundary because it owns an independent relationship (``r:id``). A placeholder
spanning two independent hyperlinks cannot be resolved by merging the two
relationships; it is either reported with the involved boundaries or skipped
under the explicit :class:`ReplacementBoundaryPolicy.SKIP` policy.

All replacements in a batch are planned and validated before any XML is
mutated, so a failure on a later placeholder leaves the original document
tree unchanged.
"""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from docx.oxml.ns import qn
from docx.oxml.text.hyperlink import CT_Hyperlink
from docx.oxml.text.run import CT_R

if TYPE_CHECKING:
    from docx.document import Document
    from docx.opc.rel import Relationships
    from docx.oxml.text.paragraph import CT_P
    from docx.oxml.xmlchemy import BaseOxmlElement
    from docx.text.paragraph import Paragraph

# ---------------------------------------------------------------------------
# Public policy and errors
# ---------------------------------------------------------------------------


class ReplacementBoundaryPolicy(str, Enum):
    """How a match crossing an independent content boundary is handled.

    ``RAISE`` (the default) raises :class:`PlaceholderBoundaryError` without
    changing the document. ``SKIP`` leaves every such occurrence untouched and
    continues with the rest of the batch.
    """

    RAISE = "raise"
    SKIP = "skip"


def coerce_boundary_policy(
    policy: Union[ReplacementBoundaryPolicy, str],
) -> ReplacementBoundaryPolicy:
    """Return a :class:`ReplacementBoundaryPolicy` for an enum or string value."""
    if isinstance(policy, ReplacementBoundaryPolicy):
        return policy
    if isinstance(policy, str):
        try:
            return ReplacementBoundaryPolicy(policy)
        except ValueError:
            pass
    raise ValueError(
        "boundary must be a ReplacementBoundaryPolicy member or one of "
        f"'raise'/'skip', got {policy!r}"
    )


class ReplacementError(ValueError):
    """Base class for errors raised while replacing text fragments."""


class PlaceholderNotFoundError(ReplacementError):
    """A required placeholder does not occur in the declared scope."""

    def __init__(self, placeholder: str, scope: str = "paragraph"):
        self.placeholder = placeholder
        self.scope = scope
        super().__init__(
            f"placeholder {placeholder!r} was not found in the declared {scope} scope"
        )


class BoundaryInfo:
    """Description of one content boundary touched by a cross-boundary match."""

    def __init__(
        self,
        kind: str,
        r_id: Optional[str] = None,
        target_ref: Optional[str] = None,
        anchor: Optional[str] = None,
    ):
        self.kind = kind
        self.r_id = r_id
        self.target_ref = target_ref
        self.anchor = anchor

    def __repr__(self) -> str:
        if self.kind == "paragraph":
            return "paragraph run range"
        details = [f"hyperlink rId={self.r_id!r}"]
        if self.target_ref:
            details.append(f"target={self.target_ref!r}")
        if self.anchor:
            details.append(f"anchor={self.anchor!r}")
        return " ".join(details)


class PlaceholderBoundaryError(ReplacementError):
    """A placeholder match spans boundaries that own independent relationships.

    The matched text cannot be rewritten as one fragment without merging distinct
    hyperlink (or other relationship-bearing) structures.
    """

    def __init__(self, placeholder: str, span_text: str, boundaries: Sequence[BoundaryInfo]):
        self.placeholder = placeholder
        self.span_text = span_text
        self.boundaries: Tuple[BoundaryInfo, ...] = tuple(boundaries)
        described = ", ".join(repr(boundary) for boundary in self.boundaries)
        super().__init__(
            f"placeholder {placeholder!r} (matched text {span_text!r}) spans "
            f"{len(self.boundaries)} independent content boundaries: {described}. "
            "A placeholder must stay within one paragraph run range or within a "
            "single hyperlink; replacing across separate hyperlinks would merge "
            "distinct package relationships. Pass boundary='skip' to leave these "
            "occurrences untouched."
        )


# ---------------------------------------------------------------------------
# Internal planning structures
# ---------------------------------------------------------------------------


class _Atom:
    """One character of the concatenated paragraph text with its XML source."""

    __slots__ = ("ch", "t", "run", "owner", "kind", "r_id", "pos", "editable")

    def __init__(
        self,
        ch: str,
        t: Optional[BaseOxmlElement],
        run: BaseOxmlElement,
        owner: BaseOxmlElement,
        kind: str,
        r_id: Optional[str],
        pos: int,
        editable: bool,
    ):
        self.ch = ch
        self.t = t
        self.run = run
        self.owner = owner
        self.kind = kind
        self.r_id = r_id
        # Character index of this atom inside its owning ``<w:t>`` text node.
        self.pos = pos
        # False for tab/break/hyphen equivalents that cannot be rewritten as text.
        self.editable = editable


class _Edit:
    """A single validated replacement over atom indices ``[start, end)``."""

    __slots__ = ("start", "end", "replacement")

    def __init__(self, start: int, end: int, replacement: str):
        self.start = start
        self.end = end
        self.replacement = replacement


class _Plan:
    """The read-only result of planning replacements for one paragraph."""

    def __init__(
        self,
        atoms: List[_Atom],
        edits: List[_Edit],
        counts: Dict[str, int],
        skipped: Dict[str, int],
    ):
        self.atoms = atoms
        self.edits = edits
        self.counts = counts
        self.skipped = skipped


# ---------------------------------------------------------------------------
# Text enumeration
# ---------------------------------------------------------------------------


def _barrier_text(tag: str, element: BaseOxmlElement) -> str:
    """Plain-text equivalent of a non-``w:t`` run content child."""
    if tag in (qn("w:tab"), qn("w:ptab")):
        return "\t"
    if tag == qn("w:cr"):
        return "\n"
    if tag == qn("w:noBreakHyphen"):
        return "-"
    if tag == qn("w:br"):
        break_type = element.get(qn("w:type"))
        # A missing type defaults to a text-wrapping line break. Page/column
        # breaks have no plain-text equivalent, matching ``CT_Br.__str__``.
        return "\n" if break_type in (None, "textWrapping") else ""
    return ""


def _collect_run_atoms(
    run: BaseOxmlElement,
    owner: BaseOxmlElement,
    kind: str,
    r_id: Optional[str],
    atoms: List[_Atom],
) -> None:
    """Append the characters of one ``<w:r>`` to the paragraph atom stream."""
    content_children = run.xpath(
        "./w:t | ./w:tab | ./w:br | ./w:cr | ./w:noBreakHyphen | ./w:ptab"
    )
    for child in content_children:
        tag = child.tag
        if tag == qn("w:t"):
            text = child.text or ""
            for pos, char in enumerate(text):
                atoms.append(
                    _Atom(char, child, run, owner, kind, r_id, pos, editable=True)
                )
        else:
            for char in _barrier_text(tag, child):
                atoms.append(
                    _Atom(char, None, run, owner, kind, r_id, -1, editable=False)
                )


def collect_atoms(p: CT_P) -> List[_Atom]:
    """Return the ordered character atoms of a ``<w:p>`` element.

    The stream mirrors :attr:`docx.text.paragraph.Paragraph.text` -- direct
    ``w:r`` children and the runs inside direct ``w:hyperlink`` children -- while
    retaining the XML node each character came from.
    """
    atoms: List[_Atom] = []
    for inner in p.inner_content_elements:
        if isinstance(inner, CT_R):
            _collect_run_atoms(inner, p, "paragraph", None, atoms)
        elif isinstance(inner, CT_Hyperlink):
            r_id = inner.rId
            for run in inner.xpath("./w:r"):
                _collect_run_atoms(run, inner, "hyperlink", r_id, atoms)
    return atoms


def _boundary_info(atom: _Atom, rels: Optional[Relationships]) -> BoundaryInfo:
    if atom.kind == "paragraph":
        return BoundaryInfo("paragraph")
    target_ref = None
    anchor = None
    owner = atom.owner
    anchor_attr = owner.get(qn("w:anchor")) if owner is not None else None
    if anchor_attr:
        anchor = anchor_attr
    if rels is not None and atom.r_id:
        try:
            relationship = rels[atom.r_id]
        except KeyError:
            relationship = None
        if relationship is not None:
            target_ref = relationship.target_ref
    return BoundaryInfo("hyperlink", r_id=atom.r_id, target_ref=target_ref, anchor=anchor)


def _distinct_owners(atoms: Sequence[_Atom]) -> List[BaseOxmlElement]:
    owners: List[BaseOxmlElement] = []
    for atom in atoms:
        if not any(atom.owner is owner for owner in owners):
            owners.append(atom.owner)
    return owners


def _iter_literal_occurrences(stream: str, needle: str):
    """Yield ``(start, end)`` spans of every non-overlapping literal occurrence."""
    search_from = 0
    while True:
        start = stream.find(needle, search_from)
        if start < 0:
            return
        end = start + len(needle)
        yield start, end
        search_from = end


# ---------------------------------------------------------------------------
# Planning and application
# ---------------------------------------------------------------------------


def _normalize_specs(
    replacements: Union[Mapping[str, str], Sequence[Tuple[str, str]]],
) -> List[Tuple[str, str]]:
    if isinstance(replacements, Mapping):
        return list(replacements.items())
    return list(replacements)


def plan_paragraph(
    p: CT_P,
    specs: Sequence[Tuple[str, str]],
    *,
    policy: ReplacementBoundaryPolicy,
    strict: bool,
    rels: Optional[Relationships] = None,
    limit: Optional[int] = None,
) -> _Plan:
    """Validate every replacement for one paragraph without mutating it."""
    atoms = collect_atoms(p)
    stream = "".join(atom.ch for atom in atoms)

    counts: Dict[str, int] = {key: 0 for key, _value in specs}
    skipped: Dict[str, int] = {key: 0 for key, _value in specs}
    edits: List[_Edit] = []
    claimed_ranges: List[Tuple[int, int]] = []

    for placeholder, value in specs:
        if not isinstance(placeholder, str) or placeholder == "":
            raise ValueError("placeholder must be a non-empty string")
        if not isinstance(value, str):
            raise TypeError("replacement value must be a string")

        occurrences = list(_iter_literal_occurrences(stream, placeholder))
        if limit is not None:
            occurrences = occurrences[:limit]

        for start, end in occurrences:
            range_atoms = atoms[start:end]
            if any(not atom.editable for atom in range_atoms):
                raise ReplacementError(
                    f"placeholder {placeholder!r} at character offset {start} "
                    "includes a tab, line break or other non-text run content; "
                    "a literal fragment replacement cannot rewrite that span"
                )

            owners = _distinct_owners(range_atoms)
            if len(owners) > 1:
                if policy is ReplacementBoundaryPolicy.RAISE:
                    boundary_atoms: List[_Atom] = []
                    seen_owners: List[BaseOxmlElement] = []
                    for atom in range_atoms:
                        if not any(atom.owner is owner for owner in seen_owners):
                            seen_owners.append(atom.owner)
                            boundary_atoms.append(atom)
                    boundaries = [_boundary_info(atom, rels) for atom in boundary_atoms]
                    raise PlaceholderBoundaryError(
                        placeholder, stream[start:end], boundaries
                    )
                skipped[placeholder] += 1
                continue

            if any(start < claimed_end and end > claimed_start
                   for claimed_start, claimed_end in claimed_ranges):
                raise ReplacementError(
                    f"placeholder {placeholder!r} overlaps another placeholder "
                    "in the same text fragment; replace the overlapping fields "
                    "as one declared fragment or use non-overlapping placeholders"
                )

            edits.append(_Edit(start, end, value))
            claimed_ranges.append((start, end))
            counts[placeholder] += 1

        if strict and counts[placeholder] == 0:
            raise PlaceholderNotFoundError(placeholder)

    return _Plan(atoms, edits, counts, skipped)


def _set_text_node(t: BaseOxmlElement, text: str) -> None:
    """Assign text to a ``<w:t>`` node, preserving leading/trailing spaces."""
    t.text = text
    if text != text.strip():
        t.set(qn("xml:space"), "preserve")


def _cleanup_emptied_runs(runs: Sequence[BaseOxmlElement]) -> None:
    """Remove emptied text nodes and runs that no longer carry content."""
    for run in runs:
        for text_node in run.xpath("./w:t"):
            if not (text_node.text or ""):
                run.remove(text_node)
        if not run.xpath("./*[not(self::w:rPr)]"):
            parent = run.getparent()
            if parent is not None:
                parent.remove(run)


def apply_plan(plan: _Plan) -> None:
    """Apply a validated plan to its paragraph XML tree.

    Edits are applied from the end of the stream backwards so that character
    indices recorded against the original text remain valid when several edits
    share a ``<w:t>`` node.
    """
    affected_runs: List[BaseOxmlElement] = []
    for edit in sorted(plan.edits, key=lambda item: item.start, reverse=True):
        first_atom = plan.atoms[edit.start]
        last_atom = plan.atoms[edit.end - 1]
        t_first = first_atom.t
        t_last = last_atom.t
        assert t_first is not None and t_last is not None

        if t_first is t_last:
            current_text = t_first.text or ""
            new_text = (
                current_text[:first_atom.pos]
                + edit.replacement
                + current_text[last_atom.pos + 1 :]
            )
            _set_text_node(t_first, new_text)
        else:
            first_text = t_first.text or ""
            _set_text_node(t_first, first_text[: first_atom.pos] + edit.replacement)

            last_text = t_last.text or ""
            _set_text_node(t_last, last_text[last_atom.pos + 1 :])

            for atom in plan.atoms[edit.start : edit.end]:
                if atom.t is not None and atom.t is not t_first and atom.t is not t_last:
                    _set_text_node(atom.t, "")

        for atom in plan.atoms[edit.start : edit.end]:
            run = atom.run
            if run is not None and not any(run is existing for existing in affected_runs):
                affected_runs.append(run)

    _cleanup_emptied_runs(affected_runs)


# ---------------------------------------------------------------------------
# Public entry points used by the Paragraph and Document proxies
# ---------------------------------------------------------------------------


def replace_text_in_paragraph(
    paragraph: Paragraph,
    text: str,
    replacement: str,
    *,
    boundary: Union[ReplacementBoundaryPolicy, str] = ReplacementBoundaryPolicy.RAISE,
    count: Optional[int] = None,
) -> int:
    """Replace literal `text` across runs in `paragraph`, preserving formatting.

    Returns the number of occurrences replaced. See module documentation for the
    boundary and atomicity rules.
    """
    policy = coerce_boundary_policy(boundary)
    plan = plan_paragraph(
        paragraph._p,
        [(text, replacement)],
        policy=policy,
        strict=False,
        rels=paragraph.part.rels,
        limit=count,
    )
    apply_plan(plan)
    return plan.counts[text]


def replace_placeholders_in_paragraph(
    paragraph: Paragraph,
    placeholders: Union[Mapping[str, str], Sequence[Tuple[str, str]]],
    *,
    boundary: Union[ReplacementBoundaryPolicy, str] = ReplacementBoundaryPolicy.RAISE,
    strict: bool = False,
) -> Dict[str, int]:
    """Atomically replace each placeholder key with its value in `paragraph`.

    All ranges are validated before the XML tree is modified. Returns a mapping
    of placeholder to the number of occurrences replaced. When `strict` is true,
    a placeholder absent from the paragraph raises
    :class:`PlaceholderNotFoundError`.
    """
    policy = coerce_boundary_policy(boundary)
    specs = _normalize_specs(placeholders)
    plan = plan_paragraph(
        paragraph._p, specs, policy=policy, strict=strict, rels=paragraph.part.rels
    )
    apply_plan(plan)
    return dict(plan.counts)


def replace_placeholders_in_document(
    document: Document,
    placeholders: Union[Mapping[str, str], Sequence[Tuple[str, str]]],
    *,
    boundary: Union[ReplacementBoundaryPolicy, str] = ReplacementBoundaryPolicy.RAISE,
    strict: bool = False,
) -> Dict[str, int]:
    """Atomically replace placeholders across the direct body paragraphs.

    Every paragraph is planned first; only when all ranges validate are the
    edits applied. A failure in any paragraph leaves the whole document unchanged.
    Paragraphs inside table cells, headers and footers are separate declared
    scopes and should be replaced via their own ``Paragraph`` objects.
    """
    policy = coerce_boundary_policy(boundary)
    specs = _normalize_specs(placeholders)

    plans = [
        plan_paragraph(
            paragraph._p,
            specs,
            policy=policy,
            strict=False,
            rels=paragraph.part.rels,
        )
        for paragraph in document.paragraphs
    ]

    totals: Dict[str, int] = {key: 0 for key, _value in specs}
    for plan in plans:
        for key, replaced in plan.counts.items():
            totals[key] += replaced

    if strict:
        for key, _value in specs:
            if totals[key] == 0:
                raise PlaceholderNotFoundError(key, scope="document body")

    for plan in plans:
        apply_plan(plan)
    return totals

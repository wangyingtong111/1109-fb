"""Business markers for individual picture instances.

The same image bytes are normally stored once as an image part and shared by every
``<a:blip>`` reference to it (python-docx reuses the image part and, within a story
part, the relationship to it).  A business marker must therefore never be keyed on the
shared image part or on the shared ``r:embed`` relationship id: two occurrences with
identical bytes would then synchronize to one marker.

Instead, each *occurrence* is its own ``<wp:inline>``/``<wp:docPr>`` element and carries
its own business marker, per-occurrence description (the 说明, stored in the standard
``wp:docPr/@descr`` attribute), stable instance id, provenance source and business
material sequence number.  Because the metadata lives on the drawing node itself,
locating a marker is independent of the current paragraph/shape position and survives
save/reload, inserting other pictures before it, deleting other occurrences, copying a
marked paragraph and appending paragraphs from another document.
"""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass
from io import BytesIO
from typing import TYPE_CHECKING, Iterator, Sequence

from lxml import etree

from docx.exceptions import MarkerAmbiguousError
from docx.oxml.ns import qn
from docx.shape import InlineShape

if TYPE_CHECKING:
    from docx.document import Document
    from docx.oxml.shape import CT_Inline
    from docx.text.paragraph import Paragraph

#: Private extension namespace holding the per-instance business marker record.
GSB_NS = "https://schemas.gsb.local/office/word/2026/picture-business"
GSB_PREFIX = "gsb"

#: Default provenance label used when no explicit source is supplied.
DEFAULT_SOURCE = "default"

#: Copy/append policy: keep the business marker and source lineage, but give the new
#: embedding occurrence a fresh instance id, drawing id and material index.
MARKER_POLICY_PRESERVE_SOURCE = "preserve_source"

#: Copy/append policy: strip the business marker metadata from the new occurrence,
#: leaving an ordinary unmarked picture insertion.
MARKER_POLICY_STRIP = "strip"

_MARKER_POLICIES = (MARKER_POLICY_PRESERVE_SOURCE, MARKER_POLICY_STRIP)

# -- make lxml serialize the extension attributes with the stable ``gsb`` prefix ----
etree.register_namespace(GSB_PREFIX, GSB_NS)


def new_instance_id() -> str:
    """Return a fresh stable token for one picture embedding occurrence."""
    return "gsb-pic-%s" % uuid.uuid4().hex


def _root_element(element):
    root = element
    while root.getparent() is not None:
        root = root.getparent()
    return root


def collect_used_ids(root) -> set[int]:
    """All numeric ``@id`` values present anywhere in the story XML."""
    return {int(value) for value in root.xpath("//@id") if str(value).isdigit()}


def next_material_index(root) -> int:
    """Next unused business material sequence number in `root` (1-based).

    The index is a persisted business sequence, so it is computed from the records
    already stored on drawing nodes rather than from the current document position.
    """
    used = [int(value) for value in root.xpath("//@gsb:material-index") if str(value).isdigit()]
    return max(used) + 1 if used else 1


def register_shape_marker(
    shape: InlineShape,
    marker: str,
    *,
    note: str | None = None,
    description: str | None = None,
    material_index: int | None = None,
    source: str | None = None,
    root=None,
) -> InlineShape:
    """Attach (or refresh) the business marker record of one picture `shape`.

    Mints a stable instance id when the occurrence does not already have one and
    assigns the next material sequence number when `material_index` is not given.
    """
    if marker is None or not str(marker).strip():
        raise ValueError("a business marker requires a non-empty marker string")

    doc_pr = shape._inline.docPr
    doc_pr.gsb_marker = str(marker)
    if doc_pr.gsb_uid is None:
        doc_pr.gsb_uid = new_instance_id()

    if source is not None:
        doc_pr.gsb_source = str(source)
    elif doc_pr.gsb_source is None:
        doc_pr.gsb_source = DEFAULT_SOURCE

    note_value = note if note is not None else description
    if note_value is not None:
        doc_pr.descr = note_value

    if material_index is None:
        index_root = root if root is not None else _root_element(shape._inline)
        material_index = next_material_index(index_root)
    shape.material_index = int(material_index)
    return shape


def remap_image_relationships(new_paragraph_element, source_part, target_part) -> None:
    """Rebind every ``a:blip/@r:embed`` in a copied paragraph to `target_part`.

    Image bytes are registered through the target story part's normal image machinery,
    so identical bytes continue to resolve to the same shared image part instead of
    duplicating the binary.
    """
    source_rels = getattr(source_part, "rels", None)
    for blip in new_paragraph_element.xpath(".//a:blip"):
        old_r_id = blip.get(qn("r:embed"))
        if not old_r_id or source_rels is None or old_r_id not in source_rels:
            continue
        rel = source_rels[old_r_id]
        if getattr(rel, "is_external", False):
            continue
        image_blob = rel.target_part.blob
        new_r_id, _image = target_part.get_or_add_image(BytesIO(image_blob))
        blip.set(qn("r:embed"), new_r_id)


def rehome_copied_inlines(
    copied_root,
    *,
    marker_policy: str = MARKER_POLICY_PRESERVE_SOURCE,
    source: str | None = None,
    material_index: int | None = None,
    id_root=None,
    default_source: str = DEFAULT_SOURCE,
) -> list[InlineShape]:
    """Give copied drawing occurrences independent identities.

    Every copied ``<wp:inline>`` receives a fresh unique ``wp:docPr/@id``.  Under
    ``preserve_source`` the business marker/source/description lineage is retained but
    a fresh stable instance id and a fresh material index are assigned to the new
    occurrence; under ``strip`` the business metadata is removed.
    """
    if marker_policy not in _MARKER_POLICIES:
        raise ValueError(
            "marker_policy must be one of %s, got %r" % (", ".join(_MARKER_POLICIES), marker_policy)
        )

    id_root = id_root if id_root is not None else _root_element(copied_root)
    used_ids = collect_used_ids(id_root)
    next_index = material_index
    shapes: list[InlineShape] = []

    for inline in copied_root.xpath(".//wp:inline"):
        shape = InlineShape(inline)
        doc_pr = inline.docPr

        new_drawing_id = max(used_ids, default=0) + 1
        used_ids.add(new_drawing_id)
        doc_pr.id = new_drawing_id

        was_marked = shape.is_business_marked

        if marker_policy == MARKER_POLICY_STRIP:
            doc_pr.gsb_marker = None
            doc_pr.gsb_uid = None
            doc_pr.gsb_source = None
            doc_pr.gsb_material_index = None
            shapes.append(shape)
            continue

        if not was_marked:
            # A plain (unmarked) picture copy stays a plain insertion; only the
            # duplicate drawing id is refreshed above.
            shapes.append(shape)
            continue

        # The copy is a new embedding occurrence: never reuse the source instance id.
        doc_pr.gsb_uid = new_instance_id()

        if source is not None:
            doc_pr.gsb_source = str(source)
        elif doc_pr.gsb_source is None:
            doc_pr.gsb_source = default_source

        if next_index is None:
            next_index = next_material_index(id_root)
        doc_pr.gsb_material_index = str(int(next_index))
        next_index += 1

        shapes.append(shape)

    return shapes


def copy_paragraph_after(
    paragraph: "Paragraph",
    *,
    marker_policy: str = MARKER_POLICY_PRESERVE_SOURCE,
    source: str | None = None,
    material_index: int | None = None,
):
    """Deep-copy `paragraph` immediately after it and rehome its picture markers.

    Returns the new ``<w:p>`` element.  Relationship ids stay valid because the copy
    remains in the same package.
    """
    source_p = paragraph._p
    new_p = copy.deepcopy(source_p)
    source_p.addnext(new_p)
    rehome_copied_inlines(
        new_p,
        marker_policy=marker_policy,
        source=source,
        material_index=material_index,
        id_root=_root_element(source_p),
    )
    return new_p


def append_paragraph_to_document(
    document: "Document",
    paragraph: "Paragraph",
    *,
    marker_policy: str = MARKER_POLICY_PRESERVE_SOURCE,
    source: str | None = None,
    material_index: int | None = None,
):
    """Append a (possibly foreign-document) paragraph to `document`'s body.

    Image relationships are rebound through the target package so identical image bytes
    keep sharing one image part, and copied markers are rehomed according to
    `marker_policy`/`source`.  The new ``<w:p>`` element is returned.
    """
    dst_element = document._element
    dst_part = document.part
    src_p = paragraph._p
    src_part = paragraph.part

    new_p = copy.deepcopy(src_p)
    remap_image_relationships(new_p, src_part, dst_part)

    body = dst_element.body
    sect_pr = body.find(qn("w:sectPr"))
    if sect_pr is not None:
        sect_pr.addprevious(new_p)
    else:
        body.append(new_p)

    default_source = getattr(document, "business_source", DEFAULT_SOURCE)
    rehome_copied_inlines(
        new_p,
        marker_policy=marker_policy,
        source=source,
        material_index=material_index,
        id_root=dst_element,
        default_source=default_source,
    )
    return new_p


@dataclass(frozen=True)
class PictureMarkerRecord:
    """Read-only snapshot of one registered picture instance.

    `position` is the current 1-based ordinal of the shape among *all* inline pictures
    in document order and may change when content is inserted; `material_index` and
    `instance_id` are the stable business locators.
    """

    marker: str
    note: str | None
    material_index: int | None
    instance_id: str
    source: str
    position: int
    r_id: str | None
    image_partname: str | None

    @property
    def description(self) -> str | None:
        """Alias for :attr:`note`."""
        return self.note

    def as_dict(self) -> dict:
        return {
            "marker": self.marker,
            "note": self.note,
            "description": self.note,
            "material_index": self.material_index,
            "instance_id": self.instance_id,
            "source": self.source,
            "position": self.position,
            "r_id": self.r_id,
            "image_partname": self.image_partname,
        }


class PictureMarkers:
    """Collection of business-registered picture instances in one document.

    Iteration yields the :class:`~docx.shape.InlineShape` proxies that carry a business
    marker, in document order.  Lookup is position-independent: use :meth:`get` with a
    marker name (optionally disambiguated by `source`), `material_index` or
    `instance_id`.  A missing registration always resolves to |None|.
    """

    def __init__(self, document: "Document") -> None:
        self._document = document
        self._element = document._element
        self._part = document.part

    def _all_shapes(self) -> list[InlineShape]:
        return [InlineShape(inline) for inline in self._element.xpath("//wp:inline")]

    def __iter__(self) -> Iterator[InlineShape]:
        return (shape for shape in self._all_shapes() if shape.is_business_marked)

    def __len__(self) -> int:
        return sum(1 for _ in self)

    def __contains__(self, marker: object) -> bool:
        return any(shape.marker == marker for shape in self)

    def _matches(
        self,
        marker: str | None = None,
        *,
        source: str | None = None,
        instance_id: str | None = None,
        material_index: int | str | None = None,
    ) -> list[InlineShape]:
        wanted_index = None if material_index is None else int(material_index)
        matches: list[InlineShape] = []
        for shape in self:
            if marker is not None and shape.marker != marker:
                continue
            if source is not None and shape.marker_source != source:
                continue
            if instance_id is not None and shape.instance_id != instance_id:
                continue
            if wanted_index is not None and shape.material_index != wanted_index:
                continue
            matches.append(shape)
        return matches

    def get(
        self,
        marker: str | None = None,
        *,
        business_marker: str | None = None,
        source: str | None = None,
        instance_id: str | None = None,
        material_index: int | str | None = None,
    ) -> InlineShape | None:
        """Return the unique registered instance matching the locators, or |None|.

        Returns |None| when no registered location matches (the conservative "missing"
        result); other instances remain readable through the same collection.

        Raises :class:`MarkerAmbiguousError` when several instances match and the
        locators do not narrow to one, so a same-named marker from another source can
        never be targeted by accident.
        """
        if marker is None and business_marker is not None:
            marker = business_marker
        matches = self._matches(
            marker, source=source, instance_id=instance_id, material_index=material_index
        )
        if not matches:
            return None
        if len(matches) == 1:
            return matches[0]
        details = [
            "marker=%r source=%r material_index=%r instance_id=%r"
            % (shape.marker, shape.marker_source, shape.material_index, shape.instance_id)
            for shape in matches
        ]
        raise MarkerAmbiguousError(
            "marker lookup matched %d picture instances: %s; disambiguate with "
            "source, material_index or instance_id" % (len(matches), "; ".join(details))
        )

    def get_all(self, marker: str | None = None, **kwargs) -> list[InlineShape]:
        """Return every registered instance matching the locators (never raises)."""
        return self._matches(marker, **kwargs)

    def by_material_index(self, material_index: int | str) -> InlineShape | None:
        """Locate the instance registered with business material sequence number."""
        return self.get(material_index=material_index)

    def by_instance_id(self, instance_id: str) -> InlineShape | None:
        """Locate the instance by its stable unique embedding token."""
        return self.get(instance_id=instance_id)

    def register(
        self,
        shape: InlineShape | CT_Inline,
        marker: str,
        *,
        note: str | None = None,
        description: str | None = None,
        material_index: int | None = None,
        source: str | None = None,
    ) -> InlineShape:
        """Register a business marker on an existing inline shape element."""
        if not isinstance(shape, InlineShape):
            shape = InlineShape(shape)
        return register_shape_marker(
            shape,
            marker,
            note=note,
            description=description,
            material_index=material_index,
            source=source,
            root=self._element,
        )

    @property
    def records(self) -> list[PictureMarkerRecord]:
        """Snapshot records for every registered instance in document order.

        This is the single read interface used by both archive-preview and formal
        illustration flows to confirm the attached attachment sequence numbers and the
        shared image part each occurrence points at.
        """
        records: list[PictureMarkerRecord] = []
        for position, shape in enumerate(self._all_shapes(), start=1):
            if not shape.is_business_marked:
                continue
            r_id: str | None = None
            image_partname: str | None = None
            blips = shape._inline.xpath(".//a:blip")
            if blips:
                r_id = blips[0].get(qn("r:embed"))
            if r_id is not None:
                try:
                    rel = self._part.rels[r_id]
                    image_partname = str(rel.target_part.partname)
                except (KeyError, AttributeError):
                    image_partname = None
            records.append(
                PictureMarkerRecord(
                    marker=shape.marker or "",
                    note=shape.note,
                    material_index=shape.material_index,
                    instance_id=shape.instance_id or "",
                    source=shape.marker_source or DEFAULT_SOURCE,
                    position=position,
                    r_id=r_id,
                    image_partname=image_partname,
                )
            )
        return records

    def reconcile_identities(self) -> list[InlineShape]:
        """Repair duplicate/missing stable ids after low-level XML copies or merges.

        Raw ``copy.deepcopy`` of a marked paragraph duplicates the instance id and
        drawing id.  This assigns fresh unique tokens to duplicates so every registered
        occurrence remains individually addressable. It does not renumber business
        material indices.
        """
        used_ids = collect_used_ids(self._element)
        seen_uids: set[str] = set()
        seen_docpr_ids: set[str] = set()
        changed: list[InlineShape] = []

        for doc_pr in self._element.xpath("//wp:docPr"):
            doc_id = doc_pr.get("id")
            if doc_id is None or doc_id in seen_docpr_ids:
                new_id = max(used_ids, default=0) + 1
                used_ids.add(new_id)
                doc_pr.set("id", str(new_id))
            else:
                seen_docpr_ids.add(doc_id)

        for shape in self._all_shapes():
            if not shape.is_business_marked:
                continue
            uid = shape.instance_id
            if not uid or uid in seen_uids:
                shape.instance_id = new_instance_id()
                changed.append(shape)
            else:
                seen_uids.add(uid)

        return changed


__all__: Sequence[str] = (
    "GSB_NS",
    "DEFAULT_SOURCE",
    "MARKER_POLICY_PRESERVE_SOURCE",
    "MARKER_POLICY_STRIP",
    "PictureMarkerRecord",
    "PictureMarkers",
    "append_paragraph_to_document",
    "copy_paragraph_after",
    "new_instance_id",
    "register_shape_marker",
    "rehome_copied_inlines",
)

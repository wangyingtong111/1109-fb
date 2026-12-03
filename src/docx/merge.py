"""Support for merging the block content of one document into another.

The central operation is :func:`merge_documents`, also available as
:meth:`docx.document.Document.merge`. It appends the block items (paragraphs and
tables) of a source document to a target document, carrying along the style
definitions those blocks actually use.

When a style used by the incoming content collides with a style already defined in
the target (same style id or same name) the two definitions are kept distinct by
default: the incoming style is imported under a new, deterministically-generated
style id and name, and only the incoming content is re-pointed to it. Styles and
style references already present in the target document are never rewritten to make
incoming content match. A caller that knows two same-named styles are fully
synonymous can opt into sharing the existing definition with
|StyleConflictPolicy.REUSE_EQUIVALENT|.
"""

from __future__ import annotations

import hashlib
from copy import deepcopy
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Dict, List, Tuple

from docx.exceptions import PythonDocxError
from docx.oxml.ns import qn

if TYPE_CHECKING:
    from docx.document import Document
    from docx.oxml.styles import CT_Style, CT_Styles


class StyleConflictPolicy(Enum):
    """How to handle an incoming style that collides with an existing target style."""

    PRESERVE = "preserve"
    """Keep both definitions; import the incoming style under a new id (default)."""

    REUSE_EQUIVALENT = "reuse-equivalent"
    """Caller-declared synonym reuse: when the colliding definitions are equivalent,
    map the incoming content to the existing target style instead of importing a
    copy. Non-equivalent collisions are still preserved as with |PRESERVE|."""


class MergeError(PythonDocxError):
    """Base class for errors raised while merging documents."""


class MissingBaseStyleError(MergeError):
    """Raised when a style used by the merged content declares a base style
    (`w:basedOn`) that is not defined in the source document.

    The `affected_paragraphs` attribute lists ``(block_index, text_preview)`` pairs
    identifying the actual paragraphs whose formatting depends on the missing parent,
    so the caller can locate the impacted content.
    """

    def __init__(
        self,
        style_id: str,
        base_style_id: str,
        affected_paragraphs: List[Tuple[int, str]],
    ):
        self.style_id = style_id
        self.base_style_id = base_style_id
        self.affected_paragraphs = affected_paragraphs
        preview = "; ".join(
            "block %d: %r" % (index, text) for index, text in affected_paragraphs[:5]
        )
        super(MissingBaseStyleError, self).__init__(
            "style '%s' is based on '%s', which is not defined in the source document;"
            " affected paragraphs: %s" % (style_id, base_style_id, preview)
        )


@dataclass
class MergeReport:
    """Summary of a completed merge.

    `style_id_map` maps each imported source style id to the style id its content
    references in the merged document. `imported_style_ids` are the style ids newly
    added to the target; `reused_style_ids` are target style ids that incoming
    content was mapped onto without adding a definition (synonym reuse or repeat
    import of the same source). `block_count` is the number of block items merged.
    """

    style_id_map: Dict[str, str] = field(default_factory=dict)
    imported_style_ids: Tuple[str, ...] = ()
    reused_style_ids: Tuple[str, ...] = ()
    block_count: int = 0


def merge_documents(
    target: Document,
    source: Document,
    *,
    policy: StyleConflictPolicy = StyleConflictPolicy.PRESERVE,
) -> MergeReport:
    """Append the block content of `source` to `target` and return a |MergeReport|.

    Style definitions used by the merged content are carried over according to
    `policy`; see module docstring. The merge is atomic: if it fails (for example
    with |MissingBaseStyleError|), `target` is left unmodified and the merge can be
    retried after correcting the source.
    """
    return _MergeSession(target, source, policy).execute()


class _MergeSession:
    """Orchestrates a single merge of `source` content into `target`."""

    def __init__(self, target: Document, source: Document, policy: StyleConflictPolicy):
        self._target = target
        self._source = source
        self._policy = policy

    def execute(self) -> MergeReport:
        """Perform the merge, validating fully before mutating the target."""
        blocks = self._src_body.inner_content_elements
        if not blocks:
            return MergeReport()
        self._blocks = blocks
        closure = self._used_style_closure(self._collect_used_style_ids(blocks))
        style_id_map, style_clones, imported, reused = self._plan_style_imports(closure)
        content_clones = self._remapped_content_clones(blocks, style_id_map)
        # -- everything is validated and prepared; only now mutate the target --
        for style_clone in style_clones:
            self._tgt_styles.append(style_clone)
        self._append_content(content_clones)
        return MergeReport(
            style_id_map=style_id_map,
            imported_style_ids=tuple(imported),
            reused_style_ids=tuple(reused),
            block_count=len(blocks),
        )

    # -- source/target element access -------------------------------------------

    @property
    def _src_body(self):
        return self._source.element.body

    @property
    def _src_styles(self) -> CT_Styles:
        return self._source.styles.element

    @property
    def _tgt_styles(self) -> CT_Styles:
        return self._target.styles.element

    @property
    def _src_style_by_id(self) -> Dict[str, CT_Style]:
        return {s.styleId: s for s in self._src_styles.style_lst}

    # -- style usage analysis ----------------------------------------------------

    @staticmethod
    def _collect_used_style_ids(blocks) -> List[str]:
        """Style ids referenced by `w:pStyle`, `w:rStyle`, and `w:tblStyle` anywhere
        within `blocks`, in first-use order."""
        used: List[str] = []
        for block in blocks:
            for ref in block.xpath(".//w:pStyle | .//w:rStyle | .//w:tblStyle"):
                style_id = ref.get(qn("w:val"))
                if style_id is not None and style_id not in used:
                    used.append(style_id)
        return used

    def _used_style_closure(self, used_ids: List[str]) -> List[str]:
        """Style ids that must be present in the target for the merged content.

        Starts from the styles directly referenced by the content and adds every
        level of the `w:basedOn` inheritance chain, plus `w:next`/`w:link` targets
        defined in the source, so each effective layer remains resolvable after any
        renaming. Bases appear before their dependents. Raises
        |MissingBaseStyleError| when a used style declares a base style the source
        does not define.
        """
        src_by_id = self._src_style_by_id
        ordered: List[str] = []
        visited = set()

        def visit(style_id: str) -> None:
            if style_id in visited:
                return
            visited.add(style_id)
            style = src_by_id.get(style_id)
            if style is None:
                # reference to a style the source does not define (latent); nothing
                # to import, the reference is carried over unchanged
                return
            base_id = style.basedOn_val
            if base_id is not None:
                if base_id not in src_by_id:
                    raise MissingBaseStyleError(
                        style_id, base_id, self._affected_paragraphs(style_id)
                    )
                visit(base_id)
            ordered.append(style_id)
            for ref_id in self._next_and_link_ids(style):
                visit(ref_id)

        for style_id in used_ids:
            visit(style_id)
        return ordered

    @staticmethod
    def _next_and_link_ids(style: CT_Style) -> List[str]:
        """Style ids referenced by `w:next` and `w:link` children of `style`."""
        return [
            val
            for val in (
                elm.get(qn("w:val")) for elm in style.xpath("./w:next | ./w:link")
            )
            if val is not None
        ]

    def _affected_paragraphs(self, style_id: str) -> List[Tuple[int, str]]:
        """``(block_index, text_preview)`` for each merged paragraph whose style
        inheritance chain passes through `style_id`."""
        based_on = {sid: s.basedOn_val for sid, s in self._src_style_by_id.items()}
        affected = []
        for index, block in enumerate(self._blocks):
            paragraphs = block.xpath(".//w:p")
            if block.tag == qn("w:p"):
                paragraphs.insert(0, block)
            for paragraph in paragraphs:
                chain_id = next(iter(paragraph.xpath("./w:pPr/w:pStyle/@w:val")), None)
                seen = set()
                while chain_id is not None and chain_id not in seen:
                    if chain_id == style_id:
                        text = "".join(paragraph.xpath(".//w:t/text()")).strip()
                        affected.append((index, text[:40]))
                        break
                    seen.add(chain_id)
                    chain_id = based_on.get(chain_id)
        return affected

    # -- style import planning ---------------------------------------------------

    def _plan_style_imports(self, closure: List[str]):
        """Decide the target style id for each style in `closure` and prepare the
        `w:style` element clones to append, without touching the target yet."""
        src_by_id = self._src_style_by_id
        tgt_by_id = {s.styleId: s for s in self._tgt_styles.style_lst}
        tgt_by_name = {
            s.name_val: s for s in self._tgt_styles.style_lst if s.name_val is not None
        }
        style_id_map: Dict[str, str] = {}
        planned_ids = set()
        style_clones = []
        imported: List[str] = []
        reused: List[str] = []

        for src_id in closure:
            src_style = src_by_id[src_id]
            conflict = tgt_by_id.get(src_id)
            if conflict is None:
                conflict = tgt_by_name.get(src_style.name_val)
            if conflict is not None and (
                self._policy is StyleConflictPolicy.REUSE_EQUIVALENT
                and _style_signature(src_style) == _style_signature(conflict)
            ):
                style_id_map[src_id] = conflict.styleId
                reused.append(conflict.styleId)
                continue
            if conflict is None:
                new_id, new_name = src_id, None
            else:
                digest = hashlib.sha1(_style_signature(src_style)).hexdigest()[:8]
                new_id = "%s_m%s" % (src_id, digest)
                new_name = "%s (m%s)" % (src_style.name_val or src_id, digest)
            if new_id in tgt_by_id or new_id in planned_ids:
                # deterministic rename lands on an existing definition: this is a
                # repeat import of the same source style, reuse it
                style_id_map[src_id] = new_id
                reused.append(new_id)
                continue
            style_clones.append(self._import_clone(src_style, new_id, new_name))
            planned_ids.add(new_id)
            style_id_map[src_id] = new_id
            imported.append(new_id)

        self._remap_clone_references(style_clones, style_id_map)
        return style_id_map, style_clones, imported, reused

    @staticmethod
    def _import_clone(src_style: CT_Style, new_id: str, new_name: str | None) -> CT_Style:
        """Deep copy of `src_style` prepared for the target styles part."""
        clone = deepcopy(src_style)
        clone.styleId = new_id
        if new_name is not None:
            clone.name_val = new_name
        # an imported style must never displace the target's default for its type
        clone.default = None
        return clone

    @staticmethod
    def _remap_clone_references(style_clones, style_id_map: Dict[str, str]) -> None:
        """Re-point `w:basedOn`/`w:next`/`w:link` references in imported clones.

        References to styles that were themselves imported are mapped to their new
        ids so the inheritance chain stays traceable after renaming. `w:next` and
        `w:link` references to styles not carried over are dropped rather than left
        dangling into the target.
        """
        for clone in style_clones:
            for ref in clone.xpath("./w:basedOn | ./w:next | ./w:link"):
                val = ref.get(qn("w:val"))
                if val in style_id_map:
                    ref.set(qn("w:val"), style_id_map[val])
                elif ref.tag != qn("w:basedOn"):
                    clone.remove(ref)

    # -- content -----------------------------------------------------------------

    @staticmethod
    def _remapped_content_clones(blocks, style_id_map: Dict[str, str]):
        """Deep copies of `blocks` with style references re-pointed per
        `style_id_map`."""
        clones = []
        for block in blocks:
            clone = deepcopy(block)
            for ref in clone.xpath(".//w:pStyle | .//w:rStyle | .//w:tblStyle"):
                val = ref.get(qn("w:val"))
                if val in style_id_map:
                    ref.set(qn("w:val"), style_id_map[val])
            clones.append(clone)
        return clones

    def _append_content(self, content_clones) -> None:
        """Append `content_clones` to the target body, ahead of its sectPr."""
        body = self._target.element.body
        sectPr = body.sectPr
        for clone in content_clones:
            if sectPr is not None:
                sectPr.addprevious(clone)
            else:
                body.append(clone)


def _style_signature(style: CT_Style) -> bytes:
    """Canonical byte string capturing the effective definition of `style`.

    Two styles with equal signatures are fully synonymous. The style id and any
    `w:rsid` revision-save ids are excluded, since they carry no formatting
    meaning; the style name is included.
    """
    parts: List[str] = []

    def walk(elm) -> None:
        parts.append(elm.tag)
        for key, value in sorted(elm.attrib.items()):
            local = key.rsplit("}", 1)[-1]
            if local.startswith("rsid"):
                continue
            if elm.tag == qn("w:style") and local == "styleId":
                continue
            parts.append("%s=%s" % (key, value))
        text = (elm.text or "").strip()
        if text:
            parts.append(text)
        for child in elm:
            if child.tag == qn("w:rsid"):
                continue
            walk(child)
        parts.append("/")

    walk(style)
    return "\x00".join(parts).encode("utf-8")

"""Objects related to shapes.

A shape is a visual object that appears on the drawing layer of a document.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from docx.enum.shape import WD_INLINE_SHAPE
from docx.oxml.ns import nsmap, qn
from docx.shared import Parented

if TYPE_CHECKING:
    from docx.oxml.document import CT_Body
    from docx.oxml.shape import CT_Inline
    from docx.parts.story import StoryPart
    from docx.shared import Length


class InlineShapes(Parented):
    """Sequence of |InlineShape| instances, supporting len(), iteration, and indexed access."""

    def __init__(self, body_elm: CT_Body, parent: StoryPart):
        super(InlineShapes, self).__init__(parent)
        self._body = body_elm

    def __getitem__(self, idx: int):
        """Provide indexed access, e.g. 'inline_shapes[idx]'."""
        try:
            inline = self._inline_lst[idx]
        except IndexError:
            msg = "inline shape index [%d] out of range" % idx
            raise IndexError(msg)

        return InlineShape(inline)

    def __iter__(self):
        return (InlineShape(inline) for inline in self._inline_lst)

    def __len__(self):
        return len(self._inline_lst)

    @property
    def _inline_lst(self):
        body = self._body
        xpath = "//w:p/w:r/w:drawing/wp:inline"
        return body.xpath(xpath)


class InlineShape:
    """Proxy for an ``<wp:inline>`` element, representing the container for an inline
    graphical object."""

    def __init__(self, inline: CT_Inline):
        super(InlineShape, self).__init__()
        self._inline = inline

    @property
    def height(self) -> Length:
        """Read/write.

        The display height of this inline shape as an |Emu| instance.
        """
        return self._inline.extent.cy

    @height.setter
    def height(self, cy: Length):
        self._inline.extent.cy = cy
        self._inline.graphic.graphicData.pic.spPr.cy = cy

    @property
    def type(self):
        """The type of this inline shape as a member of
        ``docx.enum.shape.WD_INLINE_SHAPE``, e.g. ``LINKED_PICTURE``.

        Read-only.
        """
        graphicData = self._inline.graphic.graphicData
        uri = graphicData.uri
        if uri == nsmap["pic"]:
            blip = graphicData.pic.blipFill.blip
            if blip.link is not None:
                return WD_INLINE_SHAPE.LINKED_PICTURE
            return WD_INLINE_SHAPE.PICTURE
        if uri == nsmap["c"]:
            return WD_INLINE_SHAPE.CHART
        if uri == nsmap["dgm"]:
            return WD_INLINE_SHAPE.SMART_ART
        return WD_INLINE_SHAPE.NOT_IMPLEMENTED

    @property
    def width(self):
        """Read/write.

        The display width of this inline shape as an |Emu| instance.
        """
        return self._inline.extent.cx

    @width.setter
    def width(self, cx: Length):
        self._inline.extent.cx = cx
        self._inline.graphic.graphicData.pic.spPr.cx = cx

    @property
    def marker(self) -> str | None:
        """Business marker registered for this exact picture occurrence.

        The marker is stored on the ``<wp:docPr>`` element of this drawing, so two
        pictures that share the same image part (and even the same relationship id)
        keep independent markers. Returns |None| when this picture was inserted without
        a business marker.
        """
        return self._inline.docPr.gsb_marker

    @marker.setter
    def marker(self, value: str | None) -> None:
        self._inline.docPr.gsb_marker = value

    @property
    def business_marker(self) -> str | None:
        """Alias for :attr:`marker`, the registered business marker name."""
        return self.marker

    @business_marker.setter
    def business_marker(self, value: str | None) -> None:
        self.marker = value

    @property
    def instance_id(self) -> str | None:
        """Stable unique token identifying this embedding occurrence.

        Unlike the current paragraph or shape position, this id is carried by the
        drawing XML and stays with the occurrence when other pictures are inserted,
        when the document is saved and reopened, and when the paragraph is copied.
        """
        return self._inline.docPr.gsb_uid

    @instance_id.setter
    def instance_id(self, value: str | None) -> None:
        self._inline.docPr.gsb_uid = value

    @property
    def marker_source(self) -> str | None:
        """Provenance label for this picture instance, e.g. the source document flow.

        Used to disambiguate marker names that are reused by paragraphs appended from
        another document.
        """
        return self._inline.docPr.gsb_source

    @marker_source.setter
    def marker_source(self, value: str | None) -> None:
        self._inline.docPr.gsb_source = value

    @property
    def source(self) -> str | None:
        """Alias for :attr:`marker_source`, the provenance label of this instance."""
        return self.marker_source

    @source.setter
    def source(self, value: str | None) -> None:
        self.marker_source = value

    @property
    def material_index(self) -> int | None:
        """Business attachment sequence number (the "material index"/附件序号).

        This is an application-assigned, persisted index for the registered material,
        not the current positional ordinal of the shape in the document. It remains
        stable when pictures are inserted before this one.
        """
        raw = self._inline.docPr.gsb_material_index
        return int(raw) if raw else None

    @material_index.setter
    def material_index(self, value: int | None) -> None:
        self._inline.docPr.gsb_material_index = None if value is None else str(int(value))

    @property
    def note(self) -> str | None:
        """Per-occurrence description (说明) for this picture, stored as the standard
        ``wp:docPr/@descr`` alternative-text description.

        Updating the note of one marked picture never affects another occurrence, even
        when both reference the same shared image bytes.
        """
        return self._inline.docPr.descr

    @note.setter
    def note(self, value: str | None) -> None:
        self._inline.docPr.descr = value

    @property
    def description(self) -> str | None:
        """Alias for :attr:`note`, the per-occurrence description (说明)."""
        return self.note

    @description.setter
    def description(self, value: str | None) -> None:
        self.note = value

    @property
    def is_business_marked(self) -> bool:
        """|True| when this occurrence carries a registered business marker record."""
        return self.marker is not None or self.instance_id is not None

    def remove(self) -> None:
        """Remove this picture occurrence from its run.

        Only the ``<w:drawing>`` element hosting this inline shape is removed; the
        containing paragraph and run (and any surrounding text) are preserved. The
        shared image part and the other picture references are unaffected.
        """
        drawing = self._inline
        while drawing is not None and drawing.tag != qn("w:drawing"):
            drawing = drawing.getparent()
        if drawing is not None and drawing.getparent() is not None:
            drawing.getparent().remove(drawing)

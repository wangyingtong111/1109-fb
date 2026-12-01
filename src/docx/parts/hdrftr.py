"""Header and footer part objects."""

from __future__ import annotations

import os
from copy import deepcopy
from typing import TYPE_CHECKING

from docx.opc.constants import CONTENT_TYPE as CT
from docx.oxml.parser import parse_xml
from docx.parts.story import StoryPart

if TYPE_CHECKING:
    from docx.package import Package


class FooterPart(StoryPart):
    """Definition of a section footer."""

    @classmethod
    def clone(cls, source_part: FooterPart, package: Package) -> FooterPart:
        """Return a new footer part containing a copy of `source_part`."""
        footer_part = cls(
            package.next_partname("/word/footer%d.xml"),
            CT.WML_FOOTER,
            deepcopy(source_part.element),
            package,
        )
        _copy_relationships(source_part, footer_part)
        return footer_part

    @classmethod
    def new(cls, package: Package):
        """Return newly created footer part."""
        partname = package.next_partname("/word/footer%d.xml")
        content_type = CT.WML_FOOTER
        element = parse_xml(cls._default_footer_xml())
        return cls(partname, content_type, element, package)

    @classmethod
    def _default_footer_xml(cls):
        """Return bytes containing XML for a default footer part."""
        path = os.path.join(os.path.split(__file__)[0], "..", "templates", "default-footer.xml")
        with open(path, "rb") as f:
            xml_bytes = f.read()
        return xml_bytes


class HeaderPart(StoryPart):
    """Definition of a section header."""

    @classmethod
    def clone(cls, source_part: HeaderPart, package: Package) -> HeaderPart:
        """Return a new header part containing a copy of `source_part`."""
        header_part = cls(
            package.next_partname("/word/header%d.xml"),
            CT.WML_HEADER,
            deepcopy(source_part.element),
            package,
        )
        _copy_relationships(source_part, header_part)
        return header_part

    @classmethod
    def new(cls, package: Package):
        """Return newly created header part."""
        partname = package.next_partname("/word/header%d.xml")
        content_type = CT.WML_HEADER
        element = parse_xml(cls._default_header_xml())
        return cls(partname, content_type, element, package)

    @classmethod
    def _default_header_xml(cls):
        """Return bytes containing XML for a default header part."""
        path = os.path.join(os.path.split(__file__)[0], "..", "templates", "default-header.xml")
        with open(path, "rb") as f:
            xml_bytes = f.read()
        return xml_bytes


def _copy_relationships(source_part: StoryPart, target_part: StoryPart) -> None:
    """Copy all relationships from `source_part` to `target_part`.

    Relationship ids are preserved because the cloned XML still refers to them.
    """
    for rId, rel in source_part.rels.items():
        if rel.is_external:
            target_part.rels.add_relationship(rel.reltype, rel.target_ref, rId, is_external=True)
        else:
            target_part.rels.add_relationship(rel.reltype, rel.target_part, rId)

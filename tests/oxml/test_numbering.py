# pyright: reportPrivateUsage=false

"""Unit-test suite for `docx.oxml.numbering` module."""

from __future__ import annotations

from typing import cast

import pytest

from docx.oxml.ns import nsdecls
from docx.oxml.numbering import CT_AbstractNum, CT_Numbering
from docx.oxml.parser import parse_xml


def numbering_elm(inner_xml: str = "") -> CT_Numbering:
    """Return a CT_Numbering element parsed from `inner_xml` wrapped in a
    ``<w:numbering>`` element."""
    return cast(
        CT_Numbering, parse_xml("<w:numbering %s>%s</w:numbering>" % (nsdecls("w"), inner_xml))
    )


class DescribeCT_Numbering:
    """Unit-test suite for `docx.oxml.numbering.CT_Numbering`."""

    def it_can_add_an_abstractNum_with_the_next_available_id(self):
        numbering = numbering_elm(
            '<w:abstractNum w:abstractNumId="0"/>'
            '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
        )
        abstractNum = CT_AbstractNum.new(0)

        added_abstractNum = numbering.add_abstractNum(abstractNum)

        assert added_abstractNum is abstractNum
        assert added_abstractNum.abstractNumId == 1
        expected = numbering_elm(
            '<w:abstractNum w:abstractNumId="0"/>'
            '<w:abstractNum w:abstractNumId="1"/>'
            '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
        )
        assert numbering.xml == expected.xml

    @pytest.mark.parametrize(
        ("inner_xml", "abstractNumId", "found"),
        [
            ('<w:abstractNum w:abstractNumId="0"/>', 0, True),
            ('<w:abstractNum w:abstractNumId="42"/>', 42, True),
            ('<w:abstractNum w:abstractNumId="0"/>', 1, False),
            ("", 0, False),
        ],
    )
    def it_finds_abstractNum_by_abstractNumId(
        self, inner_xml: str, abstractNumId: int, found: bool
    ):
        numbering = numbering_elm(inner_xml)

        if found:
            abstractNum = numbering.abstractNum_having_abstractNumId(abstractNumId)
            assert abstractNum.abstractNumId == abstractNumId
        else:
            with pytest.raises(KeyError):
                numbering.abstractNum_having_abstractNumId(abstractNumId)

    @pytest.mark.parametrize(
        ("inner_xml", "expected_value"),
        [
            ("", 0),
            ('<w:abstractNum w:abstractNumId="0"/>', 1),
            ('<w:abstractNum w:abstractNumId="1"/>', 0),
            ('<w:abstractNum w:abstractNumId="0"/><w:abstractNum w:abstractNumId="2"/>', 1),
        ],
    )
    def it_finds_the_next_available_abstractNumId_to_help(
        self, inner_xml: str, expected_value: int
    ):
        assert numbering_elm(inner_xml)._next_abstractNumId == expected_value

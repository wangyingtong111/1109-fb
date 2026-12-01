"""Test suite for the docx.parts.numbering module."""

from io import BytesIO

import pytest

from docx import Document
from docx.enum.numbering import WD_LIST_ASSOCIATION
from docx.opc.packuri import PackURI
from docx.oxml.ns import nsdecls
from docx.oxml.numbering import CT_Numbering
from docx.oxml.parser import parse_xml
from docx.parts.numbering import ListAssociation, NumberingPart, _NumberingDefinitions

from ..oxml.unitdata.numbering import a_num, a_numbering
from ..unitutil.mock import class_mock, instance_mock

W = nsdecls("w")

TARGET_NUMBERING_XML = (
    '<w:numbering %s>'
    '<w:abstractNum w:abstractNumId="0">'
    '<w:nsid w:val="11111111"/>'
    '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/></w:lvl>'
    '<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="lowerLetter"/></w:lvl>'
    "</w:abstractNum>"
    '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
    '<w:num w:numId="2"><w:abstractNumId w:val="0"/>'
    '<w:lvlOverride w:ilvl="1"><w:startOverride w:val="3"/></w:lvlOverride>'
    "</w:num>"
    "</w:numbering>"
) % W

SOURCE_NUMBERING_XML = (
    '<w:numbering %s>'
    '<w:abstractNum w:abstractNumId="0">'
    '<w:nsid w:val="99999999"/>'
    '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/></w:lvl>'
    '<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="lowerLetter"/></w:lvl>'
    "</w:abstractNum>"
    '<w:num w:numId="7"><w:abstractNumId w:val="0"/>'
    '<w:lvlOverride w:ilvl="1"><w:startOverride w:val="5"/></w:lvlOverride>'
    "</w:num>"
    "</w:numbering>"
) % W

DIVERGENT_SOURCE_NUMBERING_XML = (
    '<w:numbering %s>'
    '<w:abstractNum w:abstractNumId="3">'
    '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="upperRoman"/></w:lvl>'
    "</w:abstractNum>"
    '<w:num w:numId="2"><w:abstractNumId w:val="3"/></w:num>'
    "</w:numbering>"
) % W


def numbering_part(numbering_xml=TARGET_NUMBERING_XML, partname="/word/numbering.xml"):
    """Return a NumberingPart instance wrapping a numbering element parsed from
    `numbering_xml`."""
    return NumberingPart(PackURI(partname), None, parse_xml(numbering_xml), None)


class DescribeNumberingPart:
    def it_provides_access_to_the_numbering_definitions(self, num_defs_fixture):
        (
            numbering_part,
            _NumberingDefinitions_,
            numbering_elm_,
            numbering_definitions_,
        ) = num_defs_fixture
        numbering_definitions = numbering_part.numbering_definitions
        _NumberingDefinitions_.assert_called_once_with(numbering_elm_)
        assert numbering_definitions is numbering_definitions_

    # fixtures -------------------------------------------------------

    @pytest.fixture
    def num_defs_fixture(self, _NumberingDefinitions_, numbering_elm_, numbering_definitions_):
        numbering_part = NumberingPart(None, None, numbering_elm_, None)
        return (
            numbering_part,
            _NumberingDefinitions_,
            numbering_elm_,
            numbering_definitions_,
        )

    # fixture components ---------------------------------------------

    @pytest.fixture
    def _NumberingDefinitions_(self, request, numbering_definitions_):
        return class_mock(
            request,
            "docx.parts.numbering._NumberingDefinitions",
            return_value=numbering_definitions_,
        )

    @pytest.fixture
    def numbering_definitions_(self, request):
        return instance_mock(request, _NumberingDefinitions)

    @pytest.fixture
    def numbering_elm_(self, request):
        return instance_mock(request, CT_Numbering)


class DescribeNumberingPartImportList:
    def it_binds_a_restarted_list_to_a_new_independent_numbering_instance(self):
        target, source = numbering_part(), numbering_part(SOURCE_NUMBERING_XML)

        target_num_id = target.import_list(
            source, 7, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-yi"
        )

        assert target_num_id == 3
        definition = target.numbering_definitions.get_by_num_id(3)
        assert definition.abstract_num_id == 0
        assert [d.num_id for d in target.numbering_definitions] == [1, 2, 3]

    def it_reuses_an_equivalent_abstractNum_without_modifying_it(self):
        target, source = numbering_part(), numbering_part(SOURCE_NUMBERING_XML)
        abstractNum_xml_before = target._element.abstractNum_lst[0].xml

        target.import_list(source, 7, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-yi")

        assert len(target._element.abstractNum_lst) == 1
        assert target._element.abstractNum_lst[0].xml == abstractNum_xml_before

    def it_preserves_local_start_values_on_the_new_instance(self):
        target, source = numbering_part(), numbering_part(SOURCE_NUMBERING_XML)

        target_num_id = target.import_list(
            source, 7, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-yi"
        )

        definition = target.numbering_definitions.get_by_num_id(target_num_id)
        assert definition.start_overrides == {1: 5}
        assert definition.start_at(1) == 5
        # -- existing instances keep their own local start values --
        assert target.numbering_definitions.get_by_num_id(2).start_at(1) == 3

    def it_copies_the_abstractNum_when_no_equivalent_one_is_present(self):
        target, source = numbering_part(), numbering_part(DIVERGENT_SOURCE_NUMBERING_XML)

        target_num_id = target.import_list(
            source, 2, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-bing"
        )

        definition = target.numbering_definitions.get_by_num_id(target_num_id)
        assert definition.abstract_num_id == 1
        assert len(target._element.abstractNum_lst) == 2
        copied_abstractNum = target._element.abstractNum_having_abstractNumId(1)
        numFmt = copied_abstractNum.lvl_lst[0].find(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}numFmt"
        )
        assert numFmt.get(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val"
        ) == "upperRoman"

    def it_reuses_the_instance_when_the_same_source_list_is_imported_again(self):
        target, source = numbering_part(), numbering_part(SOURCE_NUMBERING_XML)
        first = target.import_list(
            source, 7, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-yi"
        )

        second = target.import_list(
            source, 7, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-yi"
        )

        assert second == first
        assert len(target.numbering_definitions) == 3

    def it_does_not_merge_same_numIds_coming_from_distinct_sources(self):
        target = numbering_part()
        source = numbering_part(SOURCE_NUMBERING_XML)
        other_source = numbering_part(SOURCE_NUMBERING_XML)

        first = target.import_list(
            source, 7, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-yi"
        )
        second = target.import_list(
            other_source, 7, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-bing"
        )

        assert second != first
        assert len(target.numbering_definitions) == 4

    def it_binds_a_continued_list_to_the_designated_existing_instance(self):
        target, source = numbering_part(), numbering_part(SOURCE_NUMBERING_XML)

        target_num_id = target.import_list(
            source,
            7,
            WD_LIST_ASSOCIATION.CONTINUE,
            source_key="opinion-bing",
            continue_num_id=2,
        )

        assert target_num_id == 2
        assert len(target.numbering_definitions) == 2

    def it_requires_continue_num_id_for_a_continued_list(self):
        target, source = numbering_part(), numbering_part(SOURCE_NUMBERING_XML)

        with pytest.raises(ValueError):
            target.import_list(
                source, 7, WD_LIST_ASSOCIATION.CONTINUE, source_key="opinion-bing"
            )

    def it_rejects_continuing_an_instance_not_present_in_the_target(self):
        target, source = numbering_part(), numbering_part(SOURCE_NUMBERING_XML)

        with pytest.raises(KeyError):
            target.import_list(
                source,
                7,
                WD_LIST_ASSOCIATION.CONTINUE,
                source_key="opinion-bing",
                continue_num_id=42,
            )

    def it_rejects_a_source_numId_not_present_in_the_source(self):
        target, source = numbering_part(), numbering_part(SOURCE_NUMBERING_XML)

        with pytest.raises(KeyError):
            target.import_list(
                source, 42, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-yi"
            )

    def it_rejects_an_unknown_association_decision(self):
        target, source = numbering_part(), numbering_part(SOURCE_NUMBERING_XML)

        with pytest.raises(ValueError):
            target.import_list(source, 7, 42, source_key="opinion-yi")


class DescribeNumberingPartAssociations:
    def it_records_each_applied_association_decision_in_order(self):
        target = numbering_part()
        source = numbering_part(SOURCE_NUMBERING_XML)
        target.import_list(source, 7, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-yi")
        target.import_list(
            source,
            7,
            WD_LIST_ASSOCIATION.CONTINUE,
            source_key="opinion-bing",
            continue_num_id=2,
        )

        assert target.associations == (
            ListAssociation("opinion-yi", 7, 3, WD_LIST_ASSOCIATION.RESTART),
            ListAssociation("opinion-bing", 7, 2, WD_LIST_ASSOCIATION.CONTINUE),
        )

    def it_exports_associations_as_json_serializable_dicts(self):
        import json

        target = numbering_part()
        source = numbering_part(SOURCE_NUMBERING_XML)
        target.import_list(source, 7, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-yi")

        exported = target.export_associations()

        assert json.loads(json.dumps(exported)) == [
            {
                "source_key": "opinion-yi",
                "source_num_id": 7,
                "target_num_id": 3,
                "association": "RESTART",
            }
        ]

    def it_restores_exported_associations_so_imports_keep_using_their_instance(self):
        target = numbering_part()
        source = numbering_part(SOURCE_NUMBERING_XML)
        target.import_list(source, 7, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-yi")
        exported = target.export_associations()
        # -- simulate reopening the generated document in a new session --
        reopened_target = numbering_part(target._element.xml)

        reopened_target.load_associations(exported)

        assert reopened_target.associations == target.associations
        assert (
            reopened_target.import_list(
                source, 7, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-yi"
            )
            == 3
        )
        assert len(reopened_target.numbering_definitions) == 3

    def it_rejects_loaded_associations_whose_instance_is_not_present(self):
        target = numbering_part()

        with pytest.raises(KeyError):
            target.load_associations(
                [
                    {
                        "source_key": "opinion-yi",
                        "source_num_id": 7,
                        "target_num_id": 42,
                        "association": "RESTART",
                    }
                ]
            )


class Describe_NumberingDefinitions:
    def it_knows_how_many_numbering_definitions_it_contains(self, len_fixture):
        numbering_definitions, numbering_definition_count = len_fixture
        assert len(numbering_definitions) == numbering_definition_count

    def it_can_iterate_over_its_numbering_definitions(self):
        numbering_definitions = numbering_part().numbering_definitions

        assert [d.num_id for d in numbering_definitions] == [1, 2]

    def it_provides_access_to_a_numbering_definition_by_num_id(self):
        numbering_definitions = numbering_part().numbering_definitions

        definition = numbering_definitions.get_by_num_id(2)

        assert definition.num_id == 2
        assert definition.abstract_num_id == 0

    def it_raises_when_no_numbering_definition_has_the_requested_num_id(self):
        numbering_definitions = numbering_part().numbering_definitions

        with pytest.raises(KeyError):
            numbering_definitions.get_by_num_id(42)

    # fixtures -------------------------------------------------------

    @pytest.fixture(params=[0, 1, 2, 3])
    def len_fixture(self, request):
        numbering_definition_count = request.param
        numbering_bldr = a_numbering().with_nsdecls()
        for idx in range(numbering_definition_count):
            numbering_bldr.with_child(a_num())
        numbering_elm = numbering_bldr.element
        numbering_definitions = _NumberingDefinitions(numbering_elm)
        return numbering_definitions, numbering_definition_count


class Describe_NumberingDefinition:
    def it_knows_its_local_start_overrides(self):
        definitions = numbering_part().numbering_definitions

        assert definitions.get_by_num_id(1).start_overrides == {}
        assert definitions.get_by_num_id(2).start_overrides == {1: 3}

    def it_resolves_the_effective_start_value_of_a_level(self):
        definitions = numbering_part().numbering_definitions

        # -- startOverride of the instance wins over the abstract level start --
        assert definitions.get_by_num_id(2).start_at(1) == 3
        # -- otherwise the start of the abstract level applies --
        assert definitions.get_by_num_id(2).start_at(0) == 1

    def it_resolves_levels_against_the_bound_abstract_numbering_definition(self):
        definitions = numbering_part().numbering_definitions

        lvl = definitions.get_by_num_id(1).level(1)

        assert lvl is not None
        numFmt = lvl.find(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}numFmt"
        )
        assert numFmt.get(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val"
        ) == "lowerLetter"

    def it_returns_None_for_a_level_that_is_not_defined(self):
        definitions = numbering_part().numbering_definitions

        assert definitions.get_by_num_id(1).level(4) is None
        assert definitions.get_by_num_id(1).start_at(4) is None


class DescribeImportListEndToEnd:
    def it_preserves_bindings_and_decisions_through_a_save_reopen_cycle(self):
        source, target = Document(), Document()
        source_numbering = source.part.numbering_part
        target_numbering = target.part.numbering_part

        target_num_id = target_numbering.import_list(
            source_numbering, 1, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-yi"
        )
        # -- bind an imported paragraph to the new instance, keeping its level --
        paragraph = target.add_paragraph("imported item")
        paragraph._p.get_or_add_pPr().append(
            parse_xml(
                '<w:numPr %s><w:ilvl w:val="1"/><w:numId w:val="%d"/></w:numPr>'
                % (W, target_num_id)
            )
        )
        exported = target_numbering.export_associations()
        stream = BytesIO()
        target.save(stream)

        reopened = Document(stream)
        reopened_numbering = reopened.part.numbering_part

        definition = reopened_numbering.numbering_definitions.get_by_num_id(target_num_id)
        assert definition.abstract_num_id == 8
        assert len(reopened_numbering._element.abstractNum_lst) == 9
        numPr = reopened.paragraphs[-1]._p.pPr.numPr
        assert numPr.numId.val == target_num_id
        assert numPr.ilvl.val == 1
        # -- prior decisions still determine the instance for further imports --
        reopened_numbering.load_associations(exported)
        assert (
            reopened_numbering.import_list(
                source_numbering, 1, WD_LIST_ASSOCIATION.RESTART, source_key="opinion-yi"
            )
            == target_num_id
        )

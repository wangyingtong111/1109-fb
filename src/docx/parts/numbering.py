"""|NumberingPart| and closely related objects."""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any, Dict, Iterable, Iterator, List, NamedTuple, Optional

from docx.enum.numbering import WD_LIST_ASSOCIATION
from docx.opc.constants import CONTENT_TYPE as CT
from docx.opc.packuri import PackURI
from docx.opc.part import XmlPart
from docx.oxml.ns import nsdecls, qn
from docx.oxml.parser import parse_xml
from docx.shared import lazyproperty

if TYPE_CHECKING:
    from docx.oxml.numbering import CT_AbstractNum, CT_Numbering
    from docx.package import Package


class ListAssociation(NamedTuple):
    """Record of a single list-association decision applied by
    |NumberingPart.import_list|.

    Captures which numbering instance (`target_num_id`) of the target document the
    list identified by (`source_key`, `source_num_id`) was bound to, and which
    |WD_LIST_ASSOCIATION| decision produced that binding. The record is JSON
    round-trippable via `to_dict()` and |NumberingPart.load_associations| so a host
    application can persist applied decisions alongside the generated document and
    review or reuse them after the document is reopened.
    """

    source_key: str
    source_num_id: int
    target_num_id: int
    association: WD_LIST_ASSOCIATION

    def to_dict(self) -> Dict[str, Any]:
        """A JSON-serializable dict representing this association."""
        return {
            "source_key": self.source_key,
            "source_num_id": self.source_num_id,
            "target_num_id": self.target_num_id,
            "association": self.association.name,
        }


class NumberingPart(XmlPart):
    """Proxy for the numbering.xml part containing numbering definitions for a document
    or glossary."""

    def __init__(self, partname, content_type, element, package):
        super().__init__(partname, content_type, element, package)
        self._associations: Dict[tuple, ListAssociation] = {}

    @classmethod
    def new(cls, package: Optional[Package] = None) -> "NumberingPart":
        """Newly created numbering part, containing only the root ``<w:numbering>``
        element."""
        partname = PackURI("/word/numbering.xml")
        element = parse_xml("<w:numbering %s/>" % nsdecls("w"))
        return cls(partname, CT.WML_NUMBERING, element, package)

    @lazyproperty
    def numbering_definitions(self):
        """The |_NumberingDefinitions| instance containing the numbering definitions
        (<w:num> element proxies) for this numbering part."""
        return _NumberingDefinitions(self._element)

    @property
    def associations(self) -> tuple[ListAssociation, ...]:
        """Tuple of |ListAssociation| records, one for each list-association decision
        applied to (or loaded into) this numbering part, in the order they were
        applied."""
        return tuple(self._associations.values())

    def import_list(
        self,
        source_part: "NumberingPart",
        source_num_id: int,
        association: WD_LIST_ASSOCIATION,
        source_key: str,
        continue_num_id: Optional[int] = None,
    ) -> int:
        """Return the ``numId`` in this numbering part that list items imported from
        `source_num_id` of `source_part` should reference.

        `source_key` identifies the source list collection, for example the id the
        host application assigns to the source document. It is required so lists
        imported from distinct sources are never merged, even when those sources use
        the same ``numId`` values; reusing a `source_key` for an unrelated source
        will incorrectly bind its lists to the instances of the earlier one.

        `association` makes the binding decision explicit:

        - |WD_LIST_ASSOCIATION.RESTART| creates a new, independent numbering instance
          (``<w:num>``) for the imported list. The new instance shares the abstract
          numbering definition of the source list when an identical one is already
          present (it is never modified), otherwise a copy is added. Level overrides
          of the source list, such as a local start value, are copied onto the new
          instance. Existing numbering instances of this part are left untouched.

        - |WD_LIST_ASSOCIATION.CONTINUE| binds the imported list to the existing
          numbering instance identified by `continue_num_id`, which must be present
          in this part, such that imported items continue that instance.

        The applied decision is recorded and the same (`source_key`,
        `source_num_id`) pair always resolves to the same ``numId``, so importing
        additional items of an already-associated source list reuses its instance
        rather than creating a new one.
        """
        association = WD_LIST_ASSOCIATION(association)
        key = (source_key, source_num_id)
        if key in self._associations:
            return self._associations[key].target_num_id
        if association is WD_LIST_ASSOCIATION.CONTINUE:
            target_num_id = self._continue_list(continue_num_id)
        else:
            target_num_id = self._restart_list(source_part, source_num_id)
        self._associations[key] = ListAssociation(
            source_key, source_num_id, target_num_id, association
        )
        return target_num_id

    def export_associations(self) -> List[Dict[str, Any]]:
        """A JSON-serializable list of dicts, one for each applied list-association
        decision, suitable for persisting alongside the generated document."""
        return [association.to_dict() for association in self.associations]

    def load_associations(self, records: Iterable[Dict[str, Any]]) -> None:
        """Restore list-association decisions previously captured with
        |NumberingPart.export_associations|.

        Each record is validated against this numbering part; |KeyError| is raised
        when a recorded target ``numId`` is not present, for example because the
        document changed after the decisions were exported.
        """
        for record in records:
            association = ListAssociation(
                source_key=record["source_key"],
                source_num_id=int(record["source_num_id"]),
                target_num_id=int(record["target_num_id"]),
                association=WD_LIST_ASSOCIATION[record["association"]],
            )
            self._element.num_having_numId(association.target_num_id)
            key = (association.source_key, association.source_num_id)
            self._associations[key] = association

    def _continue_list(self, continue_num_id: Optional[int]) -> int:
        """Return `continue_num_id` after validating it identifies an existing
        numbering instance of this part."""
        if continue_num_id is None:
            raise ValueError(
                "continue_num_id is required when association is CONTINUE"
            )
        self._element.num_having_numId(continue_num_id)
        return continue_num_id

    def _restart_list(self, source_part: "NumberingPart", source_num_id: int) -> int:
        """Return the numId of a new numbering instance cloned from `source_num_id`
        of `source_part`, sharing or copying its abstract numbering definition and
        preserving its level overrides."""
        source_numbering = source_part._element
        source_num = source_numbering.num_having_numId(source_num_id)
        source_abstractNum = source_numbering.abstractNum_having_abstractNumId(
            source_num.abstractNumId.val
        )
        abstractNum_id = self._abstractNum_id_matching(source_abstractNum)
        if abstractNum_id is None:
            abstractNum = self._element.add_abstractNum(deepcopy(source_abstractNum))
            abstractNum_id = abstractNum.abstractNumId
        new_num = self._element.add_num(abstractNum_id)
        for lvlOverride in source_num.lvlOverride_lst:
            new_num.append(deepcopy(lvlOverride))
        return new_num.numId

    def _abstractNum_id_matching(self, source_abstractNum: "CT_AbstractNum") -> Optional[int]:
        """The abstractNumId of the abstract numbering definition of this part
        equivalent to `source_abstractNum`, or |None| if there is no match.

        Two abstract numbering definitions are equivalent when their level
        definitions are identical, disregarding identity-only markers
        (``abstractNumId``, ``w:nsid`` and ``w:tmpl``) that carry no formatting.
        """
        source_signature = _abstractNum_signature(source_abstractNum)
        for abstractNum in self._element.abstractNum_lst:
            if _abstractNum_signature(abstractNum) == source_signature:
                return abstractNum.abstractNumId
        return None


def _abstractNum_signature(abstractNum: "CT_AbstractNum") -> str:
    """A canonical serialization of `abstractNum` used for equivalence comparison,
    with identity-only markers (``abstractNumId``, ``w:nsid``, ``w:tmpl``) removed."""
    normalized = deepcopy(abstractNum)
    del normalized.attrib[qn("w:abstractNumId")]
    for tagname in ("w:nsid", "w:tmpl"):
        for elm in normalized.findall(qn(tagname)):
            normalized.remove(elm)
    return normalized.xml


class _NumberingDefinitions:
    """Collection of |_NumberingDefinition| instances corresponding to the ``<w:num>``
    elements in a numbering part."""

    def __init__(self, numbering_elm: "CT_Numbering"):
        super(_NumberingDefinitions, self).__init__()
        self._numbering = numbering_elm

    def __iter__(self) -> Iterator["_NumberingDefinition"]:
        return (
            _NumberingDefinition(num, self._numbering) for num in self._numbering.num_lst
        )

    def __len__(self):
        return len(self._numbering.num_lst)

    def get_by_num_id(self, num_id: int) -> "_NumberingDefinition":
        """The |_NumberingDefinition| for the numbering instance identified by
        `num_id`. Raises |KeyError| if no such instance is present."""
        return _NumberingDefinition(
            self._numbering.num_having_numId(num_id), self._numbering
        )


class _NumberingDefinition:
    """Proxy for a single concrete list definition instance (``<w:num>`` element),
    resolving its levels against the abstract numbering definition it references."""

    def __init__(self, num_elm, numbering_elm: "CT_Numbering"):
        super(_NumberingDefinition, self).__init__()
        self._num = num_elm
        self._numbering = numbering_elm

    @property
    def num_id(self) -> int:
        """The ``numId`` identifying this numbering instance."""
        return self._num.numId

    @property
    def abstract_num_id(self) -> int:
        """The ``abstractNumId`` of the abstract numbering definition this instance
        references."""
        return self._num.abstractNumId.val

    @property
    def start_overrides(self) -> Dict[int, int]:
        """Dict mapping level index (``ilvl``) to local start value for each level
        having a ``w:startOverride``."""
        return {
            lvlOverride.ilvl: lvlOverride.startOverride.val
            for lvlOverride in self._num.lvlOverride_lst
            if lvlOverride.startOverride is not None
        }

    def level(self, ilvl: int):
        """The effective ``<w:lvl>`` element for level `ilvl` of this instance.

        A level defined by a ``w:lvlOverride`` of this instance takes precedence over
        the corresponding level of the referenced abstract numbering definition.
        Returns |None| if no level is defined for `ilvl`.
        """
        for lvlOverride in self._num.lvlOverride_lst:
            if lvlOverride.ilvl == ilvl and lvlOverride.lvl is not None:
                return lvlOverride.lvl
        abstractNum = self._numbering.abstractNum_having_abstractNumId(
            self.abstract_num_id
        )
        for lvl in abstractNum.lvl_lst:
            if lvl.get(qn("w:ilvl")) == str(ilvl):
                return lvl
        return None

    def start_at(self, ilvl: int) -> Optional[int]:
        """The effective start value for level `ilvl` of this instance, honoring any
        ``w:startOverride``, or |None| if no start is defined for that level."""
        if ilvl in self.start_overrides:
            return self.start_overrides[ilvl]
        lvl = self.level(ilvl)
        if lvl is None:
            return None
        start = lvl.find(qn("w:start"))
        return None if start is None else int(start.get(qn("w:val")))

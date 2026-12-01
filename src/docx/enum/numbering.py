"""Enumerations related to list numbering in WordprocessingML files."""

from .base import BaseEnum


class WD_LIST_ASSOCIATION(BaseEnum):
    """Specifies how a numbered list imported from another document is associated with
    the numbering definitions of the target document.

    Example::

        from docx.enum.numbering import WD_LIST_ASSOCIATION

        num_id = target_numbering_part.import_list(
            source_numbering_part,
            source_num_id=4,
            association=WD_LIST_ASSOCIATION.RESTART,
            source_key="opinion-2026-014",
        )
    """

    RESTART = (
        1,
        """
        Bind imported items to a new, independent numbering instance (`w:num`) created
        for the imported list. The new instance preserves the levels and any local
        start values of the source list and leaves every existing numbering instance
        of the target document untouched.
        """,
    )

    CONTINUE = (
        2,
        """
        Bind imported items to an existing numbering instance (`w:num`) of the target
        document, such that imported items continue the numbering of that instance.
        """,
    )


WD_NUMBERING_ASSOCIATION = WD_LIST_ASSOCIATION

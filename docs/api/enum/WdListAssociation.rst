.. _WdListAssociation:

``WD_LIST_ASSOCIATION``
=======================

alias: **WD_NUMBERING_ASSOCIATION**

Specifies how a numbered list imported from another document is associated with
the numbering definitions of the target document.

Example::

    from docx.enum.numbering import WD_LIST_ASSOCIATION

    num_id = target_numbering_part.import_list(
        source_numbering_part,
        source_num_id=4,
        association=WD_LIST_ASSOCIATION.RESTART,
        source_key="opinion-2026-014",
    )

----

RESTART
    Bind imported items to a new, independent numbering instance created for the
    imported list, preserving its levels and local start values and leaving all
    existing numbering instances of the target document untouched.

CONTINUE
    Bind imported items to an existing numbering instance of the target document,
    such that imported items continue the numbering of that instance.

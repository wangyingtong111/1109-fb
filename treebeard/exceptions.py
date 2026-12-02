"""Treebeard exceptions"""


class InvalidPosition(Exception):
    """Raised when passing an invalid pos value"""


class InvalidMoveToDescendant(Exception):
    """Raised when attempting to move a node to one of it's descendants."""


class NodeAlreadySaved(Exception):
    """
    Raised when attempting to add a node which is already saved to the
    database.
    """


class MissingNodeOrderBy(Exception):
    """
    Raised when an operation needs a missing
    :attr:`~treebeard.MP_Node.node_order_by` attribute
    """


class PathOverflow(Exception):
    """
    Raised when trying to add or move a node to a position where no more nodes
    can be added (see :attr:`~treebeard.MP_Node.path` and
    :attr:`~treebeard.MP_Node.alphabet` for more info)
    """


class SourcedImportError(Exception):
    """
    Base class for errors raised while planning or confirming a sourced
    import (see :meth:`treebeard.models.NodeManager.plan_sourced`).

    The ``positions`` attribute holds the positions (0-based indexes in the
    submitted rows) of every row involved in the problem, so callers can
    point back to the original file locations.
    """

    def __init__(self, message, positions=()):
        super().__init__(message)
        self.positions = tuple(positions)


class InvalidSourcedRow(SourcedImportError):
    """A submitted row is malformed (missing source/code or bad parent)."""


class DuplicateDeclaration(SourcedImportError):
    """
    The same (source, code) identity was declared more than once with
    incompatible parents. ``positions`` holds both offending locations.
    """

    def __init__(self, key, positions):
        self.key = key
        super().__init__(
            f"Identity {key!r} was declared {len(positions)} times with "
            f"incompatible parents at positions {tuple(positions)}",
            positions,
        )


class UnknownParentReference(SourcedImportError):
    """A row references a parent identity found neither in the batch nor in the database."""

    def __init__(self, position, parent_key):
        self.parent_key = parent_key
        super().__init__(
            f"Row at position {position} references unknown parent {parent_key!r}",
            (position,),
        )


class CyclicDeclaration(SourcedImportError):
    """The declared parent references form a cycle."""

    def __init__(self, positions):
        super().__init__(
            f"Parent references form a cycle involving rows at positions {tuple(positions)}",
            positions,
        )


class ParentConflict(SourcedImportError):
    """
    A previously imported record is now associated with a different parent
    than the one declared by the submission. The change is reported, never
    applied silently.
    """

    def __init__(self, position, key, current_parent, declared_parent):
        self.key = key
        self.current_parent = current_parent
        self.declared_parent = declared_parent
        super().__init__(
            f"Record {key!r} (row at position {position}) is currently "
            f"associated with parent {current_parent!r} but the submission "
            f"declares {declared_parent!r}; refusing to change it silently",
            (position,),
        )

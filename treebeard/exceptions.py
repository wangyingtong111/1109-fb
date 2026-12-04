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


class TreeDiffError(Exception):
    """Base class for errors raised while diffing two tree dumps."""


class DuplicatePermanentId(TreeDiffError):
    """
    Raised when the same business-declared permanent id is used by more than
    one node in the same dump, or when two different nodes in a single dump
    collide on a permanent id. A diff cannot be trusted while the identity of
    the colliding nodes is ambiguous, so the operation is refused.
    """

    def __init__(self, permanent_id, side, paths):
        self.permanent_id = permanent_id
        self.side = side
        self.paths = list(paths)
        joined = ", ".join(self.paths)
        super().__init__(
            f"Duplicate permanent id {permanent_id!r} in the {side} dump at: {joined}"
        )

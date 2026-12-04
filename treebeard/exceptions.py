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


class BatchMoveError(Exception):
    """Base error for a rejected batch move."""

    def __init__(self, message, *, result=None, proposal=None, cause=None):
        super().__init__(message)
        self.result = result
        self.proposal = proposal
        self.cause = cause


class BatchMoveConflict(BatchMoveError):
    """A batch move could not be applied because the tree changed concurrently."""


class BatchMoveLocateError(BatchMoveError):
    """A node or target referenced by a batch move could not be located."""


BulkMoveError = BatchMoveError
BatchMoveException = BatchMoveError
InvalidBatchMove = BatchMoveError
BulkMoveConflict = BatchMoveConflict
BulkMoveLocateError = BatchMoveLocateError

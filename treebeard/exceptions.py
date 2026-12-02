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


class CopyValidationError(Exception):
    """
    Raised when :meth:`~treebeard.models.NodeManager.copy_bulk` finds
    problems in the source data before copying.

    The ``errors`` attribute holds a list of dictionaries describing every
    problem found. Each dictionary has a ``reason`` key:

    - ``missing-target``: a reference points to a node outside the copied
      branch that no longer exists in the database. The dictionary includes
      the ``source`` pk, the ``field`` name and the missing ``target`` pk.
    - ``duplicate-code``: the same business code appears more than once in
      the source branch. The dictionary includes the duplicated ``code``
      and the ``sources`` pks involved.

    Nothing is written to the database when this exception is raised, so
    the target location is left unchanged.
    """

    def __init__(self, errors):
        self.errors = errors
        super().__init__("copy_bulk validation failed: %s" % (errors,))

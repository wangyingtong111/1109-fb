class ObjectFormatError(Exception):
    pass


class ObjectDBError(Exception):
    pass


class ObjectDBPermissionError(ObjectDBError):
    pass


class GroupTransferError(ObjectDBError):
    """Base class for errors raised by a group publish transfer."""


class GroupTransferPrecheckError(GroupTransferError):
    """Raised when the group cannot be assembled before any write happens.

    This covers objects that are missing on the source (the precheck did not
    find them). Nothing is staged or published when this is raised.
    """

    def __init__(self, missing: set[str]):
        self.missing = missing
        super().__init__("missing source objects", missing)


class GroupTransferPublishError(GroupTransferError):
    """Raised when staging or publishing the group fails.

    Staged data is rolled back and the destination is left untouched, so only
    objects published by earlier commits remain readable.
    """

    def __init__(self, oid: str, cause: BaseException):
        self.oid = oid
        self.__cause__ = cause
        super().__init__(f"failed to publish object {oid!r}: {cause}")

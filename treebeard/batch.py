"""Result objects for batch tree operations."""


class BatchMoveResultItem(dict):
    """The outcome of one proposal in a :meth:`Node.objects.bulk_move` call."""

    def __init__(
        self,
        proposal,
        *,
        node=None,
        target=None,
        pos=None,
        status="not_applied",
        error=None,
        proposal_id=None,
    ):
        node_pk = getattr(node, "pk", None)
        target_pk = getattr(target, "pk", None)
        super().__init__(
            proposal=proposal,
            index=proposal,
            number=proposal + 1,
            ordinal=proposal + 1,
            proposal_id=proposal if proposal_id is None else proposal_id,
            success=False,
            ok=False,
            retryable=True,
            status=status,
            applied=False,
            node=node,
            node_pk=node_pk,
            target=target,
            target_pk=target_pk,
            pos=pos,
            error=error,
            error_type=None if error is None else type(error).__name__,
            message=None if error is None else str(error),
        )

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name) from None

    def __setattr__(self, name, value):
        self[name] = value

    def __bool__(self):
        return self["success"]

    @property
    def ok(self):
        return self["success"]

    @property
    def retryable(self):
        return self["status"] in ("failed", "not_applied")

    def mark_applied(self):
        self["success"] = True
        self["ok"] = True
        self["retryable"] = False
        self["status"] = "applied"
        self["applied"] = True
        self["error"] = None
        self["error_type"] = None
        self["message"] = None

    def mark_failed(self, error):
        self["success"] = False
        self["ok"] = False
        self["retryable"] = True
        self["status"] = "failed"
        self["applied"] = False
        self["error"] = error
        self["error_type"] = type(error).__name__
        self["message"] = str(error)

    def mark_not_applied(self):
        self["success"] = False
        self["ok"] = False
        self["retryable"] = True
        self["status"] = "not_applied"
        self["applied"] = False


class BatchMoveResult(list):
    """A list-like batch receipt, ordered by the submitted proposals.

    The database operation is all-or-nothing. ``committed`` is only true when
    every proposal was applied. On failure, ``retryable`` is true and every
    item records whether it was the cause of the failure or was not applied
    because the transaction was rolled back.
    """

    def __init__(
        self,
        items=(),
        *,
        error=None,
        committed=False,
        retryable=False,
        rolled_back=False,
    ):
        super().__init__(items)
        self.error = error
        self.committed = committed
        self.applied = committed
        self.retryable = retryable
        self.rolled_back = rolled_back

    def __bool__(self):
        return self.committed

    @property
    def success(self):
        return self.committed

    @property
    def successful(self):
        return self.committed

    @property
    def ok(self):
        return self.committed

    @property
    def results(self):
        return self

    @property
    def receipts(self):
        return self

    @property
    def errors(self):
        return {item["proposal"]: item["error"] for item in self if item["error"] is not None}

    @property
    def failed(self):
        return [item for item in self if item["status"] == "failed"]

    @property
    def by_proposal(self):
        return {item["proposal"]: item for item in self}

    @property
    def by_number(self):
        return {item["number"]: item for item in self}

    @property
    def by_proposal_id(self):
        return {item["proposal_id"]: item for item in self}

    def to_dict(self):
        return {
            "success": self.success,
            "committed": self.committed,
            "retryable": self.retryable,
            "rolled_back": self.rolled_back,
            "results": [
                {
                    key: item[key]
                    for key in (
                        "proposal",
                        "proposal_id",
                        "success",
                        "status",
                        "node_pk",
                        "target_pk",
                        "pos",
                        "error_type",
                        "message",
                    )
                }
                for item in self
            ],
        }


BulkMoveResult = BatchMoveResult
BatchMoveReceipt = BatchMoveResult
BulkMoveReceipt = BatchMoveResult
MoveBatchResult = BatchMoveResult

class IdempotencyConflict(Exception):
    """
    Raised when an idempotency ``source``/``key`` pair is re-used with an
    intent that differs from the one recorded when the command first
    succeeded.

    ``record`` is the existing ``ActionIdempotency`` instance and ``changed``
    is a tuple of the intent roles that no longer match (any of ``'verb'``,
    ``'actor'``, ``'target'`` and ``'action_object'``).
    """

    def __init__(self, record, changed):
        self.record = record
        self.changed = tuple(changed)
        super().__init__(
            "idempotency key %r from source %r was already used with a "
            "different intent (changed: %s)" % (
                record.key, record.source, ', '.join(self.changed)))

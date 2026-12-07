"""Statement-aware incremental parsing (public core-level re-exports).

The implementation lives in
:mod:`sqlfluff.core.parser.incremental`; this module exposes the same
public API at the ``sqlfluff.core.incremental`` path for convenience.
"""

from sqlfluff.core.parser.incremental import (
    Edit,
    IncrementalParser,
    IncrementalParseResult,
    IncrementalParseSession,
    IncrementalStatement,
    StatementPosition,
)

__all__ = (
    "Edit",
    "StatementPosition",
    "IncrementalStatement",
    "IncrementalParseResult",
    "IncrementalParser",
    "IncrementalParseSession",
)

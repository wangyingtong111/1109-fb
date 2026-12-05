from dataclasses import FrozenInstanceError
from sqlfluff.core import Linter
from sqlfluff.utils.analysis.query import Query, CTEReference

linter = Linter(dialect="ansi")
parsed = linter.parse_string("with t as (select 1) select * from t")
query = Query.from_root(parsed.tree, linter.dialect)
ref = query.cte_references[0]

# CTEReference is immutable (frozen dataclass).
try:
    ref.name = "other"
    raise SystemExit("expected FrozenInstanceError")
except FrozenInstanceError:
    print("CTEReference is frozen: OK")

# Public API surface.
assert hasattr(query, "cte_references")
assert hasattr(query, "cte_references_by_segment")
assert hasattr(query, "resolve_cte_reference")
assert hasattr(query, "lookup_cte")  # pre-existing API retained
assert hasattr(query, "cte_definitions")
assert hasattr(query, "recursive")
assert hasattr(query, "with_segment")
print("Public API surface: OK")

# Reference site and definition site are both exposed.
assert ref.reference_segment is not None
assert ref.definition_segment is not None
assert ref.name_segment is not None
assert ref.query is query.ctes["T"]
print("Reference and definition sites: OK")

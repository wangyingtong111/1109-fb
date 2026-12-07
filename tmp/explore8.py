import sqlfluff.utils.analysis.query as q
import sqlfluff.utils.analysis.column_sources as cs
from sqlfluff.core import Linter
from sqlfluff.utils.analysis.query import Query
print("imports OK")
linter = Linter(dialect="ansi")
parsed = linter.parse_string("SELECT * FROM a JOIN b USING (id)")
query = Query.from_root(parsed.tree, linter.dialect)
plan = query.selectables[0].get_column_source_plan({"a": ["id"], "b": ["id", "n"]})
print([(p.name, p.resolved) for p in plan])
# get_type_hints to confirm annotations resolve
import typing
print(typing.get_type_hints(q.Selectable.get_column_source_plan))

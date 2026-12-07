from sqlfluff.core import Linter
from sqlfluff.utils.analysis.query import Query
linter = Linter(dialect="ansi")
sql = "SELECT Id, A.Id FROM T1 AS a JOIN T2 AS b USING (Id)"
parsed = linter.parse_string(sql)
query = Query.from_root(parsed.tree, linter.dialect)
sel = query.selectables[0]
for pc in sel.get_column_source_plan({"A": ["id", "Note"], "B": ["ID", "NOTE"]}):
    print(pc.name, pc.synthetic, pc.resolved, [(o.table_alias, o.column) for o in pc.origins])

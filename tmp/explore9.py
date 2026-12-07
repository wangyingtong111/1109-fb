from sqlfluff.core import Linter
from sqlfluff.utils.analysis.query import Query
linter = Linter(dialect="ansi")
# outer query over subquery, with declarations naming the subquery alias
sql = "SELECT sub.id, sub.note FROM (SELECT 1 AS id) AS sub"
parsed = linter.parse_string(sql)
query = Query.from_root(parsed.tree, linter.dialect)
sel = query.selectables[0]
for pc in sel.get_column_source_plan({"sub": ["id", "note"]}):
    print(pc.name, pc.resolved, [(o.table_alias, o.column, o.alias_info.from_expression_element.raw) for o in pc.origins])

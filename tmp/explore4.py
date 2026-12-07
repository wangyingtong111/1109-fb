from sqlfluff.core import Linter
from sqlfluff.utils.analysis.query import Query

linter = Linter(dialect="ansi")
sql = "SELECT id, a.id FROM a JOIN b USING (id)"
parsed = linter.parse_string(sql)
query = Query.from_root(parsed.tree, linter.dialect)
plan = query.selectables[0].get_column_source_plan({"a": ["id"], "b": ["id"]})
for pc in plan:
    for o in pc.origins:
        ai = o.alias_info
        print(o.table_alias, o.column, "| element:", ai.from_expression_element.raw,
              "| obj_ref:", ai.object_reference.raw if ai.object_reference else None)

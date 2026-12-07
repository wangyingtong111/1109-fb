from sqlfluff.core import Linter
from sqlfluff.utils.analysis.query import Query

sql = "SELECT id, a.id, b.id, * FROM a FULL OUTER JOIN b USING (id)"
linter = Linter(dialect="ansi")
parsed = linter.parse_string(sql)
query = Query.from_root(parsed.tree, linter.dialect)
sel = query.selectables[0]
decls = {"a": ["id", "note"], "b": ["id", "note"]}
for pc in sel.get_column_source_plan(decls):
    print(pc.name, "| synth=", pc.synthetic, "| wc=", pc.from_wildcard,
          "| resolved=", pc.resolved,
          "| origins=", [(o.table_alias, o.column, o.alias_info.ref_str) for o in pc.origins])

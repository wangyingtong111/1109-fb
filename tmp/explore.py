from sqlfluff.core import Linter
from sqlfluff.utils.analysis.query import Query

sql = "SELECT id, a.id, b.id, * FROM a FULL OUTER JOIN b USING (id)"
linter = Linter(dialect="ansi")
parsed = linter.parse_string(sql)
query = Query.from_root(parsed.tree, linter.dialect)
sel = query.selectables[0]
info = sel.select_info
print("table_aliases:")
for a in info.table_aliases:
    print("  ", a.ref_str, a.aliased, repr(a.from_expression_element.raw))
print("using_cols:", [c.raw for c in info.using_cols])
print("targets:")
for t in info.select_targets:
    ref = t.get_child("column_reference")
    wc = t.get_child("wildcard_expression")
    print("  raw=", t.raw, "| ref=", ref.raw if ref else None, "| wc=", bool(wc))
print("wildcards:", sel.get_wildcard_info())

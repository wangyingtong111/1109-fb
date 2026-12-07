from sqlfluff.core import Linter
from sqlfluff.utils.analysis.query import Query

linter = Linter(dialect="ansi")

def show(title, sql, decls=None):
    print("====", title)
    parsed = linter.parse_string(sql)
    query = Query.from_root(parsed.tree, linter.dialect)
    for q in [query, *query.subqueries]:
        for sel in q.selectables:
            print(" selectable:", sel.as_str())
            for pc in sel.get_column_source_plan(decls):
                print("   ", pc.name, "synth=", pc.synthetic, "wc=", pc.from_wildcard,
                      "resolved=", pc.resolved,
                      "origins=", [(o.table_alias, o.column) for o in pc.origins])

# nested: outer select over subquery with same-named fields
show("nested",
     "SELECT id, sub.id FROM (SELECT id, a.id, * FROM a FULL OUTER JOIN b USING (id)) AS sub",
     {"a": ["id", "note"], "b": ["id", "note"]})

# no declarations: legacy behavior still returns analysis, wildcard unresolved
show("no declarations",
     "SELECT id, a.id, * FROM a FULL OUTER JOIN b USING (id)")

# qualified wildcard
show("qualified wildcard",
     "SELECT a.* FROM a JOIN b USING (id)",
     {"a": ["id", "note"], "b": ["id", "note"]})

# same column name on two tables is not treated as same source object
show("unqualified note",
     "SELECT note FROM a JOIN b USING (id)",
     {"a": ["id", "note"], "b": ["id", "note"]})

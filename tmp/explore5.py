from sqlfluff.core import Linter
from sqlfluff.utils.analysis.query import Query

linter = Linter(dialect="ansi")

def show(title, sql, decls=None):
    print("====", title)
    parsed = linter.parse_string(sql)
    query = Query.from_root(parsed.tree, linter.dialect)
    for sel in query.selectables:
        for pc in sel.get_column_source_plan(decls):
            print("   ", pc.name, "synth=", pc.synthetic, "wc=", pc.from_wildcard,
                  "resolved=", pc.resolved,
                  "origins=", [(o.table_alias, o.column) for o in pc.origins])

# expression/literal/function targets
show("expr", "SELECT 1, a.note + b.note AS x, CURRENT_DATE FROM a JOIN b USING (id)",
     {"a": ["id", "note"], "b": ["id", "note"]})

# ON clause rather than USING: unqualified id is ordinary ambiguous ref
show("on clause", "SELECT id FROM a JOIN b ON a.id = b.id",
     {"a": ["id"], "b": ["id"]})

# three-table join, USING on two keys
show("three table", "SELECT * FROM a JOIN b USING (id) JOIN c USING (id, note)",
     {"a": ["id", "note"], "b": ["id", "note"], "c": ["id", "note", "extra"]})

# CTE source
show("cte", "WITH c AS (SELECT 1 AS id) SELECT id, c.id FROM c JOIN b USING (id)",
     {"c": ["id"], "b": ["id"]})

# partial declarations on unqualified wildcard
show("partial wildcard", "SELECT * FROM a JOIN b USING (id)", {"a": ["id", "note"]})

# qualified wildcard missing declaration
show("missing q wildcard", "SELECT a.* FROM a JOIN b USING (id)", {"b": ["id"]})

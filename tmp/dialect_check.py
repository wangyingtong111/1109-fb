from sqlfluff.core import Linter
from sqlfluff.utils.analysis.query import Query

cases = [
    ("bigquery", "with a as (select 1), b as (select * from a) select * from b", 2),
    ("bigquery", "with A as (select 1) select * from a", 1),
    ("mysql", "with Abc as (select 1) select * from abc", 1),
    ("ansi", "with a as (select 1) select * from A", 1),
    ("clickhouse", "with Seed as (select 1) select * from seed", 0),
    ("clickhouse", "with Seed as (select 1) select * from Seed", 1),
    ("postgres", 'with "Seed" as (select 1) select * from "seed"', 0),
    ("postgres", 'with "Seed" as (select 1) select * from "Seed"', 1),
]
for dialect, sql, expected in cases:
    l = Linter(dialect=dialect)
    p = l.parse_string(sql)
    q = Query.from_root(p.tree, l.dialect)
    got = len(q.cte_references)
    status = "OK" if got == expected else "FAIL"
    print(f"{status} {dialect:11} expected={expected} got={got}  {sql}")

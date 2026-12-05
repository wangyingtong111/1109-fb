from sqlfluff.core import Linter
# MySQL case: does existing AM04/lookup treat naked Abc vs abc as same?
from sqlfluff.utils.analysis.query import Query
l = Linter(dialect="mysql")
p = l.parse_string("with Abc as (select 1) select * from abc")
q = Query.from_root(p.tree, l.dialect)
print("ctes keys:", list(q.ctes.keys()))
print("lookup abc:", q.lookup_cte("abc", pop=False) is not None)
print("lookup ABC:", q.lookup_cte("ABC", pop=False) is not None)

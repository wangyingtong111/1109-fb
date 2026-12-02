# Reading Shared-Reference Graphs

Ordinary structuring turns every nested dictionary into a brand-new object.
That is exactly right for tree-shaped data, but some documents describe
*graphs*: the same entity participates in several relationships and is
written once, then referenced by an identifier elsewhere. The
{class}`cattrs.graph.GraphReader` adds an opt-in reading mode that keeps
those shared nodes as a single object while leaving all other data on the
normal structuring rules.

## Definitions and References

A node is *defined* by a mapping carrying the identifier key (`id` by
default). Any other mapping may instead carry the reference key (`ref`) to
point at a definition by number, or by any other hashable value. Only the
classes you register as node classes take part; plain dictionaries and
ordinary embedded objects keep using the regular converter hooks, so
callers never have to add identifiers to data that is not shared.

```{doctest}
>>> from attrs import define
>>> from cattrs import Converter
>>> from cattrs.graph import GraphReader

>>> @define
... class Role:
...     name: str
...     lead: "Role | None" = None
...     backup: "Role | None" = None

>>> @define
... class Department:
...     title: str
...     roles: list[Role]

>>> reader = GraphReader(Converter(), Role)
>>> document = {
...     "title": "engineering",
...     "roles": [
...         {"id": 1, "name": "A", "lead": {"ref": 2}},
...         {"id": 2, "name": "B", "backup": {"ref": 1}},
...     ],
... }
>>> department = reader.read(document, Department)
>>> role_a, role_b = department.roles
>>> role_a.lead is role_b
True
>>> role_b.backup is role_a
True

```

References may appear before their definition; the reader reserves the
shared instance and fills it once the whole document has been walked, so
cycles are supported.

## Exporting

The matching {meth}`GraphReader.write` export emits one definition per
shared node and turns every later occurrence into a reference mapping.

```{doctest}
>>> reader.write(department)["roles"]  # doctest: +SKIP
[
    {"name": "A", "lead": {"ref": 2}, "backup": None, "id": 1},
    {"name": "B", "lead": None, "backup": {"ref": 1}, "id": 2},
]

```

When a graph was produced by {meth}`~GraphReader.read`, the original
identifiers are reused on export; otherwise identifiers are generated.

## Errors and Paths

A failed read raises {class}`~cattrs.graph.GraphStructureError`, an
exception group that collects every independent problem in one place. A
missing reference, a duplicated identifier or an ordinary field validation
error does not hide the others. Use
{func}`cattrs.graph.transform_graph_error` to flatten the group into
`description @ path` strings.

The paths describe the *document*: a bad reference is reported at the
reference site and a duplicated identifier lists every definition site,
rather than reconstructing a path from the resulting object graph. A read
either returns fully populated objects or raises; an unfinished placeholder
never escapes.

Each read keeps its own registry, so reading the same document twice yields
fresh instances instead of reusing the previous graph.


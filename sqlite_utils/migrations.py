from __future__ import annotations

import datetime
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol, TypeAlias, TypeVar, cast

if TYPE_CHECKING:
    from sqlite_utils.db import Database, Table


class _MigrationFunction(Protocol):
    __name__: str

    def __call__(self, db: "Database", /) -> None: ...


_MigrationFunctionT = TypeVar("_MigrationFunctionT", bound=_MigrationFunction)

# A reference to a migration: a bare name (within one set), a
# (set, name) tuple, a "set:name" string, or a Migrations instance used
# in place of its set name (optionally inside a tuple)
MigrationRef: TypeAlias = "str | tuple[Migrations | str, str] | Migrations"


class Migrations:
    migrations_table = "_sqlite_migrations"

    @dataclass
    class _Migration:
        name: str
        fn: _MigrationFunction
        transactional: bool = True
        # Each entry is a bare migration name (a dependency in this set) or a
        # (set_name, migration_name) tuple pointing at any registered set
        depends_on: list[str | tuple[str, str]] = field(default_factory=list)

    @dataclass
    class _AppliedMigration:
        name: str
        # A string timestamp such as "2026-07-04 12:00:00.000000+00:00" -
        # stored as TEXT in the _sqlite_migrations table
        applied_at: str

    def __init__(self, name: str):
        """
        :param name: The name of the migration set. This should be unique.
        """
        self.name = name
        self._migrations: list[Migrations._Migration] = []
        # Other Migrations instances referenced via (instance, name) tuples,
        # so apply() can reach those sets without them being passed again
        self._linked_sets: list[Migrations] = []

    def __call__(
        self,
        *,
        name: str | None = None,
        transactional: bool = True,
        depends_on: MigrationRef | Iterable[MigrationRef] = (),
    ) -> Callable[[_MigrationFunctionT], _MigrationFunctionT]:
        """
        :param name: The name to use for this migration - if not provided,
          the name of the function will be used.
        :param transactional: If ``True`` (the default) the migration and the
          record of it having been applied are wrapped in a transaction, which
          will be rolled back if the migration raises an exception. Pass
          ``False`` for migrations that cannot run inside a transaction, for
          example those that execute ``VACUUM``.
        :param depends_on: Migrations that must be applied before this one.
          A bare name names a migration in this set; a ``(set, name)`` tuple
          or a ``"set:name"`` string names a migration in another set. A
          :class:`Migrations` instance can be used in place of its set name.
          Pass one value or an iterable of values. Dependencies may point at
          migrations that are registered later or that live in another set.
        """

        def inner(func: _MigrationFunctionT) -> _MigrationFunctionT:
            migration_name = name or func.__name__
            if any(m.name == migration_name for m in self._migrations):
                raise ValueError(
                    f"Migration '{migration_name}' is already registered in set '{self.name}'"
                )
            if _is_single_ref(depends_on):
                raw_dependencies: Iterable[MigrationRef] = (depends_on,)
            else:
                raw_dependencies = depends_on
            for ref in raw_dependencies:
                if not _is_single_ref(ref):
                    raise ValueError(
                        f"Invalid migration dependency {ref!r} in set "
                        f"'{self.name}' - use a migration name, a "
                        "'set:name' string, or a (set, name) tuple"
                    )
            for ref in raw_dependencies:
                linked = _linked_set(ref)
                if linked is not None and linked not in self._linked_sets:
                    self._linked_sets.append(linked)
            normalized = [
                _normalize_ref(ref, self.name) for ref in raw_dependencies
            ]
            self._migrations.append(
                self._Migration(
                    migration_name, func, transactional, normalized
                )
            )
            return func

        return inner

    def pending(self, db: "Database") -> list["Migrations._Migration"]:
        """
        Return a list of pending migrations.

        This is a read-only operation - it does not write to the database.
        """
        already_applied = {migration.name for migration in self.applied(db)}
        return [
            migration
            for migration in self._migrations
            if migration.name not in already_applied
        ]

    def applied(self, db: "Database") -> list["Migrations._AppliedMigration"]:
        """
        Return a list of applied migrations, in the order they were applied.

        This is a read-only operation - it does not write to the database.
        """
        table = _table(db, self.migrations_table)
        if not table.exists():
            return []
        return [
            self._AppliedMigration(name=row["name"], applied_at=row["applied_at"])
            for row in table.rows_where(
                "migration_set = ?", [self.name], order_by="rowid"
            )
        ]

    def apply(
        self,
        db: "Database",
        *,
        stop_before: str | Iterable[str] | None = None,
        target: MigrationRef | None = None,
        migration_sets: Iterable["Migrations"] = (),
    ):
        """
        Apply any pending migrations to the database.

        Each migration runs inside a transaction, together with the record of
        it having been applied - if the migration raises an exception its
        changes are rolled back, no record is written and the migration stays
        pending. Migrations registered with ``transactional=False`` run
        outside of a transaction.

        Without ``target`` this set's pending migrations run in registration
        order, as usual.

        With ``target`` (a migration name, a ``(set, name)`` tuple or a
        ``"set:name"`` string) only that migration and the prerequisite
        migrations it depends on are applied. Already-applied prerequisites
        are reused rather than run again, and unrelated migrations stay
        pending. Targets and dependencies may live in other sets; pass those
        sets in ``migration_sets`` (or point ``depends_on`` at the
        :class:`Migrations` instance directly, which links the set itself).

        :raises ValueError: if a ``stop_before`` name matches a migration in
          this set that has already been applied - stopping before it is
          impossible to honor, and no pending migrations are applied
        :raises ValueError: if ``target`` or a dependency names a migration
          or migration set that does not exist, or if the dependency graph
          contains a cycle. These checks run before anything is written to
          the database, and the error names both the migration set and the
          migration name
        """
        if stop_before is not None and target is not None:
            raise ValueError(
                "Pass either stop_before= or target=, not both"
            )
        if target is not None:
            # Resolve the whole plan and validate every reference before
            # creating the migrations table or writing anything
            target_linked = _linked_set(target)
            extra_sets = (
                [*migration_sets, target_linked]
                if target_linked is not None
                else migration_sets
            )
            registry = _build_registry(self, extra_sets)
            plan = _plan_for_target(registry, self, target, db)
            self.ensure_migrations_table(db)
            self._run_migrations(db, registry, plan)
            return
        if stop_before is None:
            stop_before_names = set()
        elif isinstance(stop_before, str):
            stop_before_names = {stop_before}
        else:
            stop_before_names = set(stop_before)
        # A stop_before naming an already-applied migration cannot be
        # honored - error rather than applying everything after it. Names
        # not in this set at all are ignored, because unqualified CLI
        # values are offered to every migration set
        already_applied = stop_before_names.intersection(
            migration.name for migration in self.applied(db)
        )
        if already_applied:
            raise ValueError(
                "Cannot stop before migration{} {} in set '{}' - already "
                "been applied".format(
                    "s" if len(already_applied) > 1 else "",
                    ", ".join(sorted(already_applied)),
                    self.name,
                )
            )
        self.ensure_migrations_table(db)
        for migration in self.pending(db):
            name = migration.name
            if name in stop_before_names:
                return
            self._apply_one(db, {self.name: self}, self.name, name)

    def _run_migrations(
        self,
        db: "Database",
        registry: dict[str, "Migrations"],
        plan: list[tuple[str, str]],
    ):
        for set_name, migration_name in plan:
            self._apply_one(db, registry, set_name, migration_name)

    def _apply_one(
        self,
        db: "Database",
        registry: dict[str, "Migrations"],
        set_name: str,
        migration_name: str,
    ):
        if _is_applied(db, set_name, migration_name):
            # A prerequisite committed by an earlier apply() - or by an
            # earlier step of this one - is reused, never run twice
            return
        migration_set = registry[set_name]
        migration = next(
            migration
            for migration in migration_set._migrations
            if migration.name == migration_name
        )
        if migration.transactional:
            with db.atomic():
                migration.fn(db)
                migration_set._record_applied(db, migration_name)
        else:
            migration.fn(db)
            migration_set._record_applied(db, migration_name)

    def _record_applied(self, db: "Database", name: str):
        _table(db, self.migrations_table).insert(
            {
                "migration_set": self.name,
                "name": name,
                "applied_at": str(datetime.datetime.now(datetime.timezone.utc)),
            }
        )

    def ensure_migrations_table(self, db: "Database"):
        """
        Ensure the _sqlite_migrations table exists and has the correct schema.
        """
        table = _table(db, self.migrations_table)
        if not table.exists():
            table.create(
                {
                    "id": int,
                    "migration_set": str,
                    "name": str,
                    "applied_at": str,
                },
                pk="id",
            )
            table.create_index(["migration_set", "name"], unique=True)
        elif table.pks != ["id"]:
            table.transform(pk="id")
            unique_indexes = {tuple(index.columns) for index in table.indexes}
            if ("migration_set", "name") not in unique_indexes:
                table.create_index(["migration_set", "name"], unique=True)

    def __repr__(self):
        return "<Migrations '{}': [{}]>".format(
            self.name, ", ".join(m.name for m in self._migrations)
        )


def _table(db: "Database", name: str) -> "Table":
    return cast("Table", db[name])


def _format_ref(set_name: str, migration_name: str) -> str:
    return f"{set_name}:{migration_name}"


def _normalize_ref(
    ref: MigrationRef, default_set_name: str
) -> str | tuple[str, str]:
    """Turn any accepted dependency/target reference into the stored form."""
    if isinstance(ref, Migrations):
        # A bare Migrations instance does not name a migration - it has to
        # be paired with a migration name, e.g. (other_set, "name")
        raise ValueError(
            f"Migration set '{ref.name}' was passed without a migration "
            "name - use a (Migrations, name) tuple or a 'set:name' string"
        )
    if isinstance(ref, str):
        set_name, separator, migration_name = ref.partition(":")
        if not separator:
            return ref
        return set_name, migration_name
    # Tuple: (Migrations | str, name)
    set_ref, migration_name = ref
    set_name = set_ref.name if isinstance(set_ref, Migrations) else set_ref
    return set_name, migration_name


def _linked_set(ref: MigrationRef) -> Migrations | None:
    """Return the Migrations instance a reference points at, if any."""
    if isinstance(ref, Migrations):
        return ref
    if isinstance(ref, tuple) and isinstance(ref[0], Migrations):
        return ref[0]
    return None


def _is_single_ref(ref: object) -> bool:
    """Whether ``ref`` is one whole migration reference rather than a list."""
    if isinstance(ref, (str, Migrations)):
        return True
    return (
        isinstance(ref, tuple)
        and len(ref) == 2
        and isinstance(ref[0], (str, Migrations))
        and isinstance(ref[1], str)
    )


def _build_registry(
    root: Migrations, extra_sets: Iterable[Migrations]
) -> dict[str, Migrations]:
    """
    Map every reachable migration set name to its Migrations instance.

    Sets reachable through a dependency tuple that holds a Migrations
    instance are pulled in automatically, so direct Python use does not have
    to pass the same set twice.
    """
    registry: dict[str, Migrations] = {}

    def add(migration_set: Migrations):
        existing = registry.get(migration_set.name)
        if existing is not None and existing is not migration_set:
            raise ValueError(
                f"Two migration sets share the name '{migration_set.name}'"
            )
        registry[migration_set.name] = migration_set

    add(root)
    for migration_set in extra_sets:
        add(migration_set)
    # Fixpoint: follow instance-linked dependencies to discover more sets
    pending = list(registry.values())
    while pending:
        migration_set = pending.pop()
        for linked in migration_set._linked_sets:
            if linked.name not in registry:
                add(linked)
                pending.append(linked)
    return registry


def _resolve_ref(
    ref: str | tuple[str, str],
    default_set_name: str,
    registry: dict[str, Migrations],
) -> tuple[str, str]:
    if isinstance(ref, tuple):
        set_name, migration_name = ref
    else:
        set_name, migration_name = default_set_name, ref
    migration_set = registry.get(set_name)
    if migration_set is None:
        raise ValueError(
            f"Migration set '{set_name}' referenced from set "
            f"'{default_set_name}' is not registered"
        )
    if not any(m.name == migration_name for m in migration_set._migrations):
        raise ValueError(
            f"Migration '{migration_name}' is not registered in set "
            f"'{set_name}'"
        )
    return set_name, migration_name


def _is_applied(db: "Database", set_name: str, migration_name: str) -> bool:
    table = _table(db, Migrations.migrations_table)
    if not table.exists():
        return False
    return (
        table.count_where(
            "migration_set = ? and name = ?", [set_name, migration_name]
        )
        > 0
    )


def _plan_for_target(
    registry: dict[str, Migrations],
    root: Migrations,
    target: MigrationRef,
    db: "Database",
) -> list[tuple[str, str]]:
    """
    Resolve ``target`` plus every prerequisite it needs into an order in
    which the pending ones can run.

    All references are validated and the graph is checked for cycles before
    this returns, so the caller has not created the migrations table or made
    any other write when a ValueError is raised.
    """
    target_ref = _normalize_ref(target, root.name)
    target_key = _resolve_ref(target_ref, root.name, registry)

    # Build the dependency graph for every migration reachable from target
    graph: dict[tuple[str, str], list[tuple[str, str]]] = {}
    to_build = [target_key]
    while to_build:
        set_name, migration_name = to_build.pop()
        if (set_name, migration_name) in graph:
            continue
        migration_set = registry[set_name]
        migration = next(
            migration
            for migration in migration_set._migrations
            if migration.name == migration_name
        )
        edges = [
            _resolve_ref(dependency, set_name, registry)
            for dependency in migration.depends_on
        ]
        graph[(set_name, migration_name)] = edges
        to_build.extend(edge for edge in edges if edge not in graph)

    # Iterative DFS post-order: dependencies before dependents, with a
    # WHITE/GRAY/BLACK coloring that reports the first cycle found
    WHITE, GRAY, BLACK = 0, 1, 2
    colors: dict[tuple[str, str], int] = {}
    stack: list[tuple[tuple[str, str], int]] = [(target_key, 0)]
    order: list[tuple[str, str]] = []
    while stack:
        key, index = stack[-1]
        if index == 0:
            colors[key] = GRAY
        edges = graph[key]
        if index < len(edges):
            edge = edges[index]
            stack[-1] = (key, index + 1)
            edge_color = colors.get(edge, WHITE)
            if edge_color == GRAY:
                cycle = [
                    node
                    for node, _ in stack
                    if colors.get(node) == GRAY
                ]
                cycle.append(edge)
                raise ValueError(
                    "Migration dependency cycle detected: "
                    + " -> ".join(_format_ref(*node) for node in cycle)
                )
            if edge_color == WHITE:
                stack.append((edge, 0))
        else:
            colors[key] = BLACK
            order.append(key)
            stack.pop()

    # Already-applied nodes are reused, not re-run, so they drop out of the
    # execution plan (their own dependencies were applied with them)
    return [key for key in order if not _is_applied(db, *key)]

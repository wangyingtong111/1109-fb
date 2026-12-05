import pytest

import sqlite_utils
from sqlite_utils import Migrations


@pytest.fixture
def migrations():
    migrations = Migrations("test")

    @migrations()
    def m001(db):
        db.table("dogs").insert({"name": "Cleo"})

    @migrations()
    def m002(db):
        db.table("cats").create({"name": str})
        db.execute("insert into dogs (name) values ('Pancakes')")

    return migrations


@pytest.fixture
def migrations_not_ordered_alphabetically():
    # Names order alphabetically in the wrong direction but this
    # should still be applied correctly.
    migrations = Migrations("test")

    @migrations()
    def m002(db):
        db.table("dogs").insert({"name": "Cleo"})

    @migrations()
    def m001(db):
        db.table("cats").create({"name": str})
        db.execute("insert into dogs (name) values ('Pancakes')")

    return migrations


@pytest.fixture
def migrations2():
    migrations = Migrations("test2")

    @migrations()
    def m001(db):
        db.table("dogs2").insert({"name": "Cleo"})

    return migrations


def test_basic(migrations):
    db = sqlite_utils.Database(memory=True)
    assert db.table_names() == []
    migrations.apply(db)
    assert set(db.table_names()) == {"_sqlite_migrations", "dogs", "cats"}


def test_stop_before(migrations):
    db = sqlite_utils.Database(memory=True)
    assert db.table_names() == []
    migrations.apply(db, stop_before="m002")
    assert set(db.table_names()) == {"_sqlite_migrations", "dogs"}
    migrations.apply(db)
    assert set(db.table_names()) == {"_sqlite_migrations", "dogs", "cats"}


def test_two_migration_sets(migrations, migrations2):
    db = sqlite_utils.Database(memory=True)
    assert db.table_names() == []
    migrations.apply(db)
    migrations2.apply(db)
    assert set(db.table_names()) == {"_sqlite_migrations", "dogs", "cats", "dogs2"}


def test_order_does_not_matter(migrations, migrations_not_ordered_alphabetically):
    db1 = sqlite_utils.Database(memory=True)
    db2 = sqlite_utils.Database(memory=True)
    migrations.apply(db1)
    migrations_not_ordered_alphabetically.apply(db2)
    assert db1.schema == db2.schema


def test_applied_at_is_a_string(migrations):
    db = sqlite_utils.Database(memory=True)
    migrations.apply(db)
    applied = migrations.applied(db)
    assert len(applied) == 2
    for migration in applied:
        # applied_at is the TEXT timestamp straight from the
        # _sqlite_migrations table, e.g. "2026-07-04 12:00:00.000000+00:00"
        assert isinstance(migration.applied_at, str)
        assert migration.applied_at.endswith("+00:00")


def test_failing_migration_rolls_back(migrations):
    @migrations()
    def m003(db):
        db.table("birds").create({"name": str})
        db.execute("insert into dogs (name) values ('Dozer')")
        raise ValueError("boom")

    db = sqlite_utils.Database(memory=True)
    with pytest.raises(ValueError):
        migrations.apply(db)
    # m001 and m002 committed before the failure and stay applied
    assert set(db.table_names()) == {"_sqlite_migrations", "dogs", "cats"}
    assert [r["name"] for r in db.table("dogs").rows] == ["Cleo", "Pancakes"]
    assert [m.name for m in migrations.applied(db)] == ["m001", "m002"]
    # Everything m003 did was rolled back and it is still pending
    assert [m.name for m in migrations.pending(db)] == ["m003"]


def test_rerun_after_failure_applies_each_migration_once():
    state = {"fail": True}
    migrations = Migrations("test")

    @migrations()
    def m001(db):
        db.table("dogs").insert({"name": "Cleo"})

    @migrations()
    def m002(db):
        db.table("dogs").insert({"name": "Pancakes"})
        if state["fail"]:
            raise ValueError("boom")

    db = sqlite_utils.Database(memory=True)
    with pytest.raises(ValueError):
        migrations.apply(db)
    state["fail"] = False
    migrations.apply(db)
    # m001 must not have been re-applied, m002 applied exactly once
    assert [r["name"] for r in db.table("dogs").rows] == ["Cleo", "Pancakes"]
    assert [m.name for m in migrations.applied(db)] == ["m001", "m002"]


def test_non_transactional_migration_allows_vacuum(tmpdir):
    path = str(tmpdir / "test.db")
    db = sqlite_utils.Database(path)
    migrations = Migrations("test")

    @migrations()
    def m001(db):
        db.table("dogs").insert({"name": "Cleo"})

    @migrations(transactional=False)
    def m002(db):
        db.execute("VACUUM")

    migrations.apply(db)
    assert [m.name for m in migrations.applied(db)] == ["m001", "m002"]
    db.close()


def test_apply_composes_inside_outer_transaction(migrations):
    db = sqlite_utils.Database(memory=True)
    with pytest.raises(ZeroDivisionError), db.atomic():
        migrations.apply(db)
        raise ZeroDivisionError
    # The outer transaction rolled back, taking the migrations with it
    assert db.table_names() == []


@pytest.mark.parametrize(
    "create_table,pk",
    (
        (
            {
                "migration_set": str,
                "name": str,
                "applied_at": str,
            },
            "name",
        ),
        (
            {
                "migration_set": str,
                "name": str,
                "applied_at": str,
            },
            ("migration_set", "name"),
        ),
    ),
)
def test_upgrades_sqlite_migrations(migrations, create_table, pk):
    db = sqlite_utils.Database(memory=True)
    db.table("_sqlite_migrations").create(create_table, pk=pk)
    assert db.table_names() == ["_sqlite_migrations"]
    assert db.table("_sqlite_migrations").pks == (
        [pk] if isinstance(pk, str) else list(pk)
    )
    migrations.apply(db)
    assert db.table("_sqlite_migrations").pks == ["id"]


def test_pending_and_applied_are_read_only(migrations):
    db = sqlite_utils.Database(memory=True)
    assert [m.name for m in migrations.pending(db)] == ["m001", "m002"]
    assert migrations.applied(db) == []
    # Neither call should have created the tracking table
    assert db.table_names() == []


def test_duplicate_migration_name_errors():
    migrations = Migrations("test")

    @migrations()
    def m001(db):
        pass

    with pytest.raises(ValueError) as ex:

        @migrations(name="m001")
        def m001_again(db):
            pass

    assert "m001" in str(ex.value)


def test_stop_before_applied_migration_errors(migrations):
    # Stopping before a migration that has already been applied is
    # impossible to honor - previously the stop name was only checked
    # against pending migrations, so everything after it was applied
    db = sqlite_utils.Database(memory=True)
    migrations.apply(db, stop_before="m002")  # applies m001 only
    with pytest.raises(ValueError) as ex:
        migrations.apply(db, stop_before="m001")
    assert "m001" in str(ex.value)
    assert "already been applied" in str(ex.value)
    # Nothing else was applied
    assert not db.table("cats").exists()


def test_stop_before_applied_migration_errors_before_any_apply(migrations):
    # The error fires before any pending migration runs, even those that
    # come before the already-applied stop target in registration order
    db = sqlite_utils.Database(memory=True)
    only_second = Migrations("test")

    @only_second()
    def m002(db):
        db.table("cats").create({"name": str})

    only_second.apply(db)  # m002 applied, m001 still pending
    with pytest.raises(ValueError):
        migrations.apply(db, stop_before="m002")
    assert not db.table("dogs").exists()


def _target_scenario_sets():
    # init and an independent future are registered first; report is
    # registered before clean even though it depends on it
    current = Migrations("current")

    @current()
    def init(db):
        db.table("init_data").insert({"marker": "init"})

    @current()
    def future(db):
        db.table("future_data").insert({"marker": "future"})

    @current(depends_on=["init", "clean"])
    def report(db):
        # report can query the data clean left behind
        clean_rows = list(db.table("clean_data").rows)
        assert clean_rows == [{"marker": "clean"}]
        init_rows = list(db.table("init_data").rows)
        assert init_rows == [{"marker": "init"}]
        db.table("report_data").insert({"marker": "report"})

    @current()
    def clean(db):
        db.table("clean_data").insert({"marker": "clean"})

    # Another set happens to have an unrelated migration with the same name
    other = Migrations("other")

    @other()
    def clean(db):
        db.table("other_clean").insert({"marker": "other"})

    return current, other


def test_target_applies_target_and_missing_prerequisites_only():
    current, other = _target_scenario_sets()
    db = sqlite_utils.Database(memory=True)
    current.apply(db, target="report")
    # init, this set's clean and report are applied; the two unrelated
    # migrations stay pending
    assert [
        (row["migration_set"], row["name"])
        for row in db.table("_sqlite_migrations").rows
    ] == [
        ("current", "init"),
        ("current", "clean"),
        ("current", "report"),
    ]
    assert not db.table("future_data").exists()
    assert not db.table("other_clean").exists()
    assert [m.name for m in current.pending(db)] == ["future"]
    assert [m.name for m in other.pending(db)] == ["clean"]


def test_target_qualified_string_and_tuple_forms():
    current, other = _target_scenario_sets()
    db = sqlite_utils.Database(memory=True)
    # Same-name migrations are disambiguated by set
    current.apply(db, target="current:report")
    assert [m.name for m in current.applied(db)] == ["init", "clean", "report"]
    assert other.applied(db) == []
    # A tuple target can name another set's migration directly
    current.apply(db, target=(other, "clean"))
    assert [m.name for m in other.applied(db)] == ["clean"]
    assert db.table("other_clean").exists()


def test_target_reuses_already_applied_prerequisites_after_failure():
    current, _ = _target_scenario_sets()
    state = {"fail": True}

    @current(depends_on="report")
    def terminal(db):
        if state["fail"]:
            # Fails inside the migration transaction
            db.table("terminal_data").create({"marker": str})
            raise RuntimeError("boom")
        db.table("terminal_data").insert({"marker": "terminal"})

    db = sqlite_utils.Database(memory=True)
    with pytest.raises(RuntimeError):
        current.apply(db, target="terminal")
    # The terminal migration's transaction rolled back; its committed
    # prerequisites are still in place and stay applied
    assert [m.name for m in current.applied(db)] == [
        "init",
        "clean",
        "report",
    ]
    assert not db.table("terminal_data").exists()
    assert [m.name for m in current.pending(db)] == ["future", "terminal"]
    # Fix the failure and re-run: prerequisites are reused, not re-applied
    state["fail"] = False
    current.apply(db, target="terminal")
    assert [m.name for m in current.applied(db)] == [
        "init",
        "clean",
        "report",
        "terminal",
    ]
    assert [m.name for m in current.pending(db)] == ["future"]
    assert list(db.table("terminal_data").rows) == [
        {"marker": "terminal"}
    ]


def test_target_already_applied_is_a_noop():
    runs = {"count": 0}
    migrations = Migrations("test")

    @migrations()
    def only(db):
        runs["count"] += 1

    db = sqlite_utils.Database(memory=True)
    migrations.apply(db, target="only")
    migrations.apply(db, target="only")
    assert runs["count"] == 1
    assert [m.name for m in migrations.applied(db)] == ["only"]


def test_target_missing_dependency_errors_before_any_write():
    migrations = Migrations("test")

    @migrations(depends_on="ghost")
    def m001(db):
        db.table("dogs").insert({"name": "Cleo"})

    db = sqlite_utils.Database(memory=True)
    with pytest.raises(ValueError) as ex:
        migrations.apply(db, target="m001")
    # The error can be located by set and migration name
    message = str(ex.value)
    assert "ghost" in message
    assert "test" in message
    # Nothing was written - not even the migrations tracking table
    assert db.table_names() == []


def test_target_unknown_migration_and_set_errors_before_any_write():
    migrations = Migrations("test")

    @migrations()
    def m001(db):
        pass

    other = Migrations("other")

    @other(depends_on="missing_set:thing")
    def o001(db):
        pass

    db = sqlite_utils.Database(memory=True)
    with pytest.raises(ValueError) as ex:
        migrations.apply(db, target="unknown")
    assert "unknown" in str(ex.value)
    assert "test" in str(ex.value)
    with pytest.raises(ValueError) as ex:
        other.apply(db, target="o001")
    assert "missing_set" in str(ex.value)
    assert "other" in str(ex.value)
    assert db.table_names() == []


def test_target_dependency_cycle_errors_before_any_write():
    migrations = Migrations("test")

    @migrations(depends_on="m003")
    def m001(db):
        pass

    @migrations(depends_on="m001")
    def m002(db):
        pass

    @migrations(depends_on="m002")
    def m003(db):
        pass

    db = sqlite_utils.Database(memory=True)
    with pytest.raises(ValueError) as ex:
        migrations.apply(db, target="m001")
    message = str(ex.value)
    assert "cycle" in message
    # Every migration in the cycle is identified by set and name
    assert "test:m001" in message
    assert "test:m002" in message
    assert "test:m003" in message
    assert db.table_names() == []


def test_unrelated_cycle_does_not_block_target():
    migrations = Migrations("test")

    @migrations()
    def good(db):
        db.table("good").insert({"marker": "good"})

    @migrations(depends_on="cyc2")
    def cyc1(db):
        pass

    @migrations(depends_on="cyc1")
    def cyc2(db):
        pass

    db = sqlite_utils.Database(memory=True)
    # The cycle is not reachable from the target, so it is not validated
    migrations.apply(db, target="good")
    assert [m.name for m in migrations.applied(db)] == ["good"]
    # But targeting a node in the cycle still errors without writing
    with pytest.raises(ValueError) as ex:
        migrations.apply(db, target="cyc1")
    assert "cycle" in str(ex.value)


def test_target_and_stop_before_are_mutually_exclusive(migrations):
    db = sqlite_utils.Database(memory=True)
    with pytest.raises(ValueError):
        migrations.apply(db, target="m002", stop_before="m001")
    assert db.table_names() == []


def test_cross_group_dependency_via_instance_link():
    sales = Migrations("sales")

    @sales()
    def create_customers(db):
        db.table("customers").insert({"name": "Acme"})

    reports = Migrations("reports")

    @reports(depends_on=[(sales, "create_customers")])
    def sales_report(db):
        assert list(db.table("customers").rows) == [{"name": "Acme"}]
        db.table("sales_reports").insert({"ok": 1})

    db = sqlite_utils.Database(memory=True)
    # The instance link pulls the other set in without migration_sets=
    reports.apply(db, target="sales_report")
    assert [
        (row["migration_set"], row["name"])
        for row in db.table("_sqlite_migrations").rows
    ] == [
        ("sales", "create_customers"),
        ("reports", "sales_report"),
    ]


def test_cross_group_dependency_via_string_needs_migration_sets():
    sales = Migrations("sales")

    @sales()
    def create_customers(db):
        db.table("customers").insert({"name": "Acme"})

    billing = Migrations("billing")

    @billing(depends_on=["sales:create_customers"])
    def bill(db):
        db.table("bills").insert({"n": 1})

    db = sqlite_utils.Database(memory=True)
    # String references can only resolve sets the caller made available
    with pytest.raises(ValueError) as ex:
        billing.apply(db, target="bill")
    assert "sales" in str(ex.value)
    assert db.table_names() == []
    billing.apply(db, target="bill", migration_sets=[sales])
    assert [
        (row["migration_set"], row["name"])
        for row in db.table("_sqlite_migrations").rows
    ] == [
        ("sales", "create_customers"),
        ("billing", "bill"),
    ]


def test_registration_order_apply_is_unchanged(migrations):
    # Without target= the whole pending set still runs in registration order
    db = sqlite_utils.Database(memory=True)
    migrations.apply(db)
    assert [m.name for m in migrations.applied(db)] == ["m001", "m002"]


def test_invalid_dependency_reference_errors_at_registration():
    migrations = Migrations("test")
    with pytest.raises(ValueError) as ex:

        @migrations(depends_on=[("only", "two", "three")])
        def m001(db):
            pass

    assert "Invalid migration dependency" in str(ex.value)
    assert "test" in str(ex.value)


def test_dependency_accepts_single_value_and_iterables():
    migrations = Migrations("test")

    @migrations()
    def a(db):
        pass

    @migrations()
    def b(db):
        pass

    # A bare string is one dependency, not an iterable of characters
    @migrations(depends_on="a")
    def c(db):
        pass

    # A list declares several dependencies
    @migrations(depends_on=["a", "b"])
    def d(db):
        pass

    assert migrations._migrations[2].depends_on == ["a"]
    assert migrations._migrations[3].depends_on == ["a", "b"]

from django.test import TestCase

import django_tables2 as tables
from django_tables2 import MISSING, RequestConfig
from django_tables2.utils import SortKey, compare_values

from .app.models import Declaration, Person
from .utils import build_request


# Application records. Grade is either a business value (0 or 7) or missing.
# None means "ungraded" while 0 is a legitimate grade.
LIST_RECORDS = [
    {"ref": "R4", "grade": 7, "name": "D"},
    {"ref": "R1", "grade": None, "name": "A"},
    {"ref": "R2", "grade": 0, "name": "B"},
    {"ref": "R5", "grade": None, "name": "E"},
    {"ref": "R3", "grade": 7, "name": "C"},
    {"ref": "R6", "grade": 0, "name": "F"},
]


def grade_order_key(record):
    """Business ordering key shared by the list and queryset data sources."""
    if isinstance(record, dict):
        grade = record.get("grade", None)
    else:
        grade = getattr(record, "grade", None)

    return MISSING if grade is None else grade


def absent_grade_order_key(record):
    """Variant where the grade key is genuinely absent from some records."""
    if isinstance(record, dict):
        if "grade" not in record:
            return MISSING
        grade = record["grade"]
    else:
        grade = getattr(record, "grade", None)
    return MISSING if grade is None else grade


class RatingTable(tables.Table):
    ref = tables.Column()
    name = tables.Column()
    grade = tables.Column(order_key=grade_order_key)


class OrderKeySharedContractTest(TestCase):
    """The same ordering must be produced irrespective of the data source."""

    @classmethod
    def setUpTestData(cls):
        Declaration.objects.all().delete()
        for row in LIST_RECORDS:
            Declaration.objects.create(ref=row["ref"], name=row["name"], grade=row["grade"])

    def _refs(self, table):
        return [row.get_cell("ref") for row in table.rows]

    def _both_sources(self, order_by):
        list_table = RatingTable([dict(row) for row in LIST_RECORDS], order_by=order_by)
        # order_by("pk") gives the same input order as LIST_RECORDS, so the
        # stable tie ordering is comparable across both data sources.
        queryset_table = RatingTable(Declaration.objects.order_by("pk"), order_by=order_by)
        return self._refs(list_table), self._refs(queryset_table)

    def test_ascending_keeps_zero_before_missing(self):
        # Ascending: 0, 7, ungraded; zero is a genuine value, ungraded last.
        list_refs, queryset_refs = self._both_sources("grade")
        expected = ["R2", "R6", "R4", "R3", "R1", "R5"]
        self.assertEqual(list_refs, expected)
        self.assertEqual(queryset_refs, expected)

    def test_descending_direction(self):
        # Descending: 7, 0, ungraded. Ungraded stays last in both directions.
        list_refs, queryset_refs = self._both_sources("-grade")
        expected = ["R4", "R3", "R2", "R6", "R1", "R5"]
        self.assertEqual(list_refs, expected)
        self.assertEqual(queryset_refs, expected)

    def test_zero_is_a_valid_business_value(self):
        data = [
            {"ref": "a", "grade": 0},
            {"ref": "b", "grade": None},
            {"ref": "c", "grade": 0},
        ]

        class Table(tables.Table):
            ref = tables.Column()
            grade = tables.Column(order_key=grade_order_key)

        table = Table(data, order_by="grade")
        self.assertEqual([r.get_cell("ref") for r in table.rows], ["a", "c", "b"])

    def test_ties_keep_a_stable_business_order(self):
        # Equal grades fall back to insertion order without reordering rows.
        data = [
            {"ref": "z", "grade": 7},
            {"ref": "a", "grade": 7},
            {"ref": "m", "grade": 7},
        ]

        class Table(tables.Table):
            ref = tables.Column()
            grade = tables.Column(order_key=grade_order_key)

        table = Table(data, order_by="grade")
        self.assertEqual([r.get_cell("ref") for r in table.rows], ["z", "a", "m"])

    def test_absent_key_follows_the_same_policy_as_null(self):
        data = [
            {"ref": "present", "grade": 0},
            {"ref": "absent"},
        ]

        class Table(tables.Table):
            ref = tables.Column()
            grade = tables.Column(order_key=absent_grade_order_key)

        table = Table(data, order_by="-grade")
        self.assertEqual([r.get_cell("ref") for r in table.rows], ["present", "absent"])

    def test_pagination_members_match_between_sources(self):
        class PaginatedTable(RatingTable):
            class Meta:
                per_page = 2

        list_table = PaginatedTable([dict(row) for row in LIST_RECORDS], order_by="-grade")
        list_table.paginate(page=2)
        queryset_table = PaginatedTable(Declaration.objects.order_by("pk"), order_by="-grade")
        queryset_table.paginate(page=2)

        self.assertEqual(
            [row.get_cell("ref") for row in list_table.page.object_list],
            [row.get_cell("ref") for row in queryset_table.page.object_list],
        )


class OrderKeyMultiColumnTest(TestCase):
    def setUp(self):
        self.data = [dict(row) for row in LIST_RECORDS]

    def _refs(self, table):
        return [row.get_cell("ref") for row in table.rows]

    def test_custom_column_with_traditional_tie_breaker(self):
        # grade uses an order_key; ref uses a normal accessor. The tie breaker
        # must keep its own direction instead of being dropped.
        ascending = RatingTable(self.data, order_by=("grade", "-ref"))
        self.assertEqual(self._refs(ascending), ["R6", "R2", "R4", "R3", "R5", "R1"])

        descending = RatingTable(self.data, order_by=("-grade", "ref"))
        self.assertEqual(self._refs(descending), ["R3", "R4", "R2", "R6", "R1", "R5"])

    def test_alias_order_does_not_change_tie_contract(self):
        first = RatingTable(self.data, order_by=("grade", "ref"))
        second = RatingTable(self.data, order_by=("ref", "grade"))

        # Different significance is expected, but the member set is identical.
        self.assertEqual(
            sorted(self._refs(first)),
            sorted(self._refs(second)),
        )

    def test_traditional_column_keeps_its_column_type(self):
        # When only one of several columns has an order_key, the other column
        # still uses its declared accessor and direction.
        table = RatingTable(self.data, order_by=("name", "grade"))
        names = [row.get_cell("name") for row in table.rows]
        self.assertEqual(names, sorted(names))


class MissingValuePolicyTest(TestCase):
    def test_missing_is_last_whatever_the_direction(self):
        data = [{"v": 2}, {"v": None}, {"v": 1}]

        class Table(tables.Table):
            v = tables.Column(
                order_key=lambda record: MISSING if record["v"] is None else record["v"]
            )

        ascending = Table([dict(row) for row in data], order_by="v")
        self.assertEqual([r.record["v"] for r in ascending.rows], [1, 2, None])

        descending = Table([dict(row) for row in data], order_by="-v")
        self.assertEqual([r.record["v"] for r in descending.rows], [2, 1, None])

    def test_plain_sentinel_uses_the_same_policy_as_absent_value(self):
        data = [
            {"ref": "ok", "state": "known"},
            {"ref": "unknown-text", "state": "未知"},
            {"ref": "absent"},
        ]

        class Table(tables.Table):
            ref = tables.Column()
            state = tables.Column(
                order_key=lambda record: record.get("state", MISSING),
                missing_values=("未知",),
            )

        table = Table(data, order_by="state")
        self.assertEqual(
            [row.get_cell("ref") for row in table.rows],
            ["ok", "unknown-text", "absent"],
        )

    def test_unbound_model_field_does_not_trigger_database_rule(self):
        class Table(tables.Table):
            ref = tables.Column(accessor="last_name")
            computed = tables.Column(
                accessor="first_name",
                order_key=lambda record: MISSING
                if not record.first_name
                else len(record.first_name),
            )

        Person.objects.create(first_name="Bob", last_name="R1")
        Person.objects.create(first_name="Alice", last_name="R2")

        # "computed" is not a model field; ordering must run through order_key in
        # Python and must never fall back to a different database rule.
        table = Table(Person.objects.order_by("pk"), order_by="computed")
        self.assertEqual(
            [row.get_cell("ref") for row in table.rows],
            ["R1", "R2"],
        )


class DuplicateAliasTest(TestCase):
    def test_duplicate_alias_keeps_first_occurrence(self):
        class Table(tables.Table):
            grade = tables.Column(order_key=grade_order_key)
            ref = tables.Column()

        data = [dict(row) for row in LIST_RECORDS]

        table = Table(data, order_by=("grade", "-grade", "ref"))
        self.assertEqual(table.order_by, ("grade", "ref"))

        request = build_request("/?sort=grade&sort=-grade&sort=ref")
        configured = Table(data)
        RequestConfig(request, paginate=False).configure(configured)
        self.assertEqual(configured.order_by, ("grade", "ref"))

    def test_saved_ordering_reproduces_the_same_page(self):
        class Table(tables.Table):
            grade = tables.Column(order_key=grade_order_key)
            ref = tables.Column()

            class Meta:
                per_page = 3

        first = Table([dict(row) for row in LIST_RECORDS], order_by=("grade", "-grade"))
        first.paginate(page=1)
        saved = tuple(first.order_by)

        second = Table([dict(row) for row in LIST_RECORDS], order_by=saved)
        second.paginate(page=1)

        self.assertEqual(
            [row.get_cell("ref") for row in first.page.object_list],
            [row.get_cell("ref") for row in second.page.object_list],
        )


class SortKeyUtilitiesTest(TestCase):
    def test_order_key_must_be_callable(self):
        with self.assertRaisesMessage(TypeError, "order_key must be callable or None"):
            tables.Column(order_key="not-callable")

    def test_missing_singleton(self):
        self.assertIs(MISSING, tables.MISSING)
        self.assertFalse(bool(MISSING))

    def test_compare_values_missing_policy(self):
        self.assertEqual(compare_values(MISSING, 0), 1)
        self.assertEqual(compare_values(0, MISSING), -1)
        self.assertEqual(compare_values(MISSING, MISSING), 0)

    def test_compare_values_direction(self):
        self.assertEqual(compare_values(1, 2), -1)
        self.assertEqual(compare_values(1, 2, reverse=True), 1)

    def test_sort_key_is_stable(self):
        data = [{"g": 1, "ref": "b"}, {"g": 1, "ref": "a"}, {"g": 0, "ref": "c"}]
        key = SortKey(((lambda record: record["g"], False),))
        ordered = sorted(data, key=key.key)
        self.assertEqual([row["ref"] for row in ordered], ["c", "b", "a"])

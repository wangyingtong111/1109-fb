"""Merge parallel-branch data by a business identifier.

The regular workflow merge is intentionally left alone.  This module is an
opt-in strategy for data collections such as a list of required materials,
where several branches may add fields to the same business item.

The important distinction is between a value inherited from the parent and a
value actually produced by a branch.  Branches receive a copy of the parent
data, so simply looking at a branch receipt is not enough: a branch that never
touched an item still returns that item.  Contributions are therefore calculated
against the parent's baseline.  Fields that are unchanged from the baseline
are not submissions and do not create provenance entries.
"""

from copy import deepcopy
from dataclasses import dataclass


DEFAULT_BUSINESS_KEY = 'id'
DEFAULT_SOURCES_KEY = '_sources'
DEFAULT_CONFLICTS_KEY = '_merge_conflicts'
DEFAULT_BASE_SOURCE = '__base__'
_ITEM_METADATA = frozenset({DEFAULT_SOURCES_KEY})


class MergeConflictError(ValueError):
    """Raised when a strategy is configured to reject field conflicts."""

    def __init__(self, conflicts):
        self.conflicts = list(conflicts)
        item_ids = sorted({conflict['item_id'] for conflict in self.conflicts})
        fields = sorted({conflict['field'] for conflict in self.conflicts})
        super().__init__(
            'Conflicting values for business item(s) '
            f'{", ".join(str(item_id) for item_id in item_ids)} '
            f'on field(s) {", ".join(str(field) for field in fields)}'
        )


@dataclass(frozen=True)
class MergeConflict:
    item_id: object
    field: str
    base: object
    submissions: tuple

    def as_dict(self):
        return {
            'item_id': deepcopy(self.item_id),
            'field': self.field,
            'base': deepcopy(self.base),
            'submissions': [
                {'source': source, 'value': deepcopy(value)}
                for source, value in self.submissions
            ],
        }


def _values_equal(left, right):
    try:
        return left == right
    except Exception:
        return False


def _items_from(value, key):
    """Return an ordered list of item dictionaries from a collection value."""

    if value is None:
        return []

    if isinstance(value, dict):
        if key in value:
            return [deepcopy(value)]
        items = []
        for item_id, item in value.items():
            if not isinstance(item, dict):
                raise TypeError(f'Business item {item_id!r} must be a mapping')
            if key in item and not _values_equal(item[key], item_id):
                raise ValueError(
                    f'Business item key {item[key]!r} does not match collection key {item_id!r}'
                )
            item = deepcopy(item)
            item.setdefault(key, item_id)
            items.append(item)
        return items

    if isinstance(value, (list, tuple)):
        items = []
        for item in value:
            if not isinstance(item, dict):
                raise TypeError('Business items must be mappings')
            if key not in item:
                raise ValueError(f'Business item is missing key {key!r}: {item!r}')
            items.append(deepcopy(item))
        return items

    raise TypeError('A business merge collection must be a list, tuple, or mapping')


def _index_items(items, key):
    """Collapse duplicate business IDs while retaining their first position."""

    order = []
    indexed = {}
    for item in items:
        item_id = item[key]
        try:
            hash(item_id)
        except TypeError:
            raise ValueError(f'Business item has an invalid key value: {item_id!r}')
        if item_id not in indexed:
            order.append(item_id)
            indexed[item_id] = {}
        indexed[item_id].update(deepcopy(item))
    return order, indexed


def _is_business_mapping(value, key):
    return (
        isinstance(value, dict)
        and key not in value
        and all(isinstance(item, dict) for item in value.values())
    )


class BusinessMergeState:
    """Incremental, reversible merge of business items from parallel branches.

    ``base`` is the data before the parallel split.  Each branch submits the
    collection it returned.  Submissions are keyed by source, so confirming the
    same branch more than once replaces that branch's contribution instead of
    duplicating provenance.

    Branch order is independent of completion order.  The order given to
    :meth:`set_branch_order`, or the order in which branches submit, controls
    the order of newly introduced business IDs.
    """

    def __init__(
        self,
        base=None,
        *,
        key=DEFAULT_BUSINESS_KEY,
        source_order=None,
        sources_key=DEFAULT_SOURCES_KEY,
        base_source=DEFAULT_BASE_SOURCE,
        conflict_mode='record',
        include_sources=True,
    ):
        self.key = key
        self.sources_key = sources_key
        self.base_source = base_source
        self.conflict_mode = conflict_mode.lower() if isinstance(conflict_mode, str) else conflict_mode
        self.include_sources = include_sources
        self._base_order, self._base_items = _index_items(_items_from(base, key), key)
        self._mapping_output = _is_business_mapping(base, key) if base is not None else None
        self._branch_order = list(source_order or [])
        self._branch_submissions = {}
        self._last_result = None
        self._last_conflicts = []

    @property
    def base(self):
        items = [deepcopy(self._base_items[item_id]) for item_id in self._base_order]
        return self._format_items(items)

    @property
    def branch_order(self):
        return list(self._branch_order)

    @property
    def submissions(self):
        return deepcopy(self._branch_submissions)

    def set_branch_order(self, source_order):
        """Set the business-defined branch order and rebuild the result."""

        self._branch_order = list(source_order)
        self._last_result = None
        return self.result

    def submit(self, source, collection, *, baseline=None):
        """Record or replace one branch's contribution.

        ``baseline`` can be supplied when a branch received a different initial
        value than the workflow's parent baseline (for example, a nested
        subprocess).  It defaults to the state's parent baseline.
        """

        if source is None:
            raise ValueError('A business merge submission requires a source')
        source = str(source)
        if self._mapping_output is None and collection is not None:
            self._mapping_output = _is_business_mapping(collection, self.key)
        if source not in self._branch_order:
            self._branch_order.append(source)
        self._branch_submissions[source] = {
            'items': _items_from(collection, self.key),
            'baseline': None if baseline is None else _items_from(baseline, self.key),
        }
        self._last_result = None
        return self.result

    def revoke(self, source):
        """Remove only fields contributed by ``source``.

        Other submissions are retained as-is; this method does not replay or
        re-execute any branch.
        """

        source = str(source)
        self._branch_submissions.pop(source, None)
        self._last_result = None
        return self.result

    def _ordered_sources(self):
        result = list(self._branch_order)
        for source in self._branch_submissions:
            if source not in result:
                result.append(source)
        return result

    def _branch_items(self, source):
        submission = self._branch_submissions.get(source)
        if submission is None:
            return None, None
        baseline = submission['baseline']
        if baseline is None:
            baseline_order, baseline_items = self._base_order, self._base_items
        else:
            baseline_order, baseline_items = _index_items(baseline, self.key)
        items_order, items = _index_items(submission['items'], self.key)
        return (baseline_order, baseline_items), (items_order, items)

    def _item_order(self):
        order = list(self._base_order)
        for source in self._ordered_sources():
            branch = self._branch_items(source)
            if branch[1] is None:
                continue
            for item_id in branch[1][0]:
                if item_id not in order:
                    order.append(item_id)
        return order

    def _conflict_value(self, values):
        mode = self.conflict_mode
        if mode in (None, 'record', 'base', 'error'):
            return values[0][1]
        if mode == 'first':
            return values[0][1]
        if mode == 'last':
            return values[-1][1]
        if mode == 'null':
            return None
        raise ValueError(f'Unknown business merge conflict mode: {mode!r}')

    def _build_result(self):
        conflicts = []
        result_items = []

        for item_id in self._item_order():
            base_item = deepcopy(self._base_items.get(item_id, {}))
            submitted_fields = {}

            for source in self._ordered_sources():
                branch = self._branch_items(source)
                if branch[1] is None:
                    continue
                baseline = branch[0][1].get(item_id, {}) if branch[0] is not None else {}
                branch_items = branch[1][1]
                if item_id not in branch_items:
                    continue
                item = branch_items[item_id]
                for field, value in item.items():
                    if field == self.key or field in _ITEM_METADATA:
                        continue
                    if field in baseline and _values_equal(value, baseline[field]):
                        continue
                    submitted_fields.setdefault(field, []).append((source, deepcopy(value)))

            source_map = {}
            for field in base_item:
                if field == self.key or field in _ITEM_METADATA:
                    continue
                source_map[field] = [self.base_source]

            for field, values in submitted_fields.items():
                sources = [source for source, _ in values]
                distinct_values = []
                for value in (value for _, value in values):
                    if not any(_values_equal(value, seen) for seen in distinct_values):
                        distinct_values.append(value)

                if len(distinct_values) == 1:
                    base_item[field] = deepcopy(values[0][1])
                    source_map[field] = sources
                    continue

                conflict = MergeConflict(
                    item_id=item_id,
                    field=field,
                    base=base_item.get(field),
                    submissions=tuple(values),
                )
                conflicts.append(conflict)

                if self.conflict_mode in ('last', 'null'):
                    base_item[field] = deepcopy(self._conflict_value(values))
                elif field not in base_item:
                    base_item[field] = deepcopy(self._conflict_value(values))
                source_map[field] = sources

            base_item[self.key] = deepcopy(item_id)
            if self.include_sources:
                base_item[self.sources_key] = source_map
            result_items.append(base_item)

        if self.conflict_mode == 'error' and conflicts:
            raise MergeConflictError([conflict.as_dict() for conflict in conflicts])

        return result_items, conflicts

    def _format_items(self, items):
        if self._mapping_output:
            return {deepcopy(item[self.key]): item for item in items}
        return items

    @property
    def result(self):
        """The merged collection, with per-field provenance when enabled."""

        if self._last_result is None:
            self._last_result, self._last_conflicts = self._build_result()
        return deepcopy(self._format_items(self._last_result))

    @property
    def conflicts(self):
        """Conflicts discovered in the current result."""

        if self._last_result is None:
            self.result
        return [conflict.as_dict() for conflict in self._last_conflicts]

    @property
    def provenance(self):
        """Per-business-item, per-field source information."""

        if self._last_result is None:
            self.result
        return {
            item[self.key]: deepcopy(item.get(self.sources_key, {}))
            for item in self._last_result
        }

    def as_dict(self):
        """Return JSON-compatible state suitable for task internal data."""

        return {
            'key': self.key,
            'sources_key': self.sources_key,
            'base_source': self.base_source,
            'conflict_mode': self.conflict_mode,
            'include_sources': self.include_sources,
            'mapping_output': self._mapping_output,
            'branch_order': list(self._branch_order),
            'base': self.base,
            'submissions': self.submissions,
        }

    @classmethod
    def from_dict(cls, dct):
        state = cls(
            dct.get('base'),
            key=dct.get('key', DEFAULT_BUSINESS_KEY),
            source_order=dct.get('branch_order'),
            sources_key=dct.get('sources_key', DEFAULT_SOURCES_KEY),
            base_source=dct.get('base_source', DEFAULT_BASE_SOURCE),
            conflict_mode=dct.get('conflict_mode', 'record'),
            include_sources=dct.get('include_sources', True),
        )
        for source, submission in dct.get('submissions', {}).items():
            state._branch_submissions[source] = deepcopy(submission)
        if 'mapping_output' in dct:
            state._mapping_output = dct['mapping_output']
        return state


class BusinessIdMerge:
    """Convenience facade for a stateless business-ID merge."""

    def __init__(self, key=DEFAULT_BUSINESS_KEY, **options):
        key = (
            options.pop('business_key', None)
            or options.pop('businessKey', None)
            or options.pop('business_id', None)
            or options.pop('businessId', None)
            or key
        )
        if 'sources' in options and 'sources_key' not in options:
            options['sources_key'] = options.pop('sources')
        if 'baseSource' in options and 'base_source' not in options:
            options['base_source'] = options.pop('baseSource')
        if 'sourcesKey' in options and 'sources_key' not in options:
            options['sources_key'] = options.pop('sourcesKey')
        if 'conflictMode' in options and 'conflict_mode' not in options:
            options['conflict_mode'] = options.pop('conflictMode')
        self.key = key
        self.options = options

    def state(self, base=None, *, source_order=None):
        return BusinessMergeState(base, key=self.key, source_order=source_order, **self.options)

    def merge(self, base, submissions, *, source_order=None):
        if isinstance(submissions, dict):
            submissions = list(submissions.items())
        state = self.state(base, source_order=source_order)
        for source, collection in submissions:
            state.submit(source, collection)
        return state.result


BusinessMerge = BusinessIdMerge
BusinessKeyMerge = BusinessIdMerge
BusinessIdMergeStrategy = BusinessIdMerge
BusinessMergeStrategy = BusinessIdMerge
BusinessKeyMergeStrategy = BusinessIdMerge


def merge_business_items(base, submissions, *, key=DEFAULT_BUSINESS_KEY, source_order=None, **options):
    """Merge collections from ``(source, collection)`` pairs and return a list."""

    return BusinessIdMerge(key, **options).merge(base, submissions, source_order=source_order)


merge_by_business_id = merge_business_items
merge_business_id_items = merge_business_items


def merge_business_data(base, submissions, *, key=DEFAULT_BUSINESS_KEY, source_order=None, **options):
    """Merge a named collection inside task-data dictionaries.

    ``submissions`` is an iterable of ``(source, data)`` pairs.  The collection
    name is read from the ``collection`` option (``data`` is also accepted).
    """

    collection = options.pop('collection', None) or options.pop('data', None)
    if collection is None:
        raise ValueError('A collection name is required for merge_business_data')
    items = merge_business_items(
        (base or {}).get(collection),
        [(source, (data or {}).get(collection)) for source, data in submissions],
        key=key,
        source_order=source_order,
        **options,
    )
    result = deepcopy(base or {})
    result[collection] = items
    return result

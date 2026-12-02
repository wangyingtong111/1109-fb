import itertools

from wtforms.utils import unset_value

from .. import widgets
from .core import Field
from .core import UnboundField

__all__ = ("FieldList",)

_DELETE_FIELD_NAMES = ("_delete", "delete", "deleted", "_deleted", "remove", "_remove")


def _pop_alias(options, *names, default=None):
    for name in names:
        if name in options:
            return options.pop(name)
    return default


class _EntryFormData:
    """Map a submitted entry's field-name index onto its compact index."""

    def __init__(self, formdata, old_name, new_name, separator="-"):
        self._formdata = formdata
        self._old_name = old_name
        self._new_name = new_name
        self._separator = separator

    def _to_original(self, key):
        if key == self._new_name or key.startswith(
            f"{self._new_name}{self._separator}"
        ):
            return self._old_name + key[len(self._new_name) :]
        return key

    def _from_original(self, key):
        if key == self._old_name or key.startswith(
            f"{self._old_name}{self._separator}"
        ):
            return self._new_name + key[len(self._old_name) :]
        return None

    def __contains__(self, key):
        return self._to_original(key) in self._formdata

    def __getitem__(self, key):
        return self._formdata[self._to_original(key)]

    def getlist(self, key):
        return self._formdata.getlist(self._to_original(key))

    def __iter__(self):
        for key in self._formdata:
            mapped = self._from_original(key)
            if mapped is not None:
                yield mapped

    def __len__(self):
        return sum(1 for _ in self)

    def keys(self):
        return iter(self)

    def values(self):
        for key in self:
            yield self[key]

    def items(self):
        for key in self:
            yield key, self[key]


class FieldList(Field):
    """
    Encapsulate an ordered list of multiple instances of the same field type,
    keeping data as a list.

    >>> authors = FieldList(StringField('Name', [validators.DataRequired()]))

    :param unbound_field:
        A partially-instantiated field definition, just like that would be
        defined on a form directly.
    :param min_entries:
        if provided, always have at least this many entries on the field,
        creating blank ones if the provided input does not specify a sufficient
        amount.
    :param max_entries:
        accept no more than this many entries as input, even if more exist in
        formdata.
    :param separator:
        A string which will be suffixed to this field's name to create the
        prefix to enclosed list entries. The default is fine for most uses.
    :param id_field:
        The name of the stable identifier field inside a submitted
        :class:`~wtforms.fields.FormField` entry. Used by :meth:`merge`.
        Defaults to ``"id"`` when merging.
    :param delete_field:
        The name of the action field which explicitly deletes an entry when
        merging. The action may be any of ``delete``, ``_delete``,
        ``deleted``, ``_deleted``, ``remove`` or ``_remove`` when omitted.
    :param merge:
        If ``True``, :meth:`process` uses :meth:`merge` by default instead of
        replacing the whole collection by submitted position.
    """

    widget = widgets.ListWidget()

    def __init__(
        self,
        unbound_field,
        label=None,
        validators=None,
        min_entries=0,
        max_entries=None,
        separator="-",
        default=(),
        id_field=None,
        delete_field=None,
        merge=False,
        **kwargs,
    ):
        merge_alias = _pop_alias(
            kwargs, "merge_entries", "merge_on_process", "incremental"
        )
        if merge_alias is not None:
            merge = merge_alias
        id_field = _pop_alias(
            kwargs,
            "merge_by",
            "merge_by_id",
            "identifier",
            "identifier_field",
            "id_name",
            "id_attr",
            "id_attribute",
            "key",
            "key_field",
            "stable_id_field",
            default=id_field,
        )
        delete_field = _pop_alias(
            kwargs,
            "delete_action",
            "delete_name",
            "delete_marker",
            default=delete_field,
        )
        super().__init__(label, validators, default=default, **kwargs)
        if self.filters:
            raise TypeError(
                "FieldList does not accept any filters. Instead, define"
                " them on the enclosed field."
            )
        assert isinstance(unbound_field, UnboundField), (
            "Field must be unbound, not a field class"
        )
        self.unbound_field = unbound_field
        self.min_entries = min_entries
        self.max_entries = max_entries
        self.last_index = -1
        self._separator = separator
        self._field_separator = unbound_field.kwargs.get("separator", "-")
        self.id_field = id_field
        self.delete_field = delete_field
        self._merge_on_process = merge
        self.submitted_rows = []
        self.submitted_positions = []
        self.merge_errors = {}
        self.conflicts = []
        self.deleted_ids = []

    def process(
        self,
        formdata,
        data=unset_value,
        extra_filters=None,
        merge=False,
        id_field=None,
        delete_field=None,
        **kwargs,
    ):
        if extra_filters:
            raise TypeError(
                "FieldList does not accept any filters. Instead, define"
                " them on the enclosed field."
            )

        merge_by = kwargs.pop("merge_by", None)
        if merge_by is not None:
            id_field = merge_by
            merge = True
        if kwargs.pop("merge_entries", False):
            merge = True
        if kwargs.pop("incremental", False):
            merge = True
        if "identifier" in kwargs:
            id_field = kwargs.pop("identifier")
            merge = True
        if "delete_marker" in kwargs:
            delete_field = kwargs.pop("delete_marker")
            merge = True
        if kwargs:
            name = next(iter(kwargs))
            raise TypeError(f"process() got an unexpected keyword argument {name!r}")

        if merge or self._merge_on_process:
            return self.merge(
                formdata,
                data=data,
                id_field=id_field,
                delete_field=delete_field,
            )

        self.last_index = -1
        self.entries = []
        if data is unset_value or not data:
            try:
                data = self.default()
            except TypeError:
                data = self.default

        self.object_data = data

        if formdata:
            indices = sorted(set(self._extract_indices(self.name, formdata)))
            if self.max_entries:
                indices = indices[: self.max_entries]

            data_list = list(data) if data else []
            for index in indices:
                if index < len(data_list):
                    obj_data = data_list[index]
                else:
                    obj_data = unset_value
                self._add_entry(formdata, obj_data, index=index)

            self._compact_indices()
        else:
            for obj_data in data:
                self._add_entry(formdata, obj_data)

        while len(self.entries) < self.min_entries:
            self._add_entry(formdata)

    def merge(
        self,
        formdata,
        data=unset_value,
        extra_filters=None,
        id_field=None,
        delete_field=None,
        **kwargs,
    ):
        """Merge submitted entries into the existing collection by stable id.

        Unlike :meth:`process`, which replaces the collection by submitted
        position, this keeps the existing order and merges each submitted row
        into the entry with the same stable identifier. Only fields present in
        the submission are edited. Rows which are not submitted remain
        untouched, and an entry is removed only when its delete action is
        present.

        Entries still get compact field names (``a-0``, ``a-1``, ...). The
        original submitted index is stored on each entry as
        :attr:`~FieldList.submitted_index` so validation responses can point
        at the row the client sent.

        :param formdata: Submitted form data.
        :param data: Existing entries to merge into. Defaults to the field
            default if omitted.
        :param id_field: Stable identifier field name. Falls back to the value
            given to the field constructor, then ``"id"``. May be a callable
            which takes an existing object and returns its identifier.
        :param delete_field: Name of the delete action field. When omitted,
            common action names such as ``delete`` and ``_delete`` are
            recognized.
        :return: This field, for chaining.
        """
        if extra_filters:
            raise TypeError(
                "FieldList does not accept any filters. Instead, define"
                " them on the enclosed field."
            )

        if "obj" in kwargs:
            if data is not unset_value:
                raise TypeError("merge() got multiple values for argument 'data'")
            data = kwargs.pop("obj")
        id_field = _pop_alias(
            kwargs,
            "identifier",
            "merge_by",
            "merge_by_id",
            "identifier_field",
            "id_name",
            "id_attr",
            "id_attribute",
            "key",
            "key_field",
            "stable_id_field",
            default=id_field,
        )
        delete_field = _pop_alias(
            kwargs,
            "delete",
            "delete_marker",
            "delete_name",
            "delete_action",
            default=delete_field,
        )
        if kwargs:
            name = next(iter(kwargs))
            raise TypeError(f"merge() got an unexpected keyword argument {name!r}")

        self.id_field = id_field or self.id_field
        self.delete_field = delete_field or self.delete_field
        self.last_index = -1
        self.entries = []
        self.submitted_rows = []
        self.submitted_positions = []
        self.merge_errors = {}
        self.conflicts = []
        self.deleted_ids = []

        if data is unset_value:
            data = getattr(self, "object_data", unset_value)
        if data is unset_value or not data:
            try:
                data = self.default()
            except TypeError:
                data = self.default

        self.object_data = data
        data_list = list(data) if data else []
        identifier = self._resolve_id_field(self.id_field)

        rows = []
        if formdata:
            indices = sorted(set(self._extract_indices(self.name, formdata)))
            if self.max_entries:
                indices = indices[: self.max_entries]
            rows = [
                self._read_merge_row(formdata, index, identifier, delete_field)
                for index in indices
            ]
        self.submitted_rows = rows
        self.submitted_positions = [row["index"] for row in rows]

        existing = []
        for obj in data_list:
            stable_id = self._object_id(obj, identifier)
            item = {
                "object": obj,
                "stable_id": stable_id,
            }
            existing.append(item)

        rows_by_id = {}
        for row in rows:
            key = self._id_key(row["stable_id"])
            if key is not None:
                rows_by_id.setdefault(key, []).append(row)

        conflicts = {}
        for key, duplicate_rows in rows_by_id.items():
            if len(duplicate_rows) > 1:
                for row in duplicate_rows:
                    message = "Duplicate detail id."
                    row["conflict"] = True
                    row["errors"].append(message)
                    conflicts[row["index"]] = [message]

        self.conflicts = sorted(conflicts)
        self.merge_errors.update(conflicts)

        final_items = []
        consumed_rows = set()
        for item in existing:
            key = self._id_key(item["stable_id"])
            matched = rows_by_id.get(key) if key is not None else None
            if not matched:
                final_items.append((item["object"], None, item["stable_id"]))
                continue

            row = matched[0]
            consumed_rows.add(id(row))
            if row["conflict"]:
                final_items.append((item["object"], None, item["stable_id"]))
            elif row["delete"]:
                self.deleted_ids.append(item["stable_id"])
            else:
                final_items.append((item["object"], row, item["stable_id"]))

        for row in rows:
            if id(row) in consumed_rows or row["conflict"]:
                continue
            if row["delete"]:
                if row["stable_id"] is None:
                    message = "A delete action requires a detail id."
                    row["errors"].append(message)
                    self.merge_errors[row["index"]] = [message]
                continue
            if row["has_payload"]:
                final_items.append((unset_value, row, row["stable_id"]))

        for position, (obj_data, row, stable_id) in enumerate(final_items):
            mapped_formdata = None
            if row is not None:
                old_name = f"{self.name}{self._separator}{row['index']}"
                new_name = f"{self.name}{self._separator}{position}"
                mapped_formdata = _EntryFormData(
                    formdata, old_name, new_name, self._field_separator
                )
            entry = self._add_entry(mapped_formdata, obj_data, index=position)
            entry.stable_id = stable_id
            entry.detail_id = stable_id
            entry.identifier = stable_id
            entry.merge_id = stable_id
            entry.detail_number = stable_id
            entry.submitted_index = row["index"] if row is not None else None
            entry.source_index = entry.submitted_index
            entry.original_index = entry.submitted_index
            entry.source_position = entry.submitted_index
            entry.merge_errors = row["errors"] if row is not None else []
            if (
                row is not None
                and obj_data is not unset_value
                and not callable(identifier)
                and hasattr(entry, "form")
                and identifier in entry.form._fields
            ):
                entry.form._fields[identifier].data = stable_id
            if row is not None:
                row["entry"] = entry

        while len(self.entries) < self.min_entries:
            self._add_entry()

        self._compact_indices()
        return self

    def merge_formdata(self, formdata, data=unset_value, **kwargs):
        """Alias for :meth:`merge`."""
        return self.merge(formdata, data=data, **kwargs)

    def merge_entries(self, formdata, data=unset_value, **kwargs):
        """Alias for :meth:`merge`."""
        return self.merge(formdata, data=data, **kwargs)

    def merge_entry(self, formdata, data=unset_value, **kwargs):
        """Alias for :meth:`merge`."""
        return self.merge(formdata, data=data, **kwargs)

    def merge_by_id(self, formdata, data=unset_value, **kwargs):
        """Alias for :meth:`merge`."""
        return self.merge(formdata, data=data, **kwargs)

    @property
    def source_errors(self):
        """Errors keyed by the original submitted entry index."""
        return self.merge_errors

    @property
    def submitted_errors(self):
        """Errors keyed by the original submitted entry index."""
        return self.merge_errors

    @property
    def conflict_positions(self):
        """Original submitted indices which contained a conflicting id."""
        return self.conflicts

    @property
    def submitted_entries(self):
        """Entries which were matched to submitted rows."""
        return [row["entry"] for row in self.submitted_rows if row["entry"] is not None]

    def _resolve_id_field(self, id_field):
        if callable(id_field):
            return id_field
        return id_field or "id"

    @staticmethod
    def _object_id(obj, identifier):
        if obj is unset_value or obj is None:
            return None
        if callable(identifier):
            return identifier(obj)
        if isinstance(obj, dict):
            return obj.get(identifier)
        return getattr(obj, identifier, None)

    @staticmethod
    def _id_key(value):
        if value is None or value == "":
            return None
        return str(value)

    def _submitted_field_name(self, field_name):
        """Resolve the form attribute name to the submitted HTML field name."""
        if field_name is None or callable(field_name):
            return field_name
        if not self.unbound_field.args:
            return field_name
        form_class = self.unbound_field.args[0]
        if not isinstance(form_class, type):
            return field_name
        unbound = getattr(form_class, field_name, None)
        if hasattr(unbound, "_formfield"):
            return unbound.name or field_name
        return field_name

    def _read_merge_row(self, formdata, index, identifier, delete_field):
        entry_name = f"{self.name}{self._separator}{index}"
        field_prefix = f"{entry_name}{self._field_separator}"
        row = {
            "index": index,
            "submitted_index": index,
            "source_index": index,
            "position": index,
            "stable_id": None,
            "delete": False,
            "has_payload": False,
            "conflict": False,
            "errors": [],
            "entry": None,
        }

        if not callable(identifier):
            id_name = self._submitted_field_name(identifier)
            id_key = f"{field_prefix}{id_name}"
            if id_key in formdata:
                values = formdata.getlist(id_key)
                if values and values[0] not in (None, ""):
                    row["stable_id"] = values[0]

        delete_names = (
            (delete_field,) if delete_field is not None else _DELETE_FIELD_NAMES
        )
        for name in delete_names:
            submitted_name = self._submitted_field_name(name)
            if f"{field_prefix}{submitted_name}" in formdata:
                row["delete"] = True
                break

        id_key = (
            f"{field_prefix}{self._submitted_field_name(identifier)}"
            if not callable(identifier)
            else None
        )
        delete_keys = {
            f"{field_prefix}{self._submitted_field_name(name)}"
            for name in delete_names
        }
        for key in formdata:
            if not key.startswith(field_prefix) or key == id_key:
                continue
            if key in delete_keys:
                continue
            values = formdata.getlist(key)
            if values and any(value not in (None, "") for value in values):
                row["has_payload"] = True
                break

        return row
    def _extract_indices(self, prefix, formdata):
        """
        Yield indices of any keys with given prefix.

        formdata must be an object which will produce keys when iterated.  For
        example, if field 'foo' contains keys 'foo-0-bar', 'foo-1-baz', then
        the numbers 0 and 1 will be yielded, but not necessarily in order.
        """
        offset = len(prefix) + 1
        for k in formdata:
            if k.startswith(prefix):
                k = k[offset:].split(self._field_separator, 1)[0]
                if k.isdigit():
                    yield int(k)

    def post_process(self, formdata=None):
        for entry in self.entries:
            entry.post_process(formdata)

    def validate(self, form, extra_validators=()):
        """
        Validate this FieldList.

        Note that FieldList validation differs from normal field validation in
        that FieldList validates all its enclosed fields first before running any
        of its own validators.
        """
        self.errors = []

        # Run validators on all entries within
        for subfield in self.entries:
            subfield.validate(form)
            self.errors.append(subfield.errors)

        if not any(x for x in self.errors):
            self.errors = []

        chain = itertools.chain(self.validators, extra_validators)
        self._run_validation_chain(form, chain)

        return len(self.errors) == 0

    def populate_obj(self, obj, name):
        values = getattr(obj, name, None)
        try:
            ivalues = iter(values)
        except TypeError:
            ivalues = iter([])

        candidates = itertools.chain(ivalues, itertools.repeat(None))
        _fake = type("_fake", (object,), {})
        output = []
        for field, fallback in zip(self.entries, candidates, strict=False):
            fake_obj = _fake()
            bound = field.object_data
            if bound is unset_value or bound is None or isinstance(bound, dict):
                fake_obj.data = fallback
            else:
                fake_obj.data = bound
            field.populate_obj(fake_obj, "data")
            output.append(fake_obj.data)

        setattr(obj, name, output)

    def _add_entry(self, formdata=None, data=unset_value, index=None):
        assert not self.max_entries or len(self.entries) < self.max_entries, (
            "You cannot have more than max_entries entries in this FieldList"
        )
        if index is None:
            index = self.last_index + 1
        self.last_index = index
        name = f"{self.name}{self._separator}{index}"
        id = f"{self.id}{self._separator}{index}"
        options = dict(
            name=name,
            id=id,
            _meta=self.meta,
            translations=self._translations,
        )
        field = self.meta.bind_field(self._form, self.unbound_field, options)
        field.index = index
        field.short_name = str(index)
        field.process(formdata, data)
        self.entries.append(field)
        return field

    def _compact_indices(self):
        """Renumber all entries so indices form a consecutive ``[0..N-1]``."""
        for new_index, entry in enumerate(self.entries):
            self._rename_entry(entry, new_index)
        self.last_index = len(self.entries) - 1

    def _rename_entry(self, entry, new_index):
        """Rename ``entry`` to ``new_index`` and propagate to its descendants."""
        old_name = entry.name
        old_id = entry.id
        new_name = f"{self.name}{self._separator}{new_index}"
        new_id = f"{self.id}{self._separator}{new_index}"

        if old_name == new_name and old_id == new_id and entry.index == new_index:
            return

        entry.index = new_index
        entry.name = new_name
        entry.short_name = str(new_index)
        entry.id = new_id
        self._sync_label(entry, old_id)

        for descendant in self._iter_descendants(entry):
            if descendant.name and descendant.name.startswith(old_name):
                descendant.name = new_name + descendant.name[len(old_name) :]
            if descendant.id and descendant.id.startswith(old_id):
                old_descendant_id = descendant.id
                descendant.id = new_id + descendant.id[len(old_id) :]
                self._sync_label(descendant, old_descendant_id)

    @staticmethod
    def _sync_label(field, old_id):
        label = getattr(field, "label", None)
        if label is not None and label.field_id == old_id:
            label.field_id = field.id

    def _iter_descendants(self, field):
        """Yield all fields below ``field`` recursively (form sub-fields and
        FieldList entries)."""
        if hasattr(field, "form") and hasattr(field.form, "_fields"):
            for subfield in field.form._fields.values():
                yield subfield
                yield from self._iter_descendants(subfield)
        if hasattr(field, "entries"):
            for subfield in field.entries:
                yield subfield
                yield from self._iter_descendants(subfield)

    def append_entry(self, data=unset_value):
        """
        Create a new entry with optional default data.

        Entries added in this way will *not* receive formdata however, and can
        only receive object data.
        """
        field = self._add_entry(data=data)
        field.post_process()
        return field

    def insert_entry(self, index, data=unset_value):
        """
        Create a new entry with optional default data and insert it at the
        given position in :attr:`entries`.

        After insertion, all entries are renumbered so indices form a
        consecutive ``[0..N-1]`` range. ``index`` follows :meth:`list.insert`
        semantics (negative or out-of-range values are clamped). Like
        :meth:`append_entry`, the new entry only receives object data, not
        formdata.
        """
        field = self._add_entry(data=data)
        self.entries.insert(index, self.entries.pop())
        self._compact_indices()
        field.post_process()
        return field

    def pop_entry(self, index=-1):
        """Remove the entry at ``index`` from :attr:`entries` and return it.

        After removal, remaining entries are renumbered so indices form a
        consecutive ``[0..N-1]`` range.
        """
        entry = self.entries.pop(index)
        self._compact_indices()
        return entry

    def __iter__(self):
        return iter(self.entries)

    def __len__(self):
        return len(self.entries)

    def __getitem__(self, index):
        return self.entries[index]

    @property
    def data(self):
        return [f.data for f in self.entries]

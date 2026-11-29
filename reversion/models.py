from collections import defaultdict
from functools import lru_cache
from itertools import chain, groupby
import logging

from django.apps import apps
from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core import serializers
from django.core.exceptions import ObjectDoesNotExist
from django.core.serializers.base import DeserializationError
from django.db import IntegrityError, connections, models, router, transaction
from django.db.models.deletion import Collector
from django.db.models.functions import Cast
from django.utils.encoding import force_str
from django.utils.functional import cached_property
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from reversion.errors import RevertError
from reversion.revisions import (_follow_relations_recursive, _get_content_type,
                                 _get_options)


logger = logging.getLogger(__name__)


_MISSING = object()


@lru_cache(maxsize=None)
def _get_migration_field_aliases(model):
    """
    Returns the historical names that have been renamed to the current fields
    of ``model``.

    Migrations are the only place that records the link between an old field
    name and its current name. This lookup is deliberately best-effort: a
    project may not have migrations on disk, and that should not prevent a
    historical version from being read.
    """
    app_label = model._meta.app_label
    model_name = model._meta.model_name
    aliases = defaultdict(set)
    try:
        from django.db.migrations.loader import MigrationLoader
        from django.db.migrations.operations.fields import RenameField

        loader = MigrationLoader(None, ignore_no_migrations=True)
        for node_key, migration in loader.graph.nodes.items():
            if node_key[0] != app_label:
                continue
            for operation in migration.operations:
                if (
                    isinstance(operation, RenameField) and
                    operation.model_name_lower == model_name
                ):
                    aliases[operation.old_name].add(operation.new_name)
    except Exception:
        return {}
    return {
        old_name: tuple(new_names)
        for old_name, new_names in aliases.items()
    }


class VersionFieldDict(dict):
    """
    A field mapping that retains the names and provenance of stored fields.

    Dictionary keys are the current field aliases used by ``field_dict``, so
    existing callers continue to see the same shape. Historical serialized
    names are available as aliases, and ``source_for()`` identifies the model
    that contributed a field (which is relevant for multi-table inheritance).
    """

    def __init__(self, *args, **kwargs):
        self._aliases = {}
        self._sources = {}
        super().__init__()
        if args or kwargs:
            self.update(*args, **kwargs)

    def _canonical_key(self, key):
        if dict.__contains__(self, key):
            return key
        return self._aliases.get(key, _MISSING)

    def _set(self, key, value, aliases=(), source=None):
        dict.__setitem__(self, key, value)
        for alias in set(aliases) | {key}:
            if alias is not None and alias != key:
                self._aliases[alias] = key
        if source is not None:
            self._sources[key] = source

    def __getitem__(self, key):
        canonical_key = self._canonical_key(key)
        if canonical_key is _MISSING:
            raise KeyError(key)
        return dict.__getitem__(self, canonical_key)

    def __contains__(self, key):
        return self._canonical_key(key) is not _MISSING

    def get(self, key, default=None):
        canonical_key = self._canonical_key(key)
        if canonical_key is _MISSING:
            return default
        return dict.__getitem__(self, canonical_key)

    def update(self, other=(), **kwargs):
        if isinstance(other, VersionFieldDict):
            for key, value in other.items():
                self._set(
                    key,
                    value,
                    aliases=other.aliases_for(key),
                    source=other.source_for(key),
                )
        else:
            for key, value in dict(other, **kwargs).items():
                self._set(key, value)

    def copy(self):
        field_dict = type(self)()
        field_dict.update(self)
        return field_dict

    @property
    def aliases(self):
        return dict(self._aliases)

    @property
    def sources(self):
        sources = dict(self._sources)
        for alias, canonical_key in self._aliases.items():
            if canonical_key in self._sources:
                sources.setdefault(alias, self._sources[canonical_key])
        return sources

    @property
    def field_sources(self):
        return self.sources

    def aliases_for(self, key):
        canonical_key = self._canonical_key(key)
        if canonical_key is _MISSING:
            return frozenset()
        return frozenset(
            alias
            for alias, alias_key in self._aliases.items()
            if alias_key == canonical_key
        ) | {canonical_key}

    def source_for(self, key, default=None):
        canonical_key = self._canonical_key(key)
        if canonical_key is _MISSING:
            return default
        return self._sources.get(canonical_key, default)


def _safe_revert(versions):
    unreverted_versions = []
    for version in versions:
        try:
            with transaction.atomic(using=version.db):
                version.revert()
        except (IntegrityError, ObjectDoesNotExist):
            logger.warning(f'Could not revert to {version}', exc_info=True)
            unreverted_versions.append(version)
    if len(unreverted_versions) == len(versions):
        raise RevertError(gettext("Could not save %(object_repr)s version - missing dependency.") % {
            "object_repr": unreverted_versions[0],
        })
    if unreverted_versions:
        _safe_revert(unreverted_versions)


class Revision(models.Model):

    """A group of related serialized versions."""

    date_created = models.DateTimeField(
        db_index=True,
        verbose_name=_("date created"),
        help_text="The date and time this revision was created.",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
        verbose_name=_("user"),
        help_text="The user who created this revision.",
    )

    comment = models.TextField(
        blank=True,
        verbose_name=_("comment"),
        help_text="A text comment on this revision.",
    )

    def get_comment(self):
        try:
            LogEntry = apps.get_model('admin.LogEntry')
            return LogEntry(change_message=self.comment).get_change_message()
        except LookupError:
            return self.comment

    def revert(self, delete=False):
        # Group the models by the database of the serialized model.
        versions_by_db = defaultdict(list)
        for version in self.version_set.iterator():
            versions_by_db[version.db].append(version)
        # For each db, perform a separate atomic revert.
        for version_db, versions in versions_by_db.items():
            with transaction.atomic(using=version_db):
                # Optionally delete objects no longer in the current revision.
                if delete:
                    # Get a set of all objects in this revision.
                    old_revision = set()
                    for version in versions:
                        model = version._model
                        try:
                            # Load the model instance from the same DB as it was saved under.
                            id_field = _get_options(model).object_id_field
                            old_revision.add(
                                model._default_manager.using(version.db).get(**{id_field: version.object_id})
                            )
                        except model.DoesNotExist:
                            pass
                    # Calculate the set of all objects that are in the revision now.
                    current_revision = chain.from_iterable(
                        _follow_relations_recursive(obj)
                        for obj in old_revision
                    )
                    # Delete objects that are no longer in the current revision.
                    collector = Collector(using=version_db)
                    new_objs = [item for item in current_revision
                                if item not in old_revision]
                    for model, group in groupby(new_objs, type):
                        collector.collect(list(group))
                    collector.delete()
                # Attempt to revert all revisions.
                _safe_revert(versions)

    def __str__(self):
        return ", ".join(force_str(version) for version in self.version_set.all())

    class Meta:
        verbose_name = _('revision')
        verbose_name_plural = _('revisions')
        app_label = "reversion"
        ordering = ("-pk",)


class VersionQuerySet(models.QuerySet):

    def get_for_model(self, model, model_db=None):
        model_db = model_db or router.db_for_write(model)
        content_type = _get_content_type(model, self.db)
        return self.filter(
            content_type=content_type,
            db=model_db,
        )

    def get_for_object_reference(self, model, object_id, model_db=None):
        return self.get_for_model(model, model_db=model_db).filter(
            object_id=object_id,
        )

    def get_for_object(self, obj, model_db=None):
        opts = _get_options(obj.__class__)
        return self.get_for_object_reference(
            obj.__class__, getattr(obj, opts.object_id_field), model_db=model_db
        )

    def get_deleted(self, model, model_db=None):
        model_db = model_db or router.db_for_write(model)
        connection = connections[self.db]
        object_id_field_name = _get_options(model).object_id_field
        if self.db == model_db and connection.vendor in ("sqlite", "postgresql", "oracle"):
            object_id_cast_target = model._meta.get_field(object_id_field_name)
            casted_object_id = Cast(models.OuterRef("object_id"), object_id_cast_target)
            model_qs = (
                model._default_manager
                .using(model_db)
                .filter(**{object_id_field_name: casted_object_id})
            )
            # DISTINCT ON works only for Postgres DB
            if connection.vendor == "postgresql":
                subquery = (
                    self.get_for_model(model, model_db=model_db)
                    .filter(~models.Exists(model_qs))
                    .order_by("object_id", "-pk")
                    .distinct("object_id")
                    .values("pk")
                )
            else:
                subquery = (
                    self.get_for_model(model, model_db=model_db)
                    .annotate(pk_not_exists=~models.Exists(model_qs))
                    .filter(pk_not_exists=True)
                    .values("object_id")
                    .annotate(latest_pk=models.Max("pk"))
                    .values("latest_pk")
                )
        else:
            # We have to use a slow subquery.
            subquery = self.get_for_model(model, model_db=model_db).exclude(
                object_id__in=list(
                    model._default_manager.using(model_db).values_list(
                        object_id_field_name, flat=True
                    ).order_by().iterator()
                ),
            ).values_list("object_id").annotate(
                latest_pk=models.Max("pk")
            ).order_by().values_list("latest_pk", flat=True)
        # Perform the subquery.
        # Filter by model to reduce query execution time.
        return self.get_for_model(model, model_db=model_db).filter(pk__in=subquery)

    def get_unique(self):
        last_key = None
        for version in self.iterator():
            key = (version.object_id, version.content_type_id, version.db, version._local_field_dict)
            if last_key != key:
                yield version
            last_key = key


class Version(models.Model):

    """A saved version of a database model."""

    objects = VersionQuerySet.as_manager()

    revision = models.ForeignKey(
        Revision,
        on_delete=models.CASCADE,
        help_text="The revision that contains this version.",
    )

    object_id = models.CharField(
        max_length=191,
        help_text="Primary key of the model under version control.",
    )

    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        help_text="Content type of the model under version control.",
    )

    @property
    def _content_type(self):
        return ContentType.objects.db_manager(self._state.db).get_for_id(self.content_type_id)

    @property
    def _model(self):
        return self._content_type.model_class()

    # A link to the current instance, not the version stored in this Version!
    object = GenericForeignKey(
        ct_field="content_type",
        fk_field="object_id",
    )

    db = models.CharField(
        max_length=191,
        help_text="The database the model under version control is stored in.",
    )

    format = models.CharField(
        max_length=255,
        help_text="The serialization format used by this model.",
    )

    serialized_data = models.TextField(
        help_text="The serialized form of this version of the model.",
    )

    object_repr = models.TextField(
        help_text="A string representation of the object.",
    )

    @cached_property
    def _deserializer(self):
        data = self.serialized_data
        data = force_str(data.encode("utf8"))
        version_options = _get_options(self._model)
        return serializers.deserialize(
            self.format,
            data,
            ignorenonexistent=True,
            use_natural_foreign_keys=version_options.use_natural_foreign_keys,
        )

    @cached_property
    def _object_version(self):
        try:
            return list(self._deserializer)[0]
        except DeserializationError:
            raise RevertError(gettext("Could not load %(object_repr)s version - incompatible version data.") % {
                "object_repr": self.object_repr,
            })
        except serializers.SerializerDoesNotExist:
            raise RevertError(gettext("Could not load %(object_repr)s version - unknown serializer %(format)s.") % {
                "object_repr": self.object_repr,
                "format": self.format,
            })

    @cached_property
    def _serialized_fields(self):
        """
        The field names and values exactly as they appear in the snapshot.

        Python-based serializers expose their parsed stream, which lets us
        distinguish an omitted field from a field explicitly stored as null.
        """
        stream = getattr(self._deserializer, "stream", None)
        if isinstance(stream, (list, tuple)) and stream:
            serialized_object = stream[0]
            if isinstance(serialized_object, dict):
                fields = serialized_object.get("fields")
                if isinstance(fields, dict):
                    return fields
        if self.format == "xml":
            from xml.etree import ElementTree

            fields = {}
            try:
                root = ElementTree.fromstring(self.serialized_data)
            except ElementTree.ParseError:
                return fields
            object_node = root.find("object")
            if object_node is None:
                return fields
            for field_node in object_node.findall("field"):
                field_name = field_node.get("name")
                if field_name is None:
                    continue
                if field_node.get("null") == "true":
                    fields[field_name] = None
                else:
                    fields[field_name] = field_node.text
            return fields
        return {}

    @cached_property
    def _model_field_aliases(self):
        aliases = {}
        opts = self._model._meta
        for field in chain(opts.local_fields, opts.local_many_to_many):
            for alias in (field.name, field.attname, getattr(field, "column", None)):
                if alias:
                    aliases[alias] = field
        return aliases

    def _resolve_serialized_field(self, field_name, migration_aliases=None):
        field = self._model_field_aliases.get(field_name)
        if field is not None:
            return field
        migration_aliases = migration_aliases or _get_migration_field_aliases(self._model)
        pending_names = list(migration_aliases.get(field_name, ()))
        seen_names = {field_name}
        while pending_names:
            candidate_name = pending_names.pop()
            if candidate_name in seen_names:
                continue
            seen_names.add(candidate_name)
            field = self._model_field_aliases.get(candidate_name)
            if field is not None:
                return field
            pending_names.extend(migration_aliases.get(candidate_name, ()))
        return None

    def _get_serialized_value(self, field, serialized_name, serialized_value):
        if isinstance(field, models.ManyToManyField):
            if serialized_name == field.name:
                return (self._object_version.m2m_data or {}).get(field.name, serialized_value)
            return serialized_value
        if (
            serialized_name == field.name and
            field.attname in self._object_version.object.__dict__
        ):
            return self._object_version.object.__dict__[field.attname]
        return serialized_value

    def _add_serialized_field(
        self,
        field_dict,
        field,
        serialized_name,
        serialized_value,
        source_model,
    ):
        aliases = {
            serialized_name,
            field.name,
            field.attname,
            getattr(field, "column", None),
        }
        field_dict._set(
            field.attname,
            self._get_serialized_value(field, serialized_name, serialized_value),
            aliases=aliases,
            source=getattr(field, "model", source_model),
        )

    @cached_property
    def _local_field_dict(self):
        """
        A dictionary mapping field names to field values in this version
        of the model.

        Parent links of inherited multi-table models will not be followed.

        The projection only contains fields that were present in the
        serialized snapshot. In particular, reading it must not touch a
        missing field on the deserialized instance, because that would fetch
        the current database value or a newly-added model default.
        """
        version_options = _get_options(self._model)
        model = self._model
        serialized_fields = self._serialized_fields
        migration_aliases = _get_migration_field_aliases(model)
        resolved_fields = {
            name: self._resolve_serialized_field(name, migration_aliases)
            for name in serialized_fields
        }
        field_dict = VersionFieldDict()
        claimed_names = set()

        for field_name in version_options.fields:
            field = model._meta.get_field(field_name)
            serialized_name = next(
                (
                    name
                    for name, resolved_field in resolved_fields.items()
                    if resolved_field is field
                ),
                None,
            )
            if serialized_name is not None:
                self._add_serialized_field(
                    field_dict,
                    field,
                    serialized_name,
                    serialized_fields[serialized_name],
                    model,
                )
                claimed_names.add(serialized_name)
            elif field is model._meta.pk:
                # The primary key is stored at the top level of the serialized
                # object, rather than in its fields mapping.
                self._add_serialized_field(
                    field_dict,
                    field,
                    field.name,
                    self._object_version.object.__dict__.get(field.attname),
                    model,
                )

        # Keep historical fields that are no longer in the current
        # registration. Their presence is still meaningful when comparing
        # versions, and their stored value must not be replaced by a default.
        for serialized_name, serialized_value in serialized_fields.items():
            if serialized_name in claimed_names:
                continue
            field = resolved_fields[serialized_name]
            if field is not None:
                self._add_serialized_field(
                    field_dict,
                    field,
                    serialized_name,
                    serialized_value,
                    model,
                )
            else:
                field_dict._set(serialized_name, serialized_value)
        return field_dict

    @cached_property
    def field_dict(self):
        """
        A dictionary mapping field names to field values in this version
        of the model.

        This method will follow parent links, if present.
        """
        field_dict = self._local_field_dict.copy()
        # Add parent data.
        for parent_model, field in self._model._meta.concrete_model._meta.parents.items():
            content_type = _get_content_type(parent_model, self._state.db)
            parent_id = field_dict[field.attname]
            parent_version = self.revision.version_set.get(
                content_type=content_type,
                object_id=parent_id,
                db=self.db,
            )
            field_dict.update(parent_version.field_dict)
        return field_dict

    @property
    def field_dict_projection(self):
        """The stored-field projection used by comparison views."""
        return self.field_dict

    @property
    def stored_field_dict(self):
        """Alias for :attr:`field_dict_projection`."""
        return self.field_dict_projection

    @property
    def field_sources(self):
        return self.field_dict.field_sources

    def get_field_source(self, field_name, default=None):
        return self.field_dict.source_for(field_name, default)

    def revert(self):
        self._object_version.save(using=self.db)

    def __str__(self):
        return self.object_repr

    class Meta:
        verbose_name = _('version')
        verbose_name_plural = _('versions')
        app_label = 'reversion'
        unique_together = (
            ("db", "content_type", "object_id", "revision"),
        )
        indexes = (
            models.Index(
                fields=["content_type", "db"]
            ),
        )
        ordering = ("-pk",)


class _Str(models.Func):

    """Casts a value to the database's text type."""

    function = "CAST"
    template = "%(function)s(%(expressions)s as %(db_type)s)"

    def __init__(self, expression):
        super().__init__(expression, output_field=models.TextField())

    def as_sql(self, compiler, connection):
        self.extra["db_type"] = self.output_field.db_type(connection)
        return super().as_sql(compiler, connection)


def _safe_subquery(method, left_query, left_field_name, right_subquery, right_field_name):
    right_subquery = right_subquery.order_by().values_list(right_field_name, flat=True)
    left_field = left_query.model._meta.get_field(left_field_name)
    right_field = right_subquery.model._meta.get_field(right_field_name)
    # If the databases don't match, we have to do it in-memory.
    # If it's not a supported database, we also have to do it in-memory.
    if (
        left_query.db != right_subquery.db or not
        (
            left_field.get_internal_type() != right_field.get_internal_type() and
            connections[left_query.db].vendor in ("sqlite", "postgresql")
        )
    ):
        return getattr(left_query, method)(**{
            f"{left_field_name}__in": list(right_subquery.iterator()),
        })
    else:
        # If the left hand side is not a text field, we need to cast it.
        if not isinstance(left_field, (models.CharField, models.TextField)):
            left_field_name_str = f"{left_field_name}_str"
            left_query = left_query.annotate(**{
                left_field_name_str: _Str(left_field_name),
            })
            left_field_name = left_field_name_str
        # If the right hand side is not a text field, we need to cast it.
        if not isinstance(right_field, (models.CharField, models.TextField)):
            right_field_name_str = f"{right_field_name}_str"
            right_subquery = right_subquery.annotate(**{
                right_field_name_str: _Str(right_field_name),
            }).values_list(right_field_name_str, flat=True)
            right_field_name = right_field_name_str
        # Use Exists if running on the same DB, it is much much faster
        exist_annotation_name = f"{right_subquery.model._meta.db_table}_annotation_str"
        right_subquery = right_subquery.filter(**{right_field_name: models.OuterRef(left_field_name)})
        left_query = left_query.annotate(**{exist_annotation_name: models.Exists(right_subquery)})
        return getattr(left_query, method)(**{exist_annotation_name: True})

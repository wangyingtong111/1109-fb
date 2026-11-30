from django.db.models import Q


class BaseInstanceLoader:
    """
    Base abstract implementation of instance loader.
    """

    def __init__(self, resource, dataset=None):
        self.resource = resource
        self.dataset = dataset

    def get_instance(self, row):
        raise NotImplementedError

    def cache_instance(self, instance):
        """
        Make a successfully persisted instance available to subsequent rows in
        the same import.

        Loaders which do not cache instances (the default) ignore this.
        """
        return False

    def uncache_instance(self, instance):
        """
        Remove an instance which was staged by :meth:`cache_instance`, because
        the row which created it failed and was rolled back.

        Loaders which do not cache instances (the default) ignore this.
        """


class ModelInstanceLoader(BaseInstanceLoader):
    """
    Instance loader for Django model.

    Lookup for model instance by ``import_id_fields``.
    """

    def get_queryset(self):
        return self.resource.get_queryset()

    def get_instance(self, row):
        try:
            params = {}
            for key in self.resource.get_import_id_fields():
                field = self.resource.fields[key]
                params[field.attribute] = field.clean(row)
            if params:
                return self.get_queryset().get(**params)
            else:
                return None
        except self.resource._meta.model.DoesNotExist:
            return None


class CachedInstanceLoader(ModelInstanceLoader):
    """
    Loads all possible model instances in dataset avoid hitting database for
    every ``get_instance`` call.

    The cache holds the instances which already exist in the database for the
    import ids declared by the resource's ``import_id_fields`` (one or more
    fields).  Instances created or updated by an import are also staged in the
    cache via :meth:`cache_instance`, so that later rows in the same batch
    resolve the same identity to the staged instance instead of being treated
    as new objects.

    Staged instances only live for the duration of a single
    :meth:`~import_export.resources.Resource.import_data` call, because a new
    loader is created for every import.  This means dry runs, rolled back rows
    and aborted transactions never leak staged state into a later import.
    :meth:`uncache_instance` additionally removes instances staged by a row
    which fails, so a later row with the same identity is resolved from the
    database (or created) rather than reusing the failed row's dirty instance.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.import_id_fields = [
            self.resource.fields[field_name]
            for field_name in self.resource.get_import_id_fields()
        ]

        # If an import id field is missing from the dataset, all instances in
        # the dataset are new and the cache stays empty.
        self.all_instances = {}
        # Import ids that match more than one instance. These are tracked so
        # that get_instance() can raise MultipleObjectsReturned instead of
        # silently returning one of them, consistent with ModelInstanceLoader.
        self._duplicate_ids = set()
        # Keys of instances staged during this import (i.e. not loaded from the
        # database), so that uncache_instance() only removes staged entries.
        self._staged_keys = set()

        if not self.dataset.dict or not all(
            field.column_name in self.dataset.dict[0]
            for field in self.import_id_fields
        ):
            return

        rows = self.dataset.dict
        if len(self.import_id_fields) == 1:
            field = self.import_id_fields[0]
            ids = [field.clean(row) for row in rows]
            queryset = self.get_queryset().filter(**{"%s__in" % field.attribute: ids})
            for instance in queryset:
                key = field.get_value(instance)
                if key in self.all_instances:
                    self._duplicate_ids.add(key)
                self.all_instances[key] = instance
        else:
            # With a composite import id, retrieve every instance which could
            # match any row by OR-ing the row identities together.
            conditions = Q()
            for row in rows:
                condition = Q()
                for field in self.import_id_fields:
                    condition &= Q(**{field.attribute: field.clean(row)})
                conditions |= condition
            self._populate_cache(self.get_queryset().filter(conditions))

    def _populate_cache(self, queryset):
        for instance in queryset:
            key = self._get_instance_key(instance)
            if key in self.all_instances:
                self._duplicate_ids.add(key)
            self.all_instances[key] = instance

    def _get_row_key(self, row):
        values = tuple(field.clean(row) for field in self.import_id_fields)
        if len(values) == 1:
            return values[0]
        return values

    def _get_instance_key(self, instance):
        values = tuple(field.get_value(instance) for field in self.import_id_fields)
        if len(values) == 1:
            return values[0]
        return values

    def cache_instance(self, instance):
        """
        Stage a persisted instance in the cache and return ``True`` if this
        call added a new entry, ``False`` if the identity was already cached.
        Only newly staged entries are removed by :meth:`uncache_instance`, so a
        failed update cannot evict an instance which is still persisted.
        """
        key = self._get_instance_key(instance)
        newly_staged = key not in self.all_instances
        if newly_staged:
            self._staged_keys.add(key)
        self.all_instances[key] = instance
        return newly_staged

    def uncache_instance(self, instance):
        key = self._get_instance_key(instance)
        if key in self._staged_keys:
            self.all_instances.pop(key, None)
            self._staged_keys.discard(key)

    def get_instance(self, row):
        if self.all_instances:
            key = self._get_row_key(row)
            if key in self._duplicate_ids:
                model = self.resource._meta.model
                if len(self.import_id_fields) == 1:
                    field_repr = self.import_id_fields[0].attribute
                else:
                    field_repr = tuple(
                        field.attribute for field in self.import_id_fields
                    )
                raise model.MultipleObjectsReturned(
                    "CachedInstanceLoader found multiple %s objects for import id "
                    "field %r." % (model.__name__, field_repr)
                )
            return self.all_instances.get(key)
        return None

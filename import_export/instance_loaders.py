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

    Supports composite ``import_id_fields``. Each field is cleaned using its
    normal resource field conversion before it is used as part of the cache
    key.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.pk_fields = [
            self.resource.fields[field_name]
            for field_name in self.resource.get_import_id_fields()
        ]
        self.pk_field = self.pk_fields[0] if self.pk_fields else None

        # If any pk field is missing, all instances in dataset are new
        # and cache is empty.
        self.all_instances = {}
        # Import ids that match more than one instance. These are tracked so
        # that get_instance() can raise MultipleObjectsReturned instead of
        # silently returning one of them, consistent with ModelInstanceLoader.
        self._duplicate_ids = set()
        rows = self.dataset.dict
        if (
            rows
            and self.pk_fields
            and all(field.column_name in rows[0] for field in self.pk_fields)
        ):
            row_keys = [self._get_key(row) for row in rows]
            if len(self.pk_fields) == 1:
                qs = self.get_queryset().filter(
                    **{"%s__in" % self.pk_field.attribute: row_keys}
                )
            else:
                query = Q()
                for key in set(row_keys):
                    query |= Q(**self._get_lookup_params(key))
                qs = self.get_queryset().filter(query)

            for instance in qs:
                key = self._get_instance_key(instance)
                if key in self.all_instances:
                    self._duplicate_ids.add(key)
                else:
                    self.all_instances[key] = instance

    def _get_key(self, row):
        values = tuple(field.clean(row) for field in self.pk_fields)
        if len(values) == 1:
            return values[0]
        return values

    def _get_instance_key(self, instance):
        values = tuple(field.get_value(instance) for field in self.pk_fields)
        if len(values) == 1:
            return values[0]
        return values

    def _get_lookup_params(self, key):
        return {
            field.attribute: value for field, value in zip(self.pk_fields, key)
        }

    def get_instance(self, row):
        if self.all_instances:
            key = self._get_key(row)
            if key in self._duplicate_ids:
                model = self.resource._meta.model
                field_names = [field.attribute for field in self.pk_fields]
                field_label = "field" if len(field_names) == 1 else "fields"
                raise model.MultipleObjectsReturned(
                    "CachedInstanceLoader found multiple %s objects for import id "
                    "%s %s."
                    % (
                        model.__name__,
                        field_label,
                        ", ".join(repr(name) for name in field_names),
                    )
                )
            return self.all_instances.get(key)
        return None

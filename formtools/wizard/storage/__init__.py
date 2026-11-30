from django.utils.module_loading import import_string

from .base import BaseStorage
from .exceptions import (
    ConflictingStepMapping, DraftMigrationError, MigrationError,
    MissingStepMapping, MissingStorage, NoFileStorageConfigured,
    UnknownDraftVersion,
)

__all__ = [
    "BaseStorage",
    "ConflictingStepMapping",
    "DraftMigrationError",
    "MigrationError",
    "MissingStepMapping",
    "MissingStorage",
    "NoFileStorageConfigured",
    "UnknownDraftVersion",
    "get_storage",
]


def get_storage(path, *args, **kwargs):
    try:
        storage_class = import_string(path)
    except ImportError as e:
        raise MissingStorage('Error loading storage: %s' % e)
    return storage_class(*args, **kwargs)

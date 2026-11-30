from django.core.exceptions import ImproperlyConfigured

from ..migrations import (
    ConflictingStepMapping, ConflictingStepMappingError, DraftMigrationError,
    MigrationError, MissingStepMapping, MissingStepMappingError,
    UnknownDraftVersion,
)


class MissingStorage(ImproperlyConfigured):
    pass


class NoFileStorageConfigured(ImproperlyConfigured):
    pass


__all__ = [
    "ConflictingStepMapping",
    "ConflictingStepMappingError",
    "DraftMigrationError",
    "MigrationError",
    "MissingStepMapping",
    "MissingStepMappingError",
    "MissingStorage",
    "NoFileStorageConfigured",
    "UnknownDraftVersion",
]

class RevertError(Exception):

    """Exception thrown when something goes wrong with reverting a model."""


class RevisionManagementError(Exception):

    """Exception that is thrown when something goes wrong with revision managment."""


class RevisionMetaConflictError(RevisionManagementError):

    """Exception thrown when merged revision metadata has conflicting values."""


# Compatibility aliases for the conflict error.
MetaConflictError = RevisionMetaConflictError
RevisionMetadataConflictError = RevisionMetaConflictError


class RegistrationError(Exception):

    """Exception thrown when registration with django-reversion goes wrong."""

from typing import List
from coqpyt.coq.structs import Diagnostic


class InvalidChangeException(Exception):
    def __init__(self):
        self.diagnostics: List[Diagnostic] = []

    @property
    def errors(self) -> List[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == 1]


class InvalidAddException(InvalidChangeException):
    def __init__(self, step: str):
        self.step: str = step

    def __str__(self):
        return "Adding the step {} is not valid.".format(repr(self.step))


class InvalidDeleteException(InvalidChangeException):
    def __init__(self, step: str):
        self.step: str = step

    def __str__(self):
        return "Deleting the step {} is not valid.".format(repr(self.step))


class InvalidFileException(Exception):
    def __init__(self, file: str):
        self.file: str = file

    def __str__(self):
        return "The file {} is not valid.".format(self.file)


class NotationNotFoundException(Exception):
    def __init__(self, notation: str):
        self.notation: str = notation

    def __str__(self):
        return 'Notation "{}" not found in context.'.format(self.notation)


class GoalUnavailableException(Exception):
    """A goal was requested for a document version that is no longer cached.

    Lazy proof steps are tied to the document version that was current when
    they were recorded.  coq-lsp cannot answer a goal query for an arbitrary
    historical version, so an old observation is either returned from the
    cache verbatim or this exception is raised.  It must never silently fall
    back to the newest version, because the position may now describe a
    different proof state.
    """

    def __init__(
        self,
        uri: str,
        version: int,
        position=None,
        reason: str = "the document version is no longer cached",
    ):
        self.uri = uri
        self.version = version
        self.position = position
        self.reason = reason

    def __str__(self):
        pos = ""
        if self.position is not None:
            pos = " at {}:{}".format(self.position.line, self.position.character)
        return (
            "Goals for {} version {}{} are unavailable: {}. "
            "They were not cached before the document changed."
        ).format(self.uri, self.version, pos, self.reason)


class StaleGoalException(GoalUnavailableException):
    """Alias with a name that describes the historical observation directly."""


class GoalVersionUnavailableException(StaleGoalException):
    """Compatibility alias for callers that use the version-oriented name."""


class VersionUnavailableException(StaleGoalException):
    """Compatibility alias for callers that use the short name."""

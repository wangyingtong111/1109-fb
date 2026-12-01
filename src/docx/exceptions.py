"""Exceptions used with python-docx.

The base exception class is PythonDocxError.
"""


class PythonDocxError(Exception):
    """Generic error class."""


class InvalidSpanError(PythonDocxError):
    """Raised when an invalid merge region is specified in a request to merge table
    cells."""


class AmbiguousInsertionError(PythonDocxError):
    """Raised when a request to insert a table row cannot be resolved uniquely.

    This occurs when the insertion point falls within a cell that spans both multiple
    rows and multiple columns (a "combined" span), so the application cannot determine
    on its own whether the new row belongs to that span. The error message identifies
    the grid coordinates of the ambiguous cell so the caller can make the choice
    explicitly.
    """


class InvalidXmlError(PythonDocxError):
    """Raised when invalid XML is encountered, such as on attempt to access a missing
    required child element."""

"""Exceptions used with python-docx.

The base exception class is PythonDocxError.
"""


class PythonDocxError(Exception):
    """Generic error class."""


class InvalidSpanError(PythonDocxError):
    """Raised when an invalid merge region is specified in a request to merge table
    cells."""


class InvalidXmlError(PythonDocxError):
    """Raised when invalid XML is encountered, such as on attempt to access a missing
    required child element."""


class PictureMarkerError(PythonDocxError):
    """Base class for errors involving business markers on picture instances."""


class MarkerAmbiguousError(PictureMarkerError):
    """Raised when a marker lookup matches more than one picture instance.

    Marker names are business tags and may be reused by instances originating from
    different documents. Use `source`, `material_index`, or `instance_id` to select
    the intended occurrence.
    """

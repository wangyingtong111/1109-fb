from enum import Enum
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network
from typing import Any, Generic, TypeVar

from django.core.serializers.json import DjangoJSONEncoder
from django.http import HttpResponse, JsonResponse
from pydantic import AnyUrl, BaseModel
from pydantic_core import Url

from ninja.response_composition import is_receipt_header

__all__ = [
    "NinjaJSONEncoder",
    "Response",
    "Status",
    "TemporalResponse",
    "codes_1xx",
    "codes_2xx",
    "codes_3xx",
    "codes_4xx",
    "codes_5xx",
]


T = TypeVar("T")


class Status(Generic[T]):
    """Return a response with an explicit HTTP status code.

    Usage:
        return Status(200, {"key": "value"})
        return Status(204, None)
    """

    __slots__ = ("status_code", "value")

    def __init__(self, status_code: int, value: T):
        self.status_code = status_code
        self.value = value


class NinjaJSONEncoder(DjangoJSONEncoder):
    def default(self, o: Any) -> Any:
        if isinstance(o, BaseModel):
            return o.model_dump()
        if isinstance(o, (Url, AnyUrl)):
            return str(o)
        if isinstance(o, (IPv4Address, IPv4Network, IPv6Address, IPv6Network)):
            return str(o)
        if isinstance(o, Enum):
            return str(o)
        return super().default(o)


class Response(JsonResponse):
    def __init__(self, data: Any, **kwargs: Any) -> None:
        super().__init__(data, encoder=NinjaJSONEncoder, safe=False, **kwargs)


class TemporalResponse(HttpResponse):
    """Response used to collect metadata before a view returns its result.

    Controlled receipt headers are tracked as they are set.  Representation
    headers and preview/staged state stay with the native response; use
    :meth:`set_receipt_header` to adopt one of those names explicitly.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._ninja_compose = True
        self._ninja_receipt_headers: set[str] = set()
        self._ninja_deleted_headers: set[str] = set()

    def __setitem__(self, header: str, value: Any) -> None:
        super().__setitem__(header, value)
        lower = header.lower()
        self._ninja_deleted_headers.discard(lower)
        if is_receipt_header(header):
            self._ninja_receipt_headers.add(lower)

    def __delitem__(self, header: str) -> None:
        super().__delitem__(header)
        self._ninja_deleted_headers.add(header.lower())

    def set_receipt_header(self, header: str, value: Any) -> None:
        """Mark ``header`` as controlled receipt metadata and set its value."""
        self[header] = value
        self._ninja_receipt_headers.add(header.lower())

    register_receipt_header = set_receipt_header

    def mark_receipt_header(self, header: str) -> None:
        """Treat an already present header as controlled receipt metadata."""
        self._ninja_receipt_headers.add(header.lower())

    def delete_receipt_header(self, header: str) -> None:
        """Remove a previously registered receipt header."""
        del self[header]

    def disable_composition(self) -> None:
        """Return a native response untouched instead of composing metadata."""
        self._ninja_compose = False


def resp_codes(from_code: int, to_code: int) -> frozenset[int]:
    return frozenset(range(from_code, to_code + 1))


# most common http status codes
codes_1xx = resp_codes(100, 101)
codes_2xx = resp_codes(200, 206)
codes_3xx = resp_codes(300, 308)
codes_4xx = resp_codes(400, 412) | frozenset({416, 418, 425, 429, 451})
codes_5xx = resp_codes(500, 504)

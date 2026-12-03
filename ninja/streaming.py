import json
from typing import Any, Generic, Optional, TypeVar

import pydantic

from ninja.responses import NinjaJSONEncoder

_T = TypeVar("_T")

__all__ = ["StreamFormat", "SSE", "JSONL", "StreamItem"]


def _serialize_item(item: Any) -> str:
    return json.dumps(item, cls=NinjaJSONEncoder)


class StreamItem(Generic[_T]):
    """Wraps a stream item with an explicit resume cursor.

    Only meaningful for checked streams (see ``_StreamAlias.checked``):
    the cursor is echoed back in the item envelope and in the terminal
    receipt so the reader knows up to which position items were delivered.
    """

    __slots__ = ("data", "cursor")

    def __init__(self, data: _T, cursor: Any) -> None:
        self.data = data
        self.cursor = cursor


def _unwrap_stream_item(item: Any, index: int) -> tuple:
    """Split a yielded value into (data, cursor).

    Plain items get a positional cursor; StreamItem wrappers carry their own.
    """
    if isinstance(item, StreamItem):
        return item.data, item.cursor
    return item, str(index)


def _item_envelope(payload: Any, cursor: Any) -> dict:
    """Wire envelope for a single delivered item of a checked stream."""
    return {"data": payload, "cursor": cursor}


def _end_envelope(delivered: int, cursor: Any, error: Optional[dict] = None) -> dict:
    """Terminal receipt of a checked stream.

    Always the last chunk. ``cursor`` is the last successfully delivered
    position (None when nothing was delivered); ``error`` carries
    ``{"cursor": <failing position>, "detail": [...]}`` on failure.
    """
    envelope = {
        "end": True,
        "status": "error" if error is not None else "ok",
        "delivered": delivered,
        "cursor": cursor,
    }
    if error is not None:
        envelope["error"] = error
    return envelope


def _stream_error_details(exc: pydantic.ValidationError) -> list:
    """JSON-safe error details locating the failing field inside an item."""
    details = []
    for error in exc.errors(include_url=False):
        loc = error["loc"]
        # Strip the artificial "response" root of the wrapping model
        if loc and loc[0] == "response":
            loc = loc[1:]
        detail: dict = {"type": error["type"], "loc": list(loc), "msg": error["msg"]}
        ctx = error.get("ctx")
        if ctx:
            detail["ctx"] = {
                key: str(value) if isinstance(value, Exception) else value
                for key, value in ctx.items()
            }
        details.append(detail)
    return details


class _StreamAlias:  # noqa: B903 - Keep identity-based equality for this marker.
    """Marker created by StreamFormat[ItemType]."""

    def __init__(
        self,
        format_cls: type["StreamFormat[Any]"],
        item_type: type,
        *,
        checked: bool = False,
    ) -> None:
        self.format_cls = format_cls
        self.item_type = item_type
        self.is_checked = checked

    def checked(self) -> "_StreamAlias":
        """Opt into the checked-stream contract.

        Items are wrapped in envelopes carrying a resume cursor and the
        stream always terminates with an explicit end receipt, so a
        mid-stream failure is distinguishable from a complete response
        and the reader can resume from the last delivered position.
        """
        return _StreamAlias(self.format_cls, self.item_type, checked=True)


class StreamFormat(Generic[_T]):
    """Base class for streaming formats. Extensible by users."""

    media_type: str

    def __class_getitem__(cls, item_type: type) -> "_StreamAlias":
        return _StreamAlias(cls, item_type)

    @classmethod
    def format_chunk(cls, data: str) -> str:
        """Format a serialized JSON string for this stream."""
        raise NotImplementedError  # pragma: no cover

    @classmethod
    def openapi_content_schema(cls, item_schema: dict) -> dict:
        """Generate OpenAPI content dict for this format."""
        return {cls.media_type: {"schema": item_schema}}

    @classmethod
    def openapi_checked_content_schema(cls, item_schema: dict) -> dict:
        """Generate OpenAPI content dict for a checked stream."""
        return {cls.media_type: {"schema": _checked_envelope_schema(item_schema)}}

    @classmethod
    def response_headers(cls) -> dict[str, str]:
        """Extra headers for the streaming response."""
        return {}


def _checked_envelope_schema(item_schema: dict) -> dict:
    """OpenAPI schema for checked-stream chunks (item envelope or receipt)."""
    return {
        "oneOf": [
            {
                "type": "object",
                "properties": {
                    "data": item_schema,
                    "cursor": {"type": "string"},
                },
                "required": ["data", "cursor"],
                "description": "Delivered item envelope",
            },
            {
                "type": "object",
                "properties": {
                    "end": {"type": "boolean", "enum": [True]},
                    "status": {"type": "string", "enum": ["ok", "error"]},
                    "delivered": {"type": "integer"},
                    "cursor": {"type": "string", "nullable": True},
                    "error": {"type": "object"},
                },
                "required": ["end", "status", "delivered"],
                "description": "Terminal receipt (success or failure)",
            },
        ]
    }


class JSONL(StreamFormat, Generic[_T]):
    media_type = "application/jsonl"

    @classmethod
    def format_chunk(cls, data: str) -> str:
        return data + "\n"


class SSE(StreamFormat, Generic[_T]):
    media_type = "text/event-stream"

    @classmethod
    def format_chunk(cls, data: str) -> str:
        return f"data: {data}\n\n"

    @classmethod
    def response_headers(cls) -> dict[str, str]:
        return {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

    @classmethod
    def openapi_content_schema(cls, item_schema: dict) -> dict:
        return {
            cls.media_type: {
                "schema": {
                    "type": "object",
                    "properties": {
                        "data": item_schema,
                    },
                    "description": "SSE event with JSON data payload",
                }
            }
        }

    @classmethod
    def openapi_checked_content_schema(cls, item_schema: dict) -> dict:
        return {
            cls.media_type: {
                "schema": {
                    "type": "object",
                    "properties": {
                        "data": _checked_envelope_schema(item_schema),
                    },
                    "description": "SSE event with checked-stream JSON payload",
                }
            }
        }

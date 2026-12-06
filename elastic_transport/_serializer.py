#  Licensed to Elasticsearch B.V. under one or more contributor
#  license agreements. See the NOTICE file distributed with
#  this work for additional information regarding copyright
#  ownership. Elasticsearch B.V. licenses this file to you under
#  the Apache License, Version 2.0 (the "License"); you may
#  not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
# 	http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing,
#  software distributed under the License is distributed on an
#  "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
#  KIND, either express or implied.  See the License for the
#  specific language governing permissions and limitations
#  under the License.

import json
import re
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, ClassVar, Iterable, Iterator, List, Mapping, Optional

from ._exceptions import NdjsonLineError, SerializationError

try:
    import orjson
except ModuleNotFoundError:
    orjson = None  # type: ignore[assignment]


class Serializer:
    """Serializer interface."""

    mimetype: ClassVar[str]

    def loads(self, data: bytes) -> Any:  # pragma: nocover
        raise NotImplementedError()

    def dumps(self, data: Any) -> bytes:  # pragma: nocover
        raise NotImplementedError()


class TextSerializer(Serializer):
    """Text serializer to and from UTF-8."""

    mimetype: ClassVar[str] = "text/*"

    def loads(self, data: bytes) -> str:
        if isinstance(data, str):
            return data
        try:
            return data.decode("utf-8", "surrogatepass")
        except UnicodeError as e:
            raise SerializationError(
                f"Unable to deserialize as text: {data!r}", errors=(e,)
            )

    def dumps(self, data: str) -> bytes:
        # The body is already encoded to bytes
        # so we forward the request body along.
        if isinstance(data, bytes):
            return data
        try:
            return data.encode("utf-8", "surrogatepass")
        except (AttributeError, UnicodeError, TypeError) as e:
            raise SerializationError(
                f"Unable to serialize to text: {data!r}", errors=(e,)
            )


class JsonSerializer(Serializer):
    """JSON serializer relying on the standard library json module."""

    mimetype: ClassVar[str] = "application/json"

    def default(self, data: Any) -> Any:
        if isinstance(data, date):
            return data.isoformat()
        elif isinstance(data, uuid.UUID):
            return str(data)
        elif isinstance(data, Decimal):
            return float(data)
        raise SerializationError(
            message=f"Unable to serialize to JSON: {data!r} (type: {type(data).__name__})",
        )

    def json_dumps(self, data: Any) -> bytes:
        return json.dumps(
            data, default=self.default, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8", "surrogatepass")

    def json_loads(self, data: bytes) -> Any:
        return json.loads(data)

    def loads(self, data: bytes) -> Any:
        # Sometimes responses use Content-Type: json but actually
        # don't contain any data. We should return something instead
        # of erroring in these cases.
        if data == b"":
            return None

        try:
            return self.json_loads(data)
        except (ValueError, TypeError) as e:
            raise SerializationError(
                message=f"Unable to deserialize as JSON: {data!r}", errors=(e,)
            )

    def dumps(self, data: Any) -> bytes:
        # The body is already encoded to bytes
        # so we forward the request body along.
        if isinstance(data, str):
            return data.encode("utf-8", "surrogatepass")
        elif isinstance(data, bytes):
            return data

        try:
            return self.json_dumps(data)
        # This should be captured by the .default()
        # call but just in case we also wrap these.
        except (ValueError, UnicodeError, TypeError) as e:  # pragma: nocover
            raise SerializationError(
                message=f"Unable to serialize to JSON: {data!r} (type: {type(data).__name__})",
                errors=(e,),
            )


if orjson is not None:

    class OrjsonSerializer(JsonSerializer):
        """JSON serializer relying on the orjson package.

        Only available if orjson if installed. It is faster, especially for vectors, but is also stricter.
        """

        def json_dumps(self, data: Any) -> bytes:
            return orjson.dumps(
                data, default=self.default, option=orjson.OPT_SERIALIZE_NUMPY
            )

        def json_loads(self, data: bytes) -> Any:
            return orjson.loads(data)


class NdjsonSerializer(JsonSerializer):
    """Newline delimited JSON (NDJSON) serializer relying on the standard library json module."""

    mimetype: ClassVar[str] = "application/x-ndjson"

    def loads(self, data: bytes) -> Any:
        ndjson = []
        for line in re.split(b"[\n\r]", data):
            if not line:
                continue
            try:
                ndjson.append(self.json_loads(line))
            except (ValueError, TypeError) as e:
                raise SerializationError(
                    message=f"Unable to deserialize as NDJSON: {data!r}", errors=(e,)
                )
        return ndjson

    def iter_lines(self, chunks: Iterable[bytes]) -> Iterator[Any]:
        """Yield one decoded record per complete NDJSON line from ``chunks``.

        Unlike :meth:`loads`, the chunks are consumed lazily and may split
        both line boundaries and multi-byte UTF-8 characters. A line is only
        parsed once its terminator has arrived, so records already delivered
        are never re-read. An empty line is ignored using the same rule as
        :meth:`loads`.

        If the body ends with a non-empty line that cannot be decoded (for
        example a truncated final record), :class:`NdjsonLineError` is raised
        with :attr:`NdjsonLineError.line_number` pointing at the real input
        line. Records yielded before the failure remain delivered.
        """
        yield from iter_ndjson_lines(chunks, serializer=self)

    def dumps(self, data: Any) -> bytes:
        # The body is already encoded to bytes
        # so we forward the request body along.
        if isinstance(data, (bytes, str)):
            data = (data,)

        buffer = bytearray()
        for line in data:
            if isinstance(line, str):
                line = line.encode("utf-8", "surrogatepass")
            if isinstance(line, bytes):
                buffer += line
                # Ensure that there is always a final newline
                if not line.endswith(b"\n"):
                    buffer += b"\n"
            else:
                try:
                    buffer += self.json_dumps(line)
                    buffer += b"\n"
                # This should be captured by the .default()
                # call but just in case we also wrap these.
                except (ValueError, UnicodeError, TypeError) as e:  # pragma: nocover
                    raise SerializationError(
                        message=f"Unable to serialize to NDJSON: {data!r} (type: {type(data).__name__})",
                        errors=(e,),
                    )

        return bytes(buffer)


DEFAULT_SERIALIZERS = {
    JsonSerializer.mimetype: JsonSerializer(),
    TextSerializer.mimetype: TextSerializer(),
    NdjsonSerializer.mimetype: NdjsonSerializer(),
}


class NdjsonLineReader:
    """Stateful, chunk-driven NDJSON line decoder.

    Feed arbitrary network chunks with :meth:`feed`; the returned list contains
    the records for every line completed by that chunk. Call :meth:`finish`
    once the source is exhausted to flush a final line without a trailing
    newline (or to raise :class:`NdjsonLineError` for a truncated tail).

    The decoder only keeps the bytes of the current incomplete line, so it does
    not require the whole response body or the full record list in memory.
    Line separators are the ASCII ``\\n`` and ``\\r`` bytes, which never occur
    inside a multi-byte UTF-8 sequence; chunk cuts inside a Chinese character
    are merged back before the line is parsed.
    """

    def __init__(self, serializer: Optional[JsonSerializer] = None):
        self._serializer: JsonSerializer = serializer or NdjsonSerializer()
        self._buffer = b""
        self._line_number = 0
        self._finished = False
        self.delivered = 0

    @property
    def line_number(self) -> int:
        """1-based number of the most recently processed physical line."""
        return self._line_number

    @property
    def buffer(self) -> bytes:
        """Bytes of the current incomplete line still buffered."""
        return self._buffer

    def feed(self, chunk: bytes) -> List[Any]:
        """Consume one network chunk and return the records for completed lines."""
        if self._finished:
            raise RuntimeError("NdjsonLineReader has already been finished")
        if not isinstance(chunk, (bytes, bytearray, memoryview)):
            raise TypeError("NDJSON chunks must be bytes")
        self._buffer += bytes(chunk)
        return self._drain(final=False)

    def finish(self) -> List[Any]:
        """Flush the final line. Returns its record when the tail is complete.

        Raises :class:`NdjsonLineError` when the unterminated tail is not a
        decodable JSON line (the typical truncated final record).
        """
        if self._finished:
            return []
        self._finished = True
        records = self._drain(final=True)
        tail = self._buffer
        self._buffer = b""
        if tail:
            self._line_number += 1
            records.append(self._parse_line(tail, self._line_number, truncated=True))
            self.delivered += 1
        return records

    def _drain(self, *, final: bool) -> List[Any]:
        records: List[Any] = []
        while True:
            separator = self._find_separator(self._buffer)
            if separator is None:
                break
            index, separator_length, separator_byte = separator
            # A trailing CR may be the first half of a CRLF pair that arrives
            # in the next chunk; wait for it unless the source is finished.
            if (
                not final
                and separator_byte == 0x0D
                and index + separator_length == len(self._buffer)
            ):
                break
            line_bytes = self._buffer[:index]
            self._buffer = self._buffer[index + separator_length :]
            self._line_number += 1
            if not line_bytes:
                # Empty separator segment: same ignore rule as loads().
                continue
            records.append(
                self._parse_line(line_bytes, self._line_number, truncated=False)
            )
            self.delivered += 1
        return records

    def _parse_line(
        self, line_bytes: bytes, line_number: int, *, truncated: bool
    ) -> Any:
        try:
            return self._serializer.json_loads(line_bytes)
        except (ValueError, TypeError) as exc:
            kind = "truncated" if truncated else "invalid"
            raise NdjsonLineError(
                f"Unable to deserialize NDJSON line {line_number} ({kind}): "
                f"{line_bytes!r}",
                line_number=line_number,
                line=line_bytes,
                truncated=truncated,
                errors=(exc,),
            ) from exc

    @staticmethod
    def _find_separator(buffer: bytes) -> Optional[tuple[int, int, int]]:
        lf_index = buffer.find(b"\n")
        cr_index = buffer.find(b"\r")
        if lf_index == -1 and cr_index == -1:
            return None
        if cr_index == -1 or (lf_index != -1 and lf_index < cr_index):
            return lf_index, 1, 0x0A
        if cr_index + 1 < len(buffer) and buffer[cr_index + 1] == 0x0A:
            # CRLF is one line ending.
            return cr_index, 2, 0x0D
        return cr_index, 1, 0x0D


def iter_ndjson_lines(
    chunks: Iterable[bytes], serializer: Optional[JsonSerializer] = None
) -> Iterator[Any]:
    """Drive an :class:`NdjsonLineReader` over ``chunks`` and yield records.

    This is the functional entry point behind
    :meth:`NdjsonSerializer.iter_lines`. The caller can instead use
    :class:`NdjsonLineReader` directly when it wants to push chunks one at a
    time and process each delivered line before supplying the next chunk.
    """
    reader = NdjsonLineReader(serializer)
    for chunk in chunks:
        yield from reader.feed(chunk)
    yield from reader.finish()


class SerializerCollection:
    """Collection of serializers that can be fetched by mimetype. Used by
    :class:`elastic_transport.Transport` to serialize and deserialize native
    Python types into bytes before passing to a node.
    """

    def __init__(
        self,
        serializers: Optional[Mapping[str, Serializer]] = None,
        default_mimetype: str = "application/json",
    ):
        if serializers is None:
            serializers = DEFAULT_SERIALIZERS
        try:
            self.default_serializer = serializers[default_mimetype]
        except KeyError:
            raise ValueError(
                f"Must configure a serializer for the default mimetype {default_mimetype!r}"
            ) from None
        self.serializers = dict(serializers)

    def dumps(self, data: Any, mimetype: Optional[str] = None) -> bytes:
        return self.get_serializer(mimetype).dumps(data)

    def loads(self, data: bytes, mimetype: Optional[str] = None) -> Any:
        return self.get_serializer(mimetype).loads(data)

    def get_serializer(self, mimetype: Optional[str]) -> Serializer:
        # split out charset
        if mimetype is None:
            serializer = self.default_serializer
        else:
            mimetype, _, _ = mimetype.partition(";")
            try:
                serializer = self.serializers[mimetype]
            except KeyError:
                # Try for '<mimetype-supertype>/*' types after the specific type fails.
                try:
                    mimetype_supertype = mimetype.partition("/")[0]
                    serializer = self.serializers[f"{mimetype_supertype}/*"]
                except KeyError:
                    raise SerializationError(
                        f"Unknown mimetype, not able to serialize or deserialize: {mimetype}"
                    ) from None
        return serializer

# Copyright 2019-2026 by Vytautas Liuolia.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""ASGI multipart form media handler components."""

from __future__ import annotations

from collections.abc import AsyncIterator
from collections.abc import Awaitable
from collections.abc import Iterable
import tempfile
from typing import (
    Any,
    cast,
    TYPE_CHECKING,
)

from falcon._typing import _UNSET
from falcon.asgi.reader import BufferedReader
from falcon.errors import DelimiterError
from falcon.media import multipart
from falcon.typing import AsyncReadableIO
from falcon.util.mediatypes import parse_header

if TYPE_CHECKING:
    from falcon.media.multipart import MultipartParseOptions

_ALLOWED_CONTENT_HEADERS = multipart._ALLOWED_CONTENT_HEADERS
_CRLF = multipart._CRLF
_CRLF_CRLF = multipart._CRLF_CRLF

MultipartParseError = multipart.MultipartParseError


class _SpooledAsyncStream:
    """Seekable temporary stream exposing Falcon's async reader interface."""

    def __init__(self, file: Any) -> None:
        self._file = file

    def __aiter__(self) -> AsyncIterator[bytes]:
        return self._iterate()

    async def _iterate(self) -> AsyncIterator[bytes]:
        while True:
            chunk = self._file.read(64 * 1024)
            if not chunk:
                break
            yield chunk

    async def exhaust(self) -> None:
        async for _ in self:
            pass

    async def peek(self, size: int = -1) -> bytes:
        position = self._file.tell()
        result = self._file.read(size)
        self._file.seek(position)
        return result

    async def pipe(self, destination: Any = None) -> None:
        async for chunk in self:
            if destination is not None:
                result = destination.write(chunk)
                if hasattr(result, '__await__'):
                    await result

    async def pipe_until(
        self,
        delimiter: bytes,
        destination: Any = None,
        consume_delimiter: bool = False,
    ) -> None:
        while True:
            chunk = await self.read_until(delimiter, consume_delimiter=False)
            if not chunk:
                break
            if destination is not None:
                result = destination.write(chunk)
                if hasattr(result, '__await__'):
                    await result

        if consume_delimiter:
            await self.read_until(delimiter, size=0, consume_delimiter=True)

    async def read(self, size: int | None = -1) -> bytes:
        return self._file.read(-1 if size is None else size)

    async def readall(self) -> bytes:
        return self._file.read()

    async def read_until(
        self,
        delimiter: bytes,
        size: int = -1,
        consume_delimiter: bool = False,
    ) -> bytes:
        start = self._file.tell()
        if size == 0:
            if consume_delimiter:
                candidate = self._file.read(len(delimiter))
                if candidate != delimiter:
                    self._file.seek(start)
                    raise DelimiterError('expected delimiter missing')
            return b''

        data = bytearray()

        while size < 0 or len(data) < size:
            chunk = self._file.read(64 * 1024)
            if not chunk:
                break
            data.extend(chunk)

            position = data.find(delimiter)
            if position >= 0:
                end = position + (len(delimiter) if consume_delimiter else 0)
                self._file.seek(start + end)
                return bytes(data[:position])

        if size >= 0 and len(data) > size:
            data = data[:size]
            self._file.seek(start + size)

        return bytes(data)

    def close(self) -> None:
        self._file.close()

    @property
    def closed(self) -> bool:
        return bool(self._file.closed)

    def fileno(self) -> int:
        return self._file.fileno()

    def isatty(self) -> bool:
        return False

    def readable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = 0) -> int:
        return self._file.seek(offset, whence)

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._file.tell()

    def writable(self) -> bool:
        return False


class BodyPart(multipart.BodyPart):
    """Represents a body part in a multipart form in an ASGI application.

    Note:
        :class:`BodyPart` is meant to be instantiated directly only by the
        :class:`MultipartFormHandler` parser.
    """

    if TYPE_CHECKING:

        def __init__(
            self,
            stream: BufferedReader,
            headers: dict[bytes, bytes],
            parse_options: MultipartParseOptions,
        ): ...

    stream: BufferedReader  # type: ignore[assignment]
    """File-like input object for reading the body part of the
    multipart form request, if any. This object provides direct access
    to the server's data stream and is non-seekable. The stream is
    automatically delimited according to the multipart stream boundary.

    With the exception of being buffered to keep track of the boundary,
    the wrapped body part stream interface and behavior mimic
    :attr:`Request.stream <falcon.asgi.Request.stream>`.

    Similarly to :attr:`BoundedStream <falcon.asgi.BoundedStream>`,
    the most efficient way to read the body part content is asynchronous
    iteration over part data chunks:

    .. code:: python

        async for data_chunk in part.stream:
            pass
    """

    async def get_data(self) -> bytes:  # type: ignore[override]
        if self._data is None:
            max_size = self._parse_options.max_body_part_buffer_size + 1
            self._data = await self.stream.read(max_size)
            if len(self._data) >= max_size:
                raise MultipartParseError(description='body part is too large')

        return self._data

    async def get_media(self) -> Any:
        """Return a deserialized form of the multipart body part.

        When called, this method will attempt to deserialize the body part
        stream using the Content-Type header as well as the media-type handlers
        configured via :class:`~falcon.media.multipart.MultipartParseOptions`.

        The result will be cached and returned in subsequent calls::

            deserialized_media = await part.get_media()

        Returns:
            object: The deserialized media representation.
        """
        if self._media is _UNSET:
            handler, _, _ = self._parse_options.media_handlers._resolve(
                self.content_type, 'text/plain'
            )

            try:
                self._media = await handler.deserialize_async(
                    self.stream, self.content_type, None
                )
            finally:
                if handler.exhaust_stream:
                    await self.stream.exhaust()

        return self._media

    async def get_text(self) -> str | None:  # type: ignore[override]
        content_type, options = parse_header(self.content_type)
        if content_type != 'text/plain':
            return None

        charset = options.get('charset', self._parse_options.default_charset)
        try:
            return (await self.get_data()).decode(charset)
        except (ValueError, LookupError) as err:
            raise MultipartParseError(
                description='invalid text or charset: {}'.format(charset)
            ) from err

    data: Awaitable[bytes] = property(get_data)  # type: ignore[assignment]
    """Property that acts as a convenience alias for :meth:`~.get_data`.

    The ``await`` keyword must still be added when referencing
    the property::

        # Equivalent to: content = await part.get_data()
        content = await part.data
    """
    media: Awaitable[Any] = property(get_media)  # type: ignore[assignment]
    """Property that acts as a convenience alias for :meth:`~.get_media`.

    The ``await`` keyword must still be added when referencing
    the property::

        # Equivalent to: deserialized_media = await part.get_media()
        deserialized_media = await part.media
    """
    text: Awaitable[bytes] = property(get_text)  # type: ignore[assignment]
    """Property that acts as a convenience alias for :meth:`~.get_text`.

    The ``await`` keyword must still be added when referencing
    the property::

        # Equivalent to: decoded_text = await part.get_text()
        decoded_text = await part.text
    """


class MultipartForm:
    """Iterable object that returns each form part as :class:`BodyPart` instances.

    Typical usage illustrated below::

        async def on_post(self, req: Request, resp: Response) -> None:
            form: MultipartForm = await req.get_media()

            async for part in form:
                if part.name == 'foo':
                    ...
                else:
                    ...

    Note:
        :class:`MultipartForm` is meant to be instantiated directly only by the
        :class:`MultipartFormHandler` parser.
    """

    def __init__(
        self,
        stream: AsyncReadableIO,
        boundary: bytes,
        content_length: int | None,
        parse_options: MultipartParseOptions,
    ) -> None:
        self._stream = (
            stream if isinstance(stream, BufferedReader) else BufferedReader(stream)
        )
        self._boundary = boundary
        # NOTE(vytas): Here self._dash_boundary is not prepended with CRLF
        #   (yet) for parsing the prologue. The CRLF will be prepended later to
        #   construct the inter-part delimiter as per RFC 7578, section 4.1
        #   (see the note below).
        self._dash_boundary = b'--' + boundary
        self._parse_options = parse_options

    async def _spool_part(
        self,
        part: BodyPart,
        max_memory_size: int,
        max_body_part_size: int | None,
    ) -> _SpooledAsyncStream:
        spool = tempfile.SpooledTemporaryFile(max_size=max_memory_size, mode='w+b')
        total = 0

        try:
            async for chunk in part.stream:
                total += len(chunk)
                if max_body_part_size is not None and total > max_body_part_size:
                    raise MultipartParseError(description='body part is too large')

                spool.write(chunk)
        except Exception:
            spool.close()
            raise

        spool.seek(0)
        return _SpooledAsyncStream(spool)

    async def read_plan(
        self,
        names: str | Iterable[str] | AsyncIterator[str] | None = None,
        *,
        max_memory_size: int | None = None,
        max_body_part_size: int | None = None,
    ) -> multipart.MultipartFormReadPlan:
        """Preflight the form into a replayable read plan.

        This is the asynchronous counterpart of
        :meth:`falcon.media.multipart.MultipartForm.read_plan`. Body parts are
        spooled with a bounded in-memory buffer, preserving their original
        order and allowing each part to be read again by a save callback.

        Args:
            names (str or iterable of str): Optional field name(s) to retain
                in the resulting plan.
            max_memory_size (int): Number of bytes to retain in memory per
                part before rolling over to a temporary file. Defaults to
                :attr:`MultipartParseOptions.max_body_part_buffer_size`.
            max_body_part_size (int): Optional maximum size of an individual
                body part.

        Returns:
            MultipartFormReadPlan: A replayable collection of body parts.
        """
        if names is None:
            selected_names = None
        elif isinstance(names, str):
            selected_names = {names}
        elif not hasattr(names, '__aiter__'):
            selected_names = set(names)
        else:
            selected_names = set()
            async for name in cast(AsyncIterator[str], names):
                selected_names.add(name)

        if max_memory_size is None:
            max_memory_size = self._parse_options.max_body_part_buffer_size
        max_memory_size = max(1, max_memory_size)

        retained: list[BodyPart] = []
        streams: list[_SpooledAsyncStream] = []

        try:
            async for part in self:
                stream = await self._spool_part(
                    part, max_memory_size, max_body_part_size
                )
                streams.append(stream)
                part.stream = stream  # type: ignore[assignment]
                retained.append(part)
        except Exception:
            for stream in streams:
                stream.close()
            raise

        if selected_names is None:
            return multipart.MultipartFormReadPlan(retained)

        selected = [part for part in retained if part.name in selected_names]
        selected_ids = {id(part) for part in selected}
        for part in retained:
            if id(part) not in selected_ids:
                part.stream.close()

        return multipart.MultipartFormReadPlan(selected)

    preflight = read_plan
    spool = read_plan

    def __aiter__(self) -> AsyncIterator[BodyPart]:
        return self._iterate_parts()

    async def _iterate_parts(self) -> AsyncIterator[BodyPart]:
        prologue = True
        delimiter = self._dash_boundary
        stream = self._stream
        max_headers_size = self._parse_options.max_body_part_headers_size
        remaining_parts = self._parse_options.max_body_part_count

        while True:
            # NOTE(vytas): Either exhaust the unused stream part, or skip
            #   the prologue.
            try:
                await stream.pipe_until(delimiter, consume_delimiter=True)

                if prologue:
                    # NOTE(vytas): RFC 7578, section 4.1.
                    #   As with other multipart types, the parts are delimited
                    #   with a boundary delimiter, constructed using CRLF,
                    #   "--", and the value of the "boundary" parameter.
                    delimiter = _CRLF + delimiter
                    prologue = False

                # NOTE(vytas): Interpretations of RFC 2046, Appendix A, vary
                #   as to whether the closing `--` must be followed by CRLF.
                #   While the absolute majority of HTTP clients and browsers
                #   do append it as a common convention, it seems that this is
                #   not mandated by the RFC, so we do not require it either.
                # NOTE(vytas): Certain versions of the Undici client
                #   (Node's fetch implementation) do not follow the convention.
                if await stream.peek(2) == b'--':
                    # NOTE(vytas): boundary delimiter + '--' signals the end of
                    #   a multipart form.
                    await stream.read(2)
                    break

                await stream.read_until(_CRLF, 0, consume_delimiter=True)

            except DelimiterError as err:
                raise MultipartParseError(
                    description='unexpected form structure'
                ) from err

            headers = {}
            try:
                headers_block = await stream.read_until(
                    _CRLF_CRLF, max_headers_size, consume_delimiter=True
                )
            except DelimiterError as err:
                raise MultipartParseError(
                    description='incomplete body part headers'
                ) from err

            for line in headers_block.split(_CRLF):
                name, sep, value = line.partition(b': ')
                if sep:
                    name = name.lower()

                    # NOTE(vytas): RFC 7578, section 4.5.
                    #   This use is deprecated for use in contexts that support
                    #   binary data such as HTTP. Senders SHOULD NOT generate
                    #   any parts with a Content-Transfer-Encoding header
                    #   field.
                    #
                    #   Currently, no deployed implementations that send such
                    #   bodies have been discovered.
                    if name == b'content-transfer-encoding' and value != b'binary':
                        raise MultipartParseError(
                            description=(
                                'the deprecated Content-Transfer-Encoding '
                                'header field is unsupported'
                            )
                        )
                    # NOTE(vytas): RFC 7578, section 4.8.
                    #   Other header fields MUST NOT be included and MUST be
                    #   ignored.
                    elif name in _ALLOWED_CONTENT_HEADERS:
                        headers[name] = value

            remaining_parts -= 1
            if remaining_parts < 0 < self._parse_options.max_body_part_count:
                raise MultipartParseError(
                    description='maximum number of form body parts exceeded'
                )

            yield BodyPart(stream.delimit(delimiter), headers, self._parse_options)

"""Stateful receipts for incrementally read JSON arrays.

[`TypeAdapter.validate_json`][pydantic.type_adapter.TypeAdapter.validate_json]
validates one complete JSON message. The protocol in this module serves the
archive interface, where one JSON array is produced as a sequence of local
chunks and the final record may be truncated when the upstream producer stops.

The reader rescans the accumulated text on every update and splits the outer
array into stable top-level records without descending into nested arrays or
objects. A trailing fragment that is not yet a finished record is reported as
*pending* together with its unaccepted text, whereas a record that has a complete
JSON shape but fails the adapter's business validation is reported as
*invalid* at its stable top-level index. Complete prefixes are validated with
the bound `TypeAdapter`, so ordinary coercion and validation rules keep working.
"""

from __future__ import annotations

import codecs
from dataclasses import dataclass, field
from typing import Any, Generic, Literal, Protocol, TypeVar

from pydantic_core import ValidationError

T = TypeVar('T')

RecordStatus = Literal['accepted', 'pending', 'invalid', 'received']
ReceiptStatus = Literal['streaming', 'pending', 'valid', 'invalid', 'incomplete', 'syntax_error']

_WHITESPACE = ' \t\r\n'
_CONTAINER_PAIRS = {'{': '}', '[': ']'}
_LITERALS = ('true', 'false', 'null', 'NaN', 'Infinity', '-Infinity')


class _JsonValidator(Protocol[T]):
    """The subset of `TypeAdapter` used by the stream reader."""

    def validate_json(
        self,
        data: str | bytes | bytearray,
        /,
        *,
        strict: bool | None = ...,
        extra: Any = ...,
        context: Any | None = ...,
        by_alias: bool | None = ...,
        by_name: bool | None = ...,
    ) -> T: ...


@dataclass(slots=True)
class JsonArrayRecord:
    """A receipt for one top-level record of the streamed array."""

    index: int
    """Zero-based position of the record in the top-level array."""

    status: RecordStatus
    """Current validation and completeness status of the record."""

    raw: str | None
    """Original JSON text of the record, when any text has been received."""

    start: int
    """Character offset of the record start in the accumulated input."""

    end: int
    """Character offset immediately after the received record text."""

    confirmed: bool
    """Whether a top-level separator or the array terminator follows the value."""

    value: Any = None
    """Validated Python value when the record is accepted."""

    errors: tuple[dict[str, Any], ...] = ()
    """Pydantic error details associated with an invalid record."""

    @property
    def error_index(self) -> int | None:
        """Return the top-level array index reported by the first error."""
        for error in self.errors:
            loc = error.get('loc')
            if isinstance(loc, tuple) and loc and isinstance(loc[0], int):
                return loc[0]
        return None

    @property
    def error_type(self) -> str | None:
        """Return the Pydantic error type for this record, if present."""
        return self.errors[0].get('type') if self.errors else None


@dataclass(slots=True)
class JsonArrayReceipt:
    """An immutable snapshot returned after feeding, revising, or closing."""

    status: ReceiptStatus
    """Overall stream status after processing the latest update."""

    records: tuple[JsonArrayRecord, ...]
    """Receipts for all known top-level records, including the pending boundary."""

    accepted: list[Any] = field(default_factory=list)
    """Validated values in the contiguous accepted prefix."""

    added: tuple[tuple[int, Any], ...] = ()
    """Records newly accepted by this update, paired with their stable indices."""

    pending_index: int | None = None
    """Index of the record slot that is still waiting for characters."""

    unaccepted_text: str = ''
    """The partial JSON text currently held at the pending boundary."""

    pending_start: int | None = None
    """Character offset where the pending text starts."""

    pending_end: int | None = None
    """Character offset at the current end of the pending text."""

    closed: bool = False
    """Whether the caller has explicitly closed the input."""

    errors: tuple[dict[str, Any], ...] = ()
    """All validation or JSON errors observed for this update."""

    @property
    def invalid_index(self) -> int | None:
        """Return the first top-level index with a business validation error."""
        indices = [
            error['loc'][0]
            for error in self.errors
            if isinstance(error.get('loc'), tuple) and error['loc'] and isinstance(error['loc'][0], int)
        ]
        return min(indices) if indices else None

    @property
    def accepted_indices(self) -> tuple[int, ...]:
        """Return indices of records currently marked accepted."""
        return tuple(record.index for record in self.records if record.status == 'accepted')


@dataclass(slots=True)
class _Segment:
    index: int
    raw: str
    start: int
    end: int
    lexical_complete: bool
    confirmed: bool = False
    kind: str = 'value'


@dataclass(slots=True)
class _ScanResult:
    segments: list[_Segment]
    outer_closed: bool = False
    close_offset: int | None = None
    pending: _Segment | None = None
    syntax_error: tuple[int, str] | None = None
    array_started: bool = True


def _skip_whitespace(text: str, position: int) -> int:
    while position < len(text) and text[position] in _WHITESPACE:
        position += 1
    return position


def _scan_string(text: str, position: int) -> tuple[int, bool, str | None]:
    index = position + 1
    escaped = False
    while index < len(text):
        current = text[index]
        if escaped:
            escaped = False
        elif current == '\\':
            escaped = True
        elif current == '"':
            return index + 1, True, None
        elif ord(current) < 0x20:
            return index, False, 'unescaped control character in string'
        index += 1
    return len(text), False, None


def _scan_number(text: str, position: int) -> tuple[int, bool, str | None]:
    length = len(text)
    index = position
    if text[index] == '-':
        index += 1
        if index >= length:
            return length, False, None

    if text[index] == '0':
        index += 1
        if index < length and text[index].isdigit():
            return index, False, 'invalid leading zero in number'
    elif '1' <= text[index] <= '9':
        index += 1
        while index < length and text[index].isdigit():
            index += 1
    else:
        return position, False, 'invalid number'

    if index < length and text[index] == '.':
        index += 1
        if index >= length:
            return length, False, None
        if not text[index].isdigit():
            return index, False, 'invalid number'
        index += 1
        while index < length and text[index].isdigit():
            index += 1

    if index < length and text[index] in 'eE':
        index += 1
        if index < length and text[index] in '+-':
            index += 1
        if index >= length:
            return length, False, None
        if not text[index].isdigit():
            return index, False, 'invalid number'
        index += 1
        while index < length and text[index].isdigit():
            index += 1

    return index, True, None


def _scan_container(text: str, position: int) -> tuple[int, bool, str | None]:
    stack = [text[position]]
    index = position + 1
    in_string = False
    escaped = False
    while index < len(text):
        current = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif current == '\\':
                escaped = True
            elif current == '"':
                in_string = False
            elif ord(current) < 0x20:
                return index, False, 'unescaped control character in string'
        elif current == '"':
            in_string = True
        elif current in _CONTAINER_PAIRS:
            stack.append(current)
        elif current in '}]':
            if not stack or _CONTAINER_PAIRS[stack[-1]] != current:
                return index, False, f'unexpected {current!r}'
            stack.pop()
            if not stack:
                return index + 1, True, None
        index += 1
    return len(text), False, None


def _scan_value(text: str, position: int) -> tuple[int, bool, str, str | None]:
    """Scan one JSON value starting at `position`.

    Returns ``(end, lexical_complete, kind, syntax_error)``. A value reaching
    the end of the accumulated buffer can be a complete token but still be a
    chunk boundary; the caller decides whether it is a confirmed top-level
    record.
    """
    length = len(text)
    char = text[position]

    if char == '"':
        end, complete, error = _scan_string(text, position)
        return end, complete, 'string', error

    if char in _CONTAINER_PAIRS:
        end, complete, error = _scan_container(text, position)
        return end, complete, 'container', error

    for literal in _LITERALS:
        if text.startswith(literal, position):
            return position + len(literal), True, 'literal', None
        if literal.startswith(text[position:]):
            return length, False, 'literal', None

    if char == '-' or char.isdigit():
        end, complete, error = _scan_number(text, position)
        return end, complete, 'number', error

    return position, False, 'unknown', f'unexpected character {char!r}'


def scan_json_array(text: str, *, end_of_input: bool = False) -> _ScanResult:
    """Split a JSON array into top-level records without entering nested values."""
    length = len(text)
    position = _skip_whitespace(text, 0)

    if position >= length:
        pending = _Segment(0, '', position, position, False, False, 'empty')
        return _ScanResult(segments=[pending], pending=pending, array_started=False)

    if text[position] != '[':
        return _ScanResult(
            segments=[],
            array_started=False,
            syntax_error=(position, 'expected a JSON array'),
        )

    position += 1
    segments: list[_Segment] = []
    pending: _Segment | None = None
    after_comma = False
    outer_closed = False
    close_offset: int | None = None
    syntax_error: tuple[int, str] | None = None

    while True:
        position = _skip_whitespace(text, position)
        if position >= length:
            if after_comma or not segments:
                pending = _Segment(len(segments), '', position, position, False, False, 'empty')
                segments.append(pending)
            break

        char = text[position]
        if char == ']':
            outer_closed = True
            close_offset = position
            if after_comma:
                syntax_error = (position, 'trailing comma before closing bracket')
            position += 1
            break

        if char == ',':
            syntax_error = (position, 'unexpected comma')
            break

        start = position
        end, lexical_complete, kind, value_error = _scan_value(text, position)
        segment = _Segment(
            index=len(segments),
            raw=text[start:end],
            start=start,
            end=end,
            lexical_complete=lexical_complete,
            kind=kind,
        )
        segments.append(segment)
        after_comma = False

        if value_error is not None or not lexical_complete:
            pending = segment
            if value_error is not None:
                syntax_error = (start, value_error)
            break

        position = _skip_whitespace(text, end)
        if position >= length:
            if end_of_input:
                segment.confirmed = True
            else:
                pending = segment
            break

        following = text[position]
        if following == ',':
            segment.confirmed = True
            position += 1
            after_comma = True
        elif following == ']':
            segment.confirmed = True
            outer_closed = True
            close_offset = position
            position += 1
            break
        else:
            pending = segment
            syntax_error = (position, f'expected comma or closing bracket, found {following!r}')
            break

    if outer_closed and syntax_error is None:
        trailing = _skip_whitespace(text, position)
        if trailing < length:
            syntax_error = (trailing, 'unexpected content after closing bracket')

    return _ScanResult(
        segments=segments,
        outer_closed=outer_closed,
        close_offset=close_offset,
        pending=pending,
        syntax_error=syntax_error,
    )


class JsonArrayStream(Generic[T]):
    """Stateful reader and receipt store for a `TypeAdapter(list[...])`.

    The reader accumulates JSON text and rescans the top-level array boundary on
    every chunk. Complete prefixes are validated through the bound
    `TypeAdapter`, so the adapter's coercion and validation rules remain in
    effect. Accepted indices are retained in `archive` and are never appended
    again by a later chunk.
    """

    def __init__(
        self,
        validator: _JsonValidator[T],
        *,
        strict: bool | None = None,
        extra: Any = None,
        context: Any | None = None,
        by_alias: bool | None = None,
        by_name: bool | None = None,
    ) -> None:
        self._validator = validator
        self._validation_options: dict[str, Any] = {
            'strict': strict,
            'extra': extra,
            'context': context,
            'by_alias': by_alias,
            'by_name': by_name,
        }
        self._buffer = ''
        self._closed = False
        self._accepted: dict[int, Any] = {}
        self._history: list[JsonArrayReceipt] = []
        self._latest_scan: _ScanResult | None = None
        self._latest_receipt: JsonArrayReceipt | None = None
        self._utf8_decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')

    @property
    def receipt(self) -> JsonArrayReceipt | None:
        """Return the most recent receipt, or `None` before the first feed."""
        return self._latest_receipt

    @property
    def history(self) -> tuple[JsonArrayReceipt, ...]:
        """Return all receipts produced by feeds, revisions, and close."""
        return tuple(self._history)

    @property
    def archive(self) -> list[Any]:
        """Return the current validated prefix as an archive list."""
        return [self._accepted[index] for index in sorted(self._accepted)]

    def feed(self, data: str | bytes | bytearray) -> JsonArrayReceipt:
        """Append one locally generated chunk and process the accumulated array."""
        if self._closed:
            raise RuntimeError('Cannot feed a closed JSON array stream; use revise() for a failed row')
        if isinstance(data, str):
            chunk = data
        elif isinstance(data, (bytes, bytearray, memoryview)):
            chunk = self._utf8_decoder.decode(bytes(data), final=False)
        else:
            raise TypeError(f'JSON stream chunks must be str, bytes, or bytearray, not {type(data).__name__}')
        self._buffer += chunk
        return self._update(end_of_input=False)

    def close(self) -> JsonArrayReceipt:
        """Mark the input as finished and return the explicit final receipt."""
        if self._closed and self._latest_receipt is not None:
            return self._latest_receipt
        self._closed = True
        self._buffer += self._utf8_decoder.decode(b'', final=True)
        return self._update(end_of_input=True)

    def revise(
        self,
        index: int,
        raw_record: str | bytes | bytearray,
    ) -> JsonArrayReceipt:
        """Replace an explicitly failed or pending record and revalidate it.

        The replacement must be one complete JSON value for the record at
        `index`. Earlier receipts stay available in `history`; already accepted
        prefix records are not re-appended to the archive.
        """
        if self._latest_receipt is None or self._latest_scan is None:
            raise RuntimeError('Cannot revise a stream before feeding data')
        record = next((item for item in self._latest_receipt.records if item.index == index), None)
        if record is None:
            raise IndexError(f'Unknown top-level record index: {index}')

        replacement = _coerce_text(raw_record).strip()
        end, complete, _, error = _scan_value(replacement, 0)
        trailing = _skip_whitespace(replacement, end)
        if error is not None or not complete or trailing != len(replacement):
            raise ValueError(f'Replacement for record {index} must be one complete JSON value')

        self._buffer = self._buffer[: record.start] + replacement + self._buffer[record.end :]
        return self._update(end_of_input=self._closed)

    def __enter__(self) -> JsonArrayStream[T]:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: Any) -> None:
        if not self._closed:
            self.close()

    def _validate_json(self, raw: str) -> tuple[Any, ValidationError | None]:
        try:
            return self._validator.validate_json(raw, **self._validation_options), None
        except ValidationError as error:
            return None, error

    def _update(self, *, end_of_input: bool) -> JsonArrayReceipt:
        scan = scan_json_array(self._buffer, end_of_input=end_of_input)
        self._latest_scan = scan

        previous_accepted = dict(self._accepted)
        current_accepted: dict[int, Any] = {}
        all_errors: list[dict[str, Any]] = []
        bad_indices: set[int] = set()

        validatable = [segment for segment in scan.segments if segment.confirmed and segment.lexical_complete]
        use_full_message = (
            scan.outer_closed and scan.pending is None and scan.syntax_error is None and bool(validatable)
        )

        if validatable:
            raw = self._buffer if use_full_message else _records_json(validatable)
            result, error = self._validate_json(raw)
            if error is None and isinstance(result, list):
                expected = scan.segments if use_full_message else validatable
                for segment, value in zip(expected, result, strict=False):
                    if segment.confirmed and segment.lexical_complete:
                        current_accepted[segment.index] = value
            elif error is not None:
                all_errors.extend(error.errors())
                bad_indices.update(_top_level_indices(error.errors()))
                current_accepted.update(self._accepted_prefix_before_first_bad(validatable, bad_indices))

        self._accepted = current_accepted
        added = tuple(
            (index, self._accepted[index])
            for index in sorted(current_accepted)
            if index not in previous_accepted
        )

        records = self._build_records(scan, current_accepted, bad_indices, all_errors)
        status = self._classify_status(scan, end_of_input, bad_indices, all_errors, records)
        pending = scan.pending
        receipt = JsonArrayReceipt(
            status=status,
            records=tuple(records),
            accepted=[self._accepted[index] for index in sorted(self._accepted)],
            added=added,
            pending_index=pending.index if pending is not None else None,
            unaccepted_text=pending.raw if pending is not None else '',
            pending_start=pending.start if pending is not None else None,
            pending_end=pending.end if pending is not None else None,
            closed=self._closed,
            errors=tuple(all_errors),
        )
        self._latest_receipt = receipt
        self._history.append(receipt)
        return receipt

    def _accepted_prefix_before_first_bad(
        self,
        validatable: list[_Segment],
        bad_indices: set[int],
    ) -> dict[int, Any]:
        if not bad_indices:
            good_segments = validatable
        else:
            first_bad = min(bad_indices)
            good_segments = [segment for segment in validatable if segment.index < first_bad]
        if not good_segments:
            return {}
        result, error = self._validate_json(_records_json(good_segments))
        if error is not None or not isinstance(result, list):
            return {}
        return {segment.index: value for segment, value in zip(good_segments, result, strict=False)}

    @staticmethod
    def _build_records(
        scan: _ScanResult,
        current_accepted: dict[int, Any],
        bad_indices: set[int],
        errors: list[dict[str, Any]],
    ) -> list[JsonArrayRecord]:
        records: list[JsonArrayRecord] = []
        for segment in scan.segments:
            record_errors = tuple(
                error
                for error in errors
                if isinstance(error.get('loc'), tuple) and error['loc'] and error['loc'][0] == segment.index
            )
            if segment.index in current_accepted:
                status: RecordStatus = 'accepted'
                value: Any = current_accepted[segment.index]
            elif segment.index in bad_indices:
                status = 'invalid'
                value = None
            elif not segment.lexical_complete or not segment.confirmed or segment is scan.pending:
                status = 'pending'
                value = None
            else:
                status = 'received'
                value = None
            records.append(
                JsonArrayRecord(
                    index=segment.index,
                    status=status,
                    raw=segment.raw if segment.raw != '' or segment.kind != 'empty' else None,
                    start=segment.start,
                    end=segment.end,
                    confirmed=segment.confirmed,
                    value=value,
                    errors=record_errors,
                )
            )
        return records

    @staticmethod
    def _classify_status(
        scan: _ScanResult,
        end_of_input: bool,
        bad_indices: set[int],
        errors: list[dict[str, Any]],
        records: list[JsonArrayRecord],
    ) -> ReceiptStatus:
        if scan.syntax_error is not None or any(error.get('type') == 'json_invalid' for error in errors):
            return 'syntax_error'
        if bad_indices:
            return 'invalid'
        if scan.pending is not None or any(record.status == 'pending' for record in records):
            return 'incomplete' if end_of_input else 'pending'
        if scan.outer_closed:
            return 'valid'
        return 'incomplete' if end_of_input else 'streaming'


def _records_json(segments: list[_Segment]) -> str:
    return '[' + ','.join(segment.raw for segment in segments) + ']'


def _top_level_indices(errors: list[dict[str, Any]]) -> set[int]:
    indices: set[int] = set()
    for error in errors:
        loc = error.get('loc')
        if isinstance(loc, tuple) and loc and isinstance(loc[0], int):
            indices.add(loc[0])
    return indices


def _coerce_text(data: str | bytes | bytearray | memoryview) -> str:
    if isinstance(data, str):
        return data
    if isinstance(data, memoryview):
        return bytes(data).decode('utf-8')
    if isinstance(data, (bytes, bytearray)):
        return bytes(data).decode('utf-8')
    raise TypeError(f'JSON stream chunks must be str, bytes, or bytearray, not {type(data).__name__}')

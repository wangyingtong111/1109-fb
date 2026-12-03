import json
import math
from typing import Annotated

import pytest

import pydantic
from pydantic import BeforeValidator, TypeAdapter, ValidationError
from pydantic.json_array_stream import JsonArrayReceipt, JsonArrayRecord, JsonArrayStream


def test_public_types_are_exported() -> None:
    assert pydantic.JsonArrayStream is JsonArrayStream
    assert pydantic.JsonArrayReceipt is JsonArrayReceipt
    assert pydantic.JsonArrayRecord is JsonArrayRecord


def test_partial_array_keeps_valid_prefix_and_pending_boundary() -> None:
    stream = TypeAdapter(list[int]).json_array_stream()

    receipt = stream.feed('[1,2,')

    assert isinstance(receipt, JsonArrayReceipt)
    assert receipt.status == 'pending'
    assert receipt.accepted == [1, 2]
    assert receipt.added == ((0, 1), (1, 2))
    assert receipt.accepted_indices == (0, 1)
    assert receipt.pending_index == 2
    assert receipt.unaccepted_text == ''
    assert [record.index for record in receipt.records] == [0, 1, 2]
    assert [record.status for record in receipt.records] == ['accepted', 'accepted', 'pending']
    assert stream.archive == [1, 2]

    final_receipt = stream.close()
    assert final_receipt.status == 'incomplete'
    assert final_receipt.closed is True
    assert final_receipt.accepted == [1, 2]
    assert final_receipt.pending_index == 2
    assert final_receipt.records[2].status == 'pending'
    assert stream.close() is final_receipt

    with pytest.raises(RuntimeError, match='closed JSON array stream'):
        stream.feed('3]')


def test_later_remainder_does_not_rewrite_previous_records() -> None:
    stream = TypeAdapter(list[int]).json_array_stream()
    first = stream.feed('[1,2,')

    second = stream.feed('3]')

    assert first.status == 'pending'
    assert second.status == 'valid'
    assert second.accepted == [1, 2, 3]
    assert second.added == ((2, 3),)
    assert stream.archive == [1, 2, 3]

    added_by_receipt = [item for receipt in stream.history for item in receipt.added]
    assert added_by_receipt == [(0, 1), (1, 2), (2, 3)]

    first_snapshot = stream.history[0]
    assert first_snapshot.accepted == [1, 2]
    assert first_snapshot.records[2].status == 'pending'

    final = stream.close()
    assert final.status == 'valid'
    assert final.accepted == [1, 2, 3]
    assert final.added == ()


@pytest.mark.parametrize(
    'chunks',
    [
        ['[1,', '2,', '3,', '4]'],
        ['[1,2,3,4', ']'],
        list('[1,2,3,4]'),
        [b'[1,2,', b'3,4]'],
    ],
)
def test_arbitrary_chunk_boundaries(chunks: list[str | bytes]) -> None:
    stream = TypeAdapter(list[int]).json_array_stream()
    added: list[tuple[int, int]] = []

    for chunk in chunks:
        receipt = stream.feed(chunk)
        added.extend(receipt.added)

    final = stream.close()

    assert final.status == 'valid'
    assert stream.archive == [1, 2, 3, 4]
    assert added == [(0, 1), (1, 2), (2, 3), (3, 4)]


def test_split_multibyte_utf8_bytes_are_decoded_as_one_record() -> None:
    stream = TypeAdapter(list[str]).json_array_stream()
    data = '["é"]'.encode('utf-8')
    first_byte_cut = data.index('é'.encode('utf-8')) + 1

    first = stream.feed(data[:first_byte_cut])
    assert first.status == 'pending'

    second = stream.feed(data[first_byte_cut:])
    assert second.status == 'valid'
    assert second.accepted == ['é']


def test_complete_invalid_record_reports_index_two() -> None:
    stream = TypeAdapter(list[int]).json_array_stream()

    receipt = stream.feed('[1,2,"bad"]')

    assert receipt.status == 'invalid'
    assert receipt.accepted == [1, 2]
    assert receipt.added == ((0, 1), (1, 2))
    assert receipt.invalid_index == 2
    assert receipt.pending_index is None
    assert receipt.unaccepted_text == ''

    invalid_record = receipt.records[2]
    assert isinstance(invalid_record, JsonArrayRecord)
    assert invalid_record.status == 'invalid'
    assert invalid_record.index == 2
    assert invalid_record.error_index == 2
    assert invalid_record.error_type == 'int_parsing'
    assert invalid_record.errors[0]['loc'] == (2,)
    assert invalid_record.errors[0]['input'] == 'bad'
    assert stream.archive == [1, 2]


def test_unconfirmed_last_value_is_pending_until_close() -> None:
    stream = TypeAdapter(list[int]).json_array_stream()

    receipt = stream.feed('[1,2')

    assert receipt.status == 'pending'
    assert receipt.accepted == [1]
    assert receipt.pending_index == 1
    assert receipt.unaccepted_text == '2'
    assert receipt.pending_start == 3
    assert receipt.pending_end == 4

    final = stream.close()
    assert final.status == 'incomplete'
    assert final.accepted == [1, 2]
    assert final.pending_index is None


def test_truncated_string_exposes_unaccepted_text() -> None:
    stream = TypeAdapter(list[int]).json_array_stream()

    receipt = stream.feed('[1,2,"bad')

    assert receipt.status == 'pending'
    assert receipt.accepted == [1, 2]
    assert receipt.pending_index == 2
    assert receipt.unaccepted_text == '"bad'
    assert receipt.records[2].status == 'pending'


def test_revising_failed_row_keeps_previous_valid_receipts() -> None:
    stream = TypeAdapter(list[int]).json_array_stream()
    failed = stream.feed('[1,2,"bad"]')
    closed_failed = stream.close()

    assert failed.status == 'invalid'
    assert closed_failed.status == 'invalid'

    revised = stream.revise(2, '3')

    assert revised.status == 'valid'
    assert revised.closed is True
    assert revised.accepted == [1, 2, 3]
    assert revised.added == ((2, 3),)
    assert stream.archive == [1, 2, 3]

    original_receipt = stream.history[0]
    assert original_receipt.status == 'invalid'
    assert original_receipt.accepted == [1, 2]
    assert original_receipt.records[2].status == 'invalid'
    assert original_receipt.records[2].error_type == 'int_parsing'

    assert stream.history[-1].status == 'valid'
    assert stream.history[-1].records[2].status == 'accepted'


def test_revising_an_accepted_row_recomputes_the_contiguous_prefix() -> None:
    stream = TypeAdapter(list[int]).json_array_stream()
    stream.feed('[1,2,3]')
    assert stream.archive == [1, 2, 3]

    invalid = stream.revise(1, '"bad"')
    assert invalid.status == 'invalid'
    assert invalid.accepted == [1]
    assert invalid.invalid_index == 1
    assert stream.archive == [1]

    fixed = stream.revise(1, '2')
    assert fixed.status == 'valid'
    assert fixed.accepted == [1, 2, 3]
    assert stream.archive == [1, 2, 3]


def test_revising_unknown_index_is_rejected() -> None:
    stream = TypeAdapter(list[int]).json_array_stream()
    stream.feed('[1,2]')

    with pytest.raises(IndexError, match='Unknown top-level record index: 9'):
        stream.revise(9, '3')

    with pytest.raises(ValueError, match='must be one complete JSON value'):
        stream.revise(0, '1 2')


def test_nested_list_boundary_is_not_confused_with_top_level_record() -> None:
    stream = TypeAdapter(list[list[int]]).json_array_stream()

    partial = stream.feed('[[1,2],[3,')

    assert partial.status == 'pending'
    assert partial.accepted == [[1, 2]]
    assert partial.pending_index == 1
    assert partial.records[0].raw == '[1,2]'
    assert partial.records[1].raw == '[3,'
    assert partial.records[1].status == 'pending'

    completed = stream.feed('4]]')

    assert completed.status == 'valid'
    assert completed.accepted == [[1, 2], [3, 4]]
    assert completed.added == ((1, [3, 4]),)
    assert stream.archive == [[1, 2], [3, 4]]


def test_nested_leaf_error_reports_full_location_and_outer_index() -> None:
    stream = TypeAdapter(list[list[int]]).json_array_stream()

    receipt = stream.feed('[[1,2],[3,4,"bad"]]')

    assert receipt.status == 'invalid'
    assert receipt.accepted == [[1, 2]]
    assert receipt.invalid_index == 1
    outer_record = receipt.records[1]
    assert outer_record.status == 'invalid'
    assert outer_record.errors[0]['loc'] == (1, 2)
    assert outer_record.error_type == 'int_parsing'


def test_html_and_url_are_treated_as_plain_json_strings() -> None:
    html = '<html><body><a href="https://example.com">example</a></body></html>'
    url = 'https://example.com/path'
    data = '[1,' + json.dumps(html) + ',' + json.dumps(url) + ']'

    receipt = TypeAdapter(list[int]).json_array_stream().feed(data)

    assert receipt.status == 'invalid'
    assert receipt.accepted == [1]
    assert receipt.invalid_index == 1
    assert receipt.records[1].errors[0]['input'] == html
    assert receipt.records[1].error_type == 'int_parsing'
    assert receipt.records[2].status == 'invalid'
    assert receipt.records[2].errors[0]['input'] == url
    assert receipt.records[2].error_type == 'int_parsing'


def test_invalid_array_syntax_keeps_prefix_receipts() -> None:
    stream = TypeAdapter(list[int]).json_array_stream()

    receipt = stream.feed('[1,2,]')
    assert receipt.status == 'syntax_error'
    assert receipt.accepted == [1, 2]
    assert receipt.pending_index is None

    receipt = stream.feed('x')
    assert receipt.status == 'syntax_error'
    assert receipt.accepted == [1, 2]


def test_non_finite_json_numbers_are_supported_as_nested_values() -> None:
    receipt = TypeAdapter(list[float]).json_array_stream().feed('[NaN,Infinity,-Infinity]')
    assert receipt.status == 'valid'
    assert math.isnan(receipt.accepted[0])
    assert receipt.accepted[1:] == [float('inf'), float('-inf')]


def test_complete_type_adapter_validation_behavior_remains_unchanged() -> None:
    adapter = TypeAdapter(list[int])

    assert adapter.validate_json('[1,2]') == [1, 2]
    with pytest.raises(ValidationError, match='int_parsing'):
        adapter.validate_json('[1,2,"bad"]')
    assert adapter.validate_json('[1,2,', experimental_allow_partial=True) == [1, 2]


def test_context_is_passed_to_stream_validation() -> None:
    def add_context_offset(value: int, info: pydantic.ValidationInfo) -> int:
        return value + info.context['offset']

    adapter = TypeAdapter(list[Annotated[int, BeforeValidator(add_context_offset)]])
    stream = adapter.json_array_stream(context={'offset': 10})
    receipt = stream.feed('[1,2]')

    assert receipt.status == 'valid'
    assert receipt.accepted == [11, 12]
    assert isinstance(stream, JsonArrayStream)

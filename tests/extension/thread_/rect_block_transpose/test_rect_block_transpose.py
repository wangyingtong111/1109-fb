from __future__ import absolute_import
from __future__ import print_function

import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import rect_block_transpose as rbt
import rect_block_sim as sim


def item_tuple(item):
    return item.row, item.col, item.data, item.present


def test_two_rows_three_columns_column_order():
    result = rbt.expected_column_block(
        2, 3, [10, 20, 30, 40, 50, 60])
    assert [item_tuple(item) for item in result] == [
        (0, 0, 10, True),
        (1, 0, 40, True),
        (0, 1, 20, True),
        (1, 1, 50, True),
        (0, 2, 30, True),
        (1, 2, 60, True),
    ]


def test_three_rows_two_columns_has_only_received_coordinates():
    result = rbt.expected_column_block(
        3, 2, [100, 101, 102, 103, 104, 105])
    assert [item_tuple(item) for item in result] == [
        (0, 0, 100, True),
        (1, 0, 102, True),
        (2, 0, 104, True),
        (0, 1, 101, True),
        (1, 1, 103, True),
        (2, 1, 105, True),
    ]
    assert all(0 <= item.row < 3 and 0 <= item.col < 2 for item in result)


@pytest.mark.parametrize("rows,cols", [
    (1, 1), (1, 2), (1, 7), (2, 1), (3, 1), (8, 1),
    (2, 3), (3, 2), (4, 5), (5, 4), (8, 8),
])
def test_golden_mapping_is_exact_column_major(rows, cols):
    received = [row * cols + col + 1 for row in range(rows) for col in range(cols)]
    result = rbt.expected_column_block(rows, cols, received)
    expected_coordinates = [
        (row, col) for col in range(cols) for row in range(rows)
    ]
    assert [(item.row, item.col) for item in result] == expected_coordinates
    assert all(item.present for item in result)
    assert [item.data for item in result] == [
        row * cols + col + 1 for col in range(cols) for row in range(rows)
    ]


@pytest.mark.parametrize("rows,cols,received_count", [
    (1, 5, 3),
    (5, 1, 3),
    (2, 4, 1), (2, 4, 2), (2, 4, 3),
    (4, 2, 1), (4, 2, 3), (4, 2, 5),
    (3, 3, 4), (8, 8, 63),
])
def test_short_tail_blocks_mark_missing_without_dropping_zero(
        rows, cols, received_count):
    received = [
        0 if index % 3 == 0 else (index + 1)
        for index in range(received_count)
    ]
    result = rbt.expected_column_block(rows, cols, received)

    present = [item for item in result if item.present]
    missing = [item for item in result if not item.present]
    assert len(result) == rows * cols
    assert len(present) == received_count
    assert len(missing) == rows * cols - received_count
    assert all(item.data == 0 for item in missing)

    zero_valid = [item for item in present if item.data == 0]
    assert zero_valid and all(item.present for item in zero_valid)

    for item in result:
        linear_index = item.row * cols + item.col
        assert item.present == (linear_index < received_count)


def test_duplicate_values_remain_position_sensitive():
    result = rbt.expected_column_block(2, 3, [5, 5, 7, 7, 5, 9])
    assert [item.data for item in result] == [5, 7, 5, 5, 7, 9]
    assert [(item.row, item.col) for item in result] == [
        (0, 0), (1, 0), (0, 1), (1, 1), (0, 2), (1, 2)]


def test_rtl_comprehensive_backpressure_and_dynamic_blocks():
    output = sim.run_rtl(sim.SCENARIOS, ready_mode="pattern",
                          block_capacity=2)
    assert "RECT_BLOCK_TRANSPOSE_RESULT PASS" in output
    assert "MISMATCH" not in output
    assert "ERROR" not in output


@pytest.mark.parametrize("block_capacity", [1, 2, 4])
def test_rtl_prompt_shapes_with_pause(block_capacity):
    scenarios = [
        (2, 3, [10, 20, 30, 40, 50, 60]),
        (3, 2, [100, 101, 102, 103, 104, 105]),
        (1, 5, [7, 0, 9, 0, 11]),
        (5, 1, [1, 0, 2, 3, 0]),
        (1, 5, [7, 0, 9]),
        (5, 1, [1, 0, 2]),
        (2, 4, [1, 2, 3]),
        (4, 2, [10, 20, 30, 40, 50]),
        (1, 1, [0]),
        (1, 1, [123]),
    ]
    output = sim.run_rtl(
        scenarios, ready_mode="pause", block_capacity=block_capacity,
        pause_cycles=25)
    assert "RECT_BLOCK_TRANSPOSE_RESULT PASS" in output
    assert "MISMATCH" not in output
    assert "ERROR" not in output


def test_rtl_eight_by_eight_latency_bound():
    values = [(row * 8 + col) % 17 for row in range(8) for col in range(8)]
    output = sim.run_rtl(
        [(8, 8, values)], ready_mode="ready", measure_timing=True)
    assert "RECT_BLOCK_TRANSPOSE_RESULT PASS" in output
    match = re.search(r"delta_cycles=([0-9]+(?:\.[0-9]+)?)", output)
    assert match is not None
    assert float(match.group(1)) <= 2 * 8 * 8

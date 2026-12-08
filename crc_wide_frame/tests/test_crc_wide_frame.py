from __future__ import annotations

import random

from crc_reference import (
    CONFIGS,
    check_reference_implementations,
    crc_bitwise,
    crc_table,
    pack_lane_word,
)
from scenario import (
    DATA_BYTES,
    build_scenario,
    format_result_crc,
    model_cycles,
    update_wide_word,
)


def test_independent_references_match_known_catalogue_checks() -> None:
    check_reference_implementations()
    sample = b"123456789"
    assert crc_bitwise(CONFIGS["crc16_arc"], sample) == 0xBB3D
    assert crc_table(CONFIGS["crc16_arc"], sample) == 0xBB3D
    assert crc_bitwise(CONFIGS["crc16_ccitt_false"], sample) == 0x29B1
    assert crc_table(CONFIGS["crc16_ccitt_false"], sample) == 0x29B1


def test_scenario_covers_required_boundary_cases() -> None:
    scenario = build_scenario()
    by_label = {frame.label: frame for frame in scenario.frames}

    assert by_label["empty_after_long_stopwait"].payload == b""
    assert by_label["adjacent_empty_after_long"].payload == b""
    assert by_label["last_word_one_byte_stopwait"].payload == b"\xA5"
    assert by_label["adjacent_one_byte"].payload == b"\xC3"
    assert by_label["exact_full_word"].payload == bytes([0x10, 0x20, 0x30, 0x40])
    assert len(by_label["long_8b_full_words_stopwait"].payload) == 8
    assert any(frame.stop_and_wait for frame in scenario.frames)
    assert any(
        frame.label == "adjacent_long_tail2"
        and scenario.frames[frame.sequence].label == "adjacent_one_byte"
        for frame in scenario.frames
    )


def test_cycle_model_emits_independent_frame_crcs() -> None:
    scenario = build_scenario()
    for config in CONFIGS.values():
        states, events = model_cycles(scenario.commands, config)
        assert len(states) == 256
        assert len(events) == len(scenario.frames) == 9
        for frame, event in zip(scenario.frames, events):
            expected = crc_bitwise(config, frame.payload)
            assert crc_table(config, frame.payload) == expected
            assert event.sequence == frame.sequence
            assert event.frame_id == frame.frame_id
            assert event.cycle == frame.completion_cycle
            assert event.crc == expected
            assert event.empty is (len(frame.payload) == 0)


def test_random_wide_word_tail_packing_matches_byte_reference() -> None:
    rng = random.Random(20261209)
    lengths = list(range(41)) + [rng.randrange(0, 256) for _ in range(100)]
    for config in CONFIGS.values():
        for length in lengths:
            payload = bytes(rng.randrange(256) for _ in range(length))
            crc_state = config.initial
            offset = 0
            while offset < length:
                word, valid_count = pack_lane_word(payload, offset, DATA_BYTES)
                crc_state = update_wide_word(
                    config, crc_state, word, valid_count
                )
                offset += valid_count
            assert format_result_crc(config, crc_state) == crc_bitwise(
                config, payload
            )

# amaranth: UnusedElaboratable=no

import random
import unittest

from amaranth.lib.event_counter import EventCounter, SnapshotCounter, SnapshotEventCounter

from tests.event_counter_verification import (
    CONFIGS,
    Config,
    ScenarioBuilder,
    assert_records_match,
    build_scenarios,
    golden_run,
    run_amaranth,
    validate_narrative,
)


class EventCounterTestCase(unittest.TestCase):
    def test_aliases_and_segment_count(self):
        dut = SnapshotEventCounter(16, read_width=4)
        self.assertIs(EventCounter, SnapshotEventCounter)
        self.assertIs(SnapshotCounter, SnapshotEventCounter)
        self.assertEqual(dut.segments, 4)
        self.assertIs(dut.snapshot, dut.snapshot_req)
        self.assertIs(dut.addr, dut.read_addr)
        self.assertIs(dut.rdata, dut.read_data)
        self.assertIs(dut.read_ready, dut.read_valid)
        self.assertIs(dut.rack, dut.read_ack)

    def test_parameter_validation(self):
        with self.assertRaisesRegex(TypeError, "width"):
            SnapshotEventCounter(0)
        with self.assertRaisesRegex(ValueError, "read_width"):
            SnapshotEventCounter(8, read_width=9)
        with self.assertRaisesRegex(ValueError, "init"):
            SnapshotEventCounter(4, init=16)
        with self.assertRaisesRegex(TypeError, "round_width"):
            SnapshotEventCounter(8, round_width=0)

    def test_all_named_waveform_scenarios(self):
        for config in CONFIGS:
            with self.subTest(config=config.name):
                for scenario in build_scenarios(config):
                    golden, golden_accepts = golden_run(scenario.rows, config)
                    records, accepts = run_amaranth(scenario.rows, config)
                    assert_records_match(records, golden)
                    self.assertEqual(
                        [
                            {"cycle": item["cycle"], "addr": item["addr"], "data": item["data"]}
                            for item in accepts
                        ],
                        [
                            {"cycle": item["cycle"], "addr": item["addr"], "data": item["data"]}
                            for item in golden_accepts
                        ],
                    )
                    validate_narrative(config, scenario, records, accepts)

    def test_random_cycle_streams_match_reference(self):
        config = CONFIGS[0]
        rng = random.Random(74951)
        builder = ScenarioBuilder(config)
        builder.reset(3)
        for _ in range(400):
            builder.add(
                rst=rng.choice([0, 0, 0, 1]),
                event=rng.randrange(2),
                clear=rng.randrange(2),
                snapshot_req=rng.randrange(2),
                read_en=rng.randrange(2),
                addr=rng.randrange(config.segments),
            )

        golden, _ = golden_run(builder.rows, config)
        records, _ = run_amaranth(builder.rows, config)
        assert_records_match(records, golden)

    def test_uneven_segments_and_extreme_widths(self):
        configs = [
            Config(name="one_bit_one_segment", width=1, read_width=1, round_width=1),
            Config(name="two_by_one", width=2, read_width=1, round_width=1),
            Config(name="three_by_two", width=3, read_width=2, round_width=2),
            Config(name="seven_by_three", width=7, read_width=3, round_width=3),
            Config(name="eight_by_three_padded", width=8, read_width=3, round_width=2),
            Config(name="fifteen_by_four", width=15, read_width=4, round_width=3),
            Config(name="twelve_by_five_padded", width=12, read_width=5, round_width=2),
        ]
        rng = random.Random(7495103)
        for config in configs:
            with self.subTest(config=config.name):
                builder = ScenarioBuilder(config)
                builder.reset(2)
                for _ in range(120):
                    builder.add(
                        rst=rng.choice([0, 0, 0, 1]),
                        event=rng.randrange(2),
                        clear=rng.randrange(2),
                        snapshot_req=rng.randrange(2),
                        read_en=rng.randrange(2),
                        addr=rng.randrange(config.segments),
                    )

                golden, golden_accepts = golden_run(builder.rows, config)
                records, accepts = run_amaranth(builder.rows, config)
                assert_records_match(records, golden)
                self.assertEqual(
                    [
                        {"cycle": item["cycle"], "addr": item["addr"], "data": item["data"]}
                        for item in accepts
                    ],
                    [
                        {"cycle": item["cycle"], "addr": item["addr"], "data": item["data"]}
                        for item in golden_accepts
                    ],
                )

    def test_plain_event_path_has_one_cycle_throughput(self):
        config = Config(
            name="throughput_4x2", width=4, read_width=2, round_width=1
        )
        builder = ScenarioBuilder(config)
        builder.reset(2)
        builder.events(12)

        records, accepts = run_amaranth(builder.rows, config)
        self.assertEqual(accepts, [])
        event_records = records[2:]
        self.assertEqual([record["count"] for record in event_records],
                         [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])
        self.assertTrue(all(record["snapshot_valid"] == 0 for record in records))


if __name__ == "__main__":
    unittest.main()

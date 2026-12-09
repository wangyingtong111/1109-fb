import json
import random
import tempfile
import time
import unittest
from pathlib import Path

from sampling_order import (
    MAX_EVIDENCE_BYTES,
    SamplingRecord,
    build_contract_catalog,
    build_mutation_catalog,
    buggy_reverse_equal_key_sort,
    insert_sorted_record,
    main,
    run_contract_suite,
    run_mutation_control,
    stable_sort_records,
    verify_contract,
)


class StableSortTests(unittest.TestCase):
    def test_empty_input(self) -> None:
        self.assertEqual(stable_sort_records([]), [])

    def test_same_key_and_value_distinct_ids_keep_insertion_order(self) -> None:
        older = SamplingRecord("ID-001", "shared", {"reading": 1})
        newer = SamplingRecord("ID-002", "shared", {"reading": 1})

        ordered = stable_sort_records([older, newer])

        self.assertEqual([record.record_id for record in ordered], ["ID-001", "ID-002"])
        self.assertIs(ordered[0], older)
        self.assertIs(ordered[1], newer)

    def test_distinct_keys_remain_sorted_by_key(self) -> None:
        records = [
            SamplingRecord(f"R-{index:02d}", f"key-{index:02d}", index)
            for index in range(10)
        ]
        source = [records[7], records[0], records[9], records[2], records[5]]
        source.extend(records[index] for index in (1, 3, 4, 6, 8))

        ordered = stable_sort_records(source)

        self.assertEqual(
            [record.sort_key for record in ordered],
            [f"key-{index:02d}" for index in range(10)],
        )
        self.assertEqual(
            [record.record_id for record in ordered],
            [f"R-{index:02d}" for index in range(10)],
        )

    def test_many_equal_keys_preserve_all_identifiers(self) -> None:
        records = [
            SamplingRecord(f"R-{index:03d}", "shared", index)
            for index in range(100)
        ]

        ordered = stable_sort_records(records)

        self.assertEqual([record.record_id for record in ordered], [
            f"R-{index:03d}" for index in range(100)
        ])

    def test_insert_after_existing_equal_key_group(self) -> None:
        records = [
            SamplingRecord("OLD", 10, 1),
            SamplingRecord("MIDDLE", 10, 2),
            SamplingRecord("LATER-KEY", 20, 3),
        ]
        inserted = SamplingRecord("NEW", 10, 4)

        insert_sorted_record(records, inserted)

        self.assertEqual(
            [record.record_id for record in records],
            ["OLD", "MIDDLE", "NEW", "LATER-KEY"],
        )

        insert_sorted_record(records, SamplingRecord("LOW", 0, 0))
        self.assertEqual(records[0].record_id, "LOW")

    def test_randomized_groups_share_same_contract(self) -> None:
        rng = random.Random(76953)
        for seed in range(40):
            size = rng.randrange(0, 80)
            key_count = rng.randrange(1, 8)
            source = [
                SamplingRecord(
                    f"R-{seed:02d}-{index:04d}",
                    rng.randrange(key_count),
                    rng.randrange(1000),
                )
                for index in range(size)
            ]
            rng.shuffle(source)

            ordered = stable_sort_records(source)
            expected = sorted(source, key=lambda record: record.sort_key)

            self.assertEqual(
                [record.record_id for record in ordered],
                [record.record_id for record in expected],
                seed,
            )
            report = verify_contract(f"random-{seed}", source, ordered)
            self.assertTrue(report.ok, (seed, report.to_dict()))


class ContractVerificationTests(unittest.TestCase):
    def test_correct_result_satisfies_all_contracts(self) -> None:
        source = [
            SamplingRecord("A-2", "same", 2),
            SamplingRecord("A-1", "same", 1),
            SamplingRecord("B-1", "other", 3),
        ]

        report = verify_contract("correct", source, stable_sort_records(source))

        self.assertTrue(report.ok, [finding.to_dict() for finding in report.findings])
        self.assertTrue(report.permutation_ok)
        self.assertTrue(report.key_order_ok)
        self.assertTrue(report.tie_order_ok)

    def test_swapped_equal_key_passes_permutation_but_fails_order_independently(self) -> None:
        older = SamplingRecord("ID-001", "shared", {"reading": 1})
        newer = SamplingRecord("ID-002", "shared", {"reading": 1})
        swapped = [newer, older]

        report = verify_contract("swapped", [older, newer], swapped)

        self.assertTrue(report.permutation_ok)
        self.assertTrue(report.identifier_ok)
        self.assertTrue(report.key_order_ok)
        self.assertFalse(report.tie_order_ok)
        self.assertFalse(report.ok)

        codes = [finding.code for finding in report.findings]
        self.assertIn("same_key_order_violation", codes)
        order_finding = next(
            finding for finding in report.findings
            if finding.code == "same_key_order_violation"
        )
        self.assertEqual(order_finding.details["actual_ids"], ["ID-002", "ID-001"])
        self.assertEqual(
            order_finding.details["expected_source_ids"], ["ID-001", "ID-002"]
        )

    def test_replaced_identity_fails_multiset_contract(self) -> None:
        older = SamplingRecord("ID-001", "shared", {"reading": 1})
        newer = SamplingRecord("ID-002", "shared", {"reading": 1})
        replacement = SamplingRecord("ID-999", "shared", {"reading": 1})

        report = verify_contract("replaced", [older, newer], [older, replacement])

        self.assertFalse(report.permutation_ok)
        self.assertFalse(report.ok)
        self.assertIn(
            "element_multiset_mismatch",
            [finding.code for finding in report.findings],
        )

    def test_key_order_failure_is_reported_separately(self) -> None:
        source = [
            SamplingRecord("R-2", "key-2", 2),
            SamplingRecord("R-1", "key-1", 1),
        ]
        bad_output = [source[0], source[1]]

        report = verify_contract("bad-key", source, bad_output)

        self.assertTrue(report.permutation_ok)
        self.assertTrue(report.tie_order_ok)
        self.assertFalse(report.key_order_ok)
        self.assertIn(
            "sort_key_order_violation",
            [finding.code for finding in report.findings],
        )

    def test_empty_segment_is_valid(self) -> None:
        report = verify_contract("empty", [], [])

        self.assertTrue(report.ok, report.findings)
        self.assertEqual((report.source_count, report.output_count), (0, 0))


class SuiteAndBatchTests(unittest.TestCase):
    def test_catalog_contains_empty_varied_groups_and_exactly_200_records(self) -> None:
        catalog = build_contract_catalog()

        self.assertEqual(sum(len(records) for records in catalog.values()), 200)
        self.assertEqual(catalog["empty_input"], [])
        self.assertGreater(len(catalog["same_key_many"]), 32)
        self.assertGreater(len(catalog["mixed_duplicate_keys"]), 64)
        bucket_counts = {
            record.group for record in catalog["mixed_duplicate_keys"]
        }
        self.assertEqual(len(bucket_counts), 7)

        report = run_contract_suite(catalog)

        self.assertEqual(report.total_records, 200)
        self.assertTrue(report.ok, report.to_dict())

    def test_one_failed_group_does_not_block_other_group_conclusions(self) -> None:
        mutation = run_mutation_control()

        self.assertTrue(mutation["detected"], mutation)
        self.assertEqual(mutation["failed_groups"], ["same_key_failure"])
        self.assertEqual(
            mutation["passed_groups"],
            ["empty_control", "distinct_key_control", "other_distinct_control"],
        )
        self.assertTrue(mutation["permutation_remained_in_failed_group"])
        failed_report = next(
            report for report in mutation["reports"]
            if report["group"] == "same_key_failure"
        )
        order_finding = next(
            finding for finding in failed_report["findings"]
            if finding["code"] == "same_key_order_violation"
        )
        self.assertEqual(
            order_finding["details"]["actual_ids"], ["BAD-002", "BAD-001"]
        )
        self.assertEqual(
            order_finding["details"]["expected_source_ids"], ["BAD-001", "BAD-002"]
        )

        suite = run_contract_suite(
            build_mutation_catalog(), sorter=buggy_reverse_equal_key_sort
        )
        statuses = {group.group: group.ok for group in suite.groups}

        self.assertEqual(
            set(statuses),
            {
                "empty_control",
                "distinct_key_control",
                "same_key_failure",
                "other_distinct_control",
            },
        )
        self.assertFalse(statuses["same_key_failure"])
        self.assertTrue(statuses["empty_control"])
        self.assertTrue(statuses["distinct_key_control"])
        self.assertTrue(statuses["other_distinct_control"])

    def test_200_record_batch_meets_time_and_evidence_limits(self) -> None:
        started = time.perf_counter()
        report = run_contract_suite()
        elapsed = time.perf_counter() - started
        payload = json.dumps(
            report.to_dict(), ensure_ascii=False, indent=2
        ).encode("utf-8")

        self.assertLess(elapsed, 15.0)
        self.assertLessEqual(len(payload), MAX_EVIDENCE_BYTES)
        self.assertTrue(report.ok)

    def test_cli_writes_and_confirms_published_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            evidence_path = Path(temporary_directory) / "report.json"

            write_exit_code = main(["--output", str(evidence_path)])
            self.assertEqual(write_exit_code, 0)

            published = json.loads(evidence_path.read_text(encoding="utf-8"))
            self.assertEqual(published["summary"]["total_records"], 200)
            self.assertTrue(published["ok"])
            self.assertLessEqual(evidence_path.stat().st_size, MAX_EVIDENCE_BYTES)

            check_exit_code = main(
                ["--check-published", "--output", str(evidence_path)]
            )
            self.assertEqual(check_exit_code, 0)

    def test_cli_accepts_external_grouped_json_batch(self) -> None:
        batch = {
            "groups": {
                "empty": [],
                "same_key_pair": [
                    {
                        "record_id": "EXT-001",
                        "sort_key": "shared",
                        "value": {"probe": 1},
                    },
                    {
                        "record_id": "EXT-002",
                        "sort_key": "shared",
                        "value": {"probe": 1},
                    },
                ],
                "varied": [
                    {"record_id": f"EXT-{index:03d}", "sort_key": index % 3}
                    for index in range(12)
                ],
            }
        }
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            input_path = directory / "batch.json"
            evidence_path = directory / "external-report.json"
            input_path.write_text(json.dumps(batch), encoding="utf-8")

            exit_code = main(
                [
                    "--input",
                    str(input_path),
                    "--output",
                    str(evidence_path),
                ]
            )

            self.assertEqual(exit_code, 0)
            report = json.loads(evidence_path.read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["total_records"], 14)
            self.assertTrue(report["ok"])
            group_names = [group["group"] for group in report["groups"]]
            self.assertEqual(group_names, ["empty", "same_key_pair", "varied"])

            check_exit_code = main(
                [
                    "--check-published",
                    "--input",
                    str(input_path),
                    "--output",
                    str(evidence_path),
                ]
            )
            self.assertEqual(check_exit_code, 0)


if __name__ == "__main__":
    unittest.main()

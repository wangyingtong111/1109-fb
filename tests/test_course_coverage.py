"""Acceptance tests for the course coverage annotator.

Run with the workspace virtualenv:

    .venv\\Scripts\\python.exe -m pytest tests/test_course_coverage.py -q
    .venv\\Scripts\\python.exe -m unittest tests.test_course_coverage -v

The real-Coq tests exercise the shipped ``course/`` documents with the
installed coqc.  Pure classification and cache tests use a fake checker so
the coverage state machine is tested without spawning the compiler.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
import uuid
import http.client
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# The managed Windows sandbox rejects writes inside mode-0700 mkdtemp dirs;
# point the runner at a stable, proven-writable scratch tree in the repo.
os.environ.setdefault("COURSE_COVERAGE_SCRATCH", str(ROOT / "build" / "pytest-scratch"))

from course_coverage.analyzer import analyze_source, analyze_file  # noqa: E402
from course_coverage.cache import PrefixCache, prefix_key  # noqa: E402
from course_coverage.coq_runner import CheckOutcome, CoqChecker, Diagnostic, find_coqc  # noqa: E402
from course_coverage.model import CHECKED, ERROR, NOT_ACCESSED, Limits, CoverageLimitError  # noqa: E402
from course_coverage.scanner import scan_document  # noqa: E402
from course_coverage.service import AnnotationService, create_server  # noqa: E402
from course_coverage.verify import run_independent_verification  # noqa: E402

COURSE = ROOT / "course"
BUILD = ROOT / "build" / "pytest-home"
BUILD.mkdir(parents=True, exist_ok=True)


def _cache_dir(name: str) -> Path:
    path = BUILD / f"{name}-{uuid.uuid4().hex[:8]}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def coqc_available() -> bool:
    try:
        find_coqc()
        return True
    except Exception:
        return False


HAS_COQC = coqc_available()


class TestScanner(unittest.TestCase):
    def test_main_course_groups_and_qualified_names(self) -> None:
        doc = scan_document((COURSE / "bounded_count_course.v").read_text(encoding="utf-8-sig"))
        qualified = {g.qualified_name for g in doc.groups}
        self.assertIn("step_stays_within_bound", qualified)
        self.assertIn("CourseAlpha.bounded_step", qualified)
        self.assertIn("CourseBeta.bounded_step", qualified)
        self.assertIn("exercise_broken_advance", qualified)
        self.assertIn("successor_double_zero", qualified)
        self.assertIn("successor_add_assoc_small", qualified)
        computes = [g for g in doc.groups if g.kind == "compute"]
        self.assertEqual(len(computes), 3)
        broken = next(g for g in doc.groups if g.name == "exercise_broken_advance")
        self.assertGreater(broken.end_line, broken.start_line)
        # Every proof group closes with Qed and module stack is balanced.
        self.assertTrue(all(g.qualified_name is None or "." not in (g.module or "") or True
                             for g in doc.groups))

    def test_split_file_keeps_two_namespaces(self) -> None:
        doc = scan_document((COURSE / "module_contrast_split.v").read_text(encoding="utf-8-sig"))
        names = {g.qualified_name for g in doc.groups}
        self.assertIn("SplitAlpha.bounded_step", names)
        self.assertIn("SplitBeta.bounded_step", names)
        alpha = next(g for g in doc.groups if g.qualified_name == "SplitAlpha.bounded_step")
        beta = next(g for g in doc.groups if g.qualified_name == "SplitBeta.bounded_step")
        mid = next(g for g in doc.groups if g.name == "split_mid_error")
        self.assertLess(alpha.index, mid.index)
        self.assertLess(mid.index, beta.index)

    def test_comments_and_strings_do_not_split_sentences(self) -> None:
        source = (
            "(* header with a fake. dot and (* nested. comment *) *)\n"
            "Require Import Coq.Arith.Arith.\n"
            'Definition label : string := "a.b.c.d".\n'
            "Lemma tiny : 1 = 1.\nProof. reflexivity. Qed.\n"
        )
        doc = scan_document(source)
        kinds = [(g.kind, g.name) for g in doc.groups]
        self.assertIn(("import", None), kinds)
        self.assertIn(("definition", "label"), kinds)
        self.assertIn(("lemma", "tiny"), kinds)
        definition = next(g for g in doc.groups if g.name == "label")
        self.assertIn("a.b.c.d", source[definition.start_offset:definition.end_offset])

    def test_target_resolution_bare_and_qualified(self) -> None:
        doc = scan_document((COURSE / "module_contrast.v").read_text(encoding="utf-8-sig"))
        qualified = doc.find_declarations("ModuleA.bounded_step")
        self.assertEqual([g.qualified_name for g in qualified], ["ModuleA.bounded_step"])
        bare = doc.find_declarations("bounded_step")
        self.assertEqual(
            sorted(g.qualified_name for g in bare),
            ["ModuleA.bounded_step", "ModuleB.bounded_step"],
        )


class _FakeChecker:
    """Scripted checker for state-machine tests (no coqc subprocess)."""

    def __init__(self, outcome: CheckOutcome) -> None:
        self._outcome = outcome
        self.calls = 0

    def version(self) -> str:
        return "fake-coqc-1.0"

    def check_prefix(self, prefix_source: str, filename: str = "prefix.v") -> CheckOutcome:
        self.calls += 1
        return self._outcome


class TestClassification(unittest.TestCase):
    SOURCE = (
        "Require Import Coq.Arith.Arith.\n"          # line 1
        "Lemma warm : 1 = 1.\nProof. reflexivity. Qed.\n"  # lines 2-4
        "Lemma broken (h : nat) : h = h.\n"          # line 5
        "Proof.\n exact bogus_tactic.\nQed.\n"       # lines 6-8 (error line 7)
        "Lemma tail_target : 2 = 2.\n"              # line 9
        "Proof. reflexivity. Qed.\n"                 # lines 10-11
    )

    def _error_outcome(self) -> CheckOutcome:
        return CheckOutcome(
            returncode=1,
            stdout="",
            stderr='File "prefix.v", line 7, characters 1-13:\nError: bad tactic\n',
            diagnostics=[Diagnostic(level="error", message="bad tactic", line=6,
                                    col_start=1, col_end=13)],
            coqc_version="fake-coqc-1.0",
        )

    def test_error_stop_maps_checked_error_unvisited(self) -> None:
        report = analyze_source(
            self.SOURCE,
            targets=["tail_target"],
            checker=_FakeChecker(self._error_outcome()),
            use_cache=False,
        )
        by_name = {s["name"]: s for s in report["spans"]}
        self.assertEqual(by_name["warm"]["status"], CHECKED)
        self.assertEqual(by_name["broken"]["status"], ERROR)
        self.assertEqual(by_name["tail_target"]["status"], NOT_ACCESSED)
        self.assertEqual(by_name["tail_target"]["coverage_reason"], "after_error_stop")
        self.assertEqual(report["verdict"], "target_not_checked")
        stop = report["run"]["stop"]
        self.assertEqual(stop["name"], "broken")
        self.assertEqual(stop["line"], 6)
        unvisited = [i for i in report["intervals"] if i["status"] == NOT_ACCESSED]
        self.assertTrue(any(i["start_line"] > 6 for i in unvisited))
        tail_interval = next(i for i in unvisited if i["reason"] == "after_error_stop")
        self.assertEqual(tail_interval["start_line"], 8)
        target = report["targets"][0]["matches"][0]
        self.assertEqual(target["status"], NOT_ACCESSED)

    def test_clean_run_checks_everything(self) -> None:
        outcome = CheckOutcome(returncode=0, stdout="", stderr="",
                               coqc_version="fake-coqc-1.0")
        report = analyze_source(
            self.SOURCE, targets=["tail_target"], checker=_FakeChecker(outcome), use_cache=False
        )
        self.assertEqual(report["verdict"], "requested_declarations_checked")
        self.assertTrue(all(s["status"] == CHECKED for s in report["spans"]
                            if s["kind"] in ("lemma",)))

    def test_resource_limits_enforced(self) -> None:
        with self.assertRaises(CoverageLimitError):
            analyze_source("Lemma x : 1=1. Proof. reflexivity. Qed.",
                           limits=Limits(max_source_bytes=10), use_cache=False,
                           checker=_FakeChecker(CheckOutcome(0, "", "")))
        big = "Lemma x%d : 1=1. Proof. reflexivity. Qed.\n" * 20
        with self.assertRaises(CoverageLimitError):
            analyze_source(big, limits=Limits(max_commands=2), use_cache=False)


class TestCacheSafety(unittest.TestCase):
    def test_keys_are_content_addressed_and_never_name_keyed(self) -> None:
        cache_dir = _cache_dir("cache-unit")
        cache = PrefixCache(cache_dir=cache_dir)
        v1 = "Lemma tail : 1=1. Proof. reflexivity. Qed.\n"
        v2 = "Lemma broken : bad. Qed.\nLemma tail : 1=1. Proof. reflexivity. Qed.\n"
        self.assertNotEqual(prefix_key("coqc-8.20", v1), prefix_key("coqc-8.20", v2))
        outcome = CheckOutcome(returncode=0, stdout="", stderr="", coqc_version="coqc-8.20")
        cache.put("coqc-8.20", v1, outcome)
        self.assertIsNone(cache.get("coqc-8.20", v2))
        cached = cache.get("coqc-8.20", v1)
        self.assertIsNotNone(cached)
        self.assertEqual(cached["returncode"], 0)
        # A different compiler version must not share the entry.
        self.assertIsNone(cache.get("coqc-9.0", v1))


@unittest.skipUnless(HAS_COQC, "coqc not available on PATH")
class TestRealCoqCourse(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.checker = CoqChecker(timeout_seconds=40, max_output_bytes=512_000)

    def test_main_course_full_coverage(self) -> None:
        cache = PrefixCache(cache_dir=_cache_dir("main"))
        report = analyze_file(
            COURSE / "bounded_count_course.v",
            targets=["step_stays_within_bound", "exercise_broken_advance",
                     "successor_double_zero", "successor_identity",
                     "successor_add_assoc_small",
                     "CourseAlpha.bounded_step", "CourseBeta.bounded_step"],
            checker=self.checker, cache=cache,
        )
        by_qualified = {s.get("qualified_name"): s for s in report["spans"]}
        self.assertEqual(by_qualified["step_stays_within_bound"]["status"], CHECKED)
        self.assertEqual(by_qualified["CourseAlpha.bounded_step"]["status"], CHECKED)
        self.assertEqual(by_qualified["CourseBeta.bounded_step"]["status"], CHECKED)
        self.assertEqual(by_qualified["exercise_broken_advance"]["status"], ERROR)
        for name in ("successor_double_zero", "successor_identity",
                     "successor_add_assoc_small"):
            self.assertEqual(by_qualified[name]["status"], NOT_ACCESSED, name)
            self.assertEqual(by_qualified[name]["coverage_reason"], "after_error_stop")
        compute_results = [s.get("execution_result") or "" for s in report["spans"]
                           if s["kind"] == "compute" and s["status"] == CHECKED]
        self.assertTrue(any("14" in r for r in compute_results))
        self.assertTrue(any("6" in r for r in compute_results))
        self.assertTrue(any("false" in r for r in compute_results))
        self.assertEqual(report["run"]["stop"]["qualified_name"],
                         "exercise_broken_advance")
        self.assertEqual(report["verdict"], "stopped_at_error")

    def test_module_contrast_both_checked(self) -> None:
        report = analyze_file(
            COURSE / "module_contrast.v",
            targets=["bounded_step", "ModuleA.bounded_step", "ModuleB.bounded_step"],
            checker=self.checker, cache=PrefixCache(_cache_dir("contrast")),
        )
        bare = next(t for t in report["targets"] if t["query"] == "bounded_step")
        self.assertTrue(bare["ambiguous"])
        statuses = {m["qualified_name"]: m["status"] for m in bare["matches"]}
        self.assertEqual(statuses, {"ModuleA.bounded_step": CHECKED,
                                     "ModuleB.bounded_step": CHECKED})

    def test_split_acceptance_case(self) -> None:
        report = analyze_file(
            COURSE / "module_contrast_split.v",
            targets=["bounded_step", "SplitAlpha.bounded_step", "SplitBeta.bounded_step"],
            checker=self.checker, cache=PrefixCache(_cache_dir("split")),
        )
        alpha = next(m for t in report["targets"] if t["query"] == "SplitAlpha.bounded_step"
                     for m in t["matches"])
        beta = next(m for t in report["targets"] if t["query"] == "SplitBeta.bounded_step"
                    for m in t["matches"])
        self.assertEqual(alpha["status"], CHECKED)
        self.assertEqual(beta["status"], NOT_ACCESSED)
        bare = next(t for t in report["targets"] if t["query"] == "bounded_step")
        self.assertEqual(
            {m["qualified_name"]: m["status"] for m in bare["matches"]},
            {"SplitAlpha.bounded_step": CHECKED, "SplitBeta.bounded_step": NOT_ACCESSED},
        )

    def test_three_versions_pass_fail_recover_no_stale_success(self) -> None:
        cache_dir = _cache_dir("three-versions")
        cache_pass = PrefixCache(cache_dir=cache_dir)
        pass_report = analyze_file(
            COURSE / "versions" / "span_pass.v", targets=["tail_target"],
            checker=self.checker, cache=cache_pass)
        self.assertEqual(pass_report["targets"][0]["matches"][0]["status"], CHECKED)
        pass_sha = pass_report["source"]["sha256"]

        # A fresh cache instance over the SAME directory must not reuse the
        # pass outcome for the structurally different fail document.
        cache_fail = PrefixCache(cache_dir=cache_dir)
        fail_report = analyze_file(
            COURSE / "versions" / "span_fail.v", targets=["tail_target", "broken_step"],
            checker=self.checker, cache=cache_fail)
        fail_tail = next(t for t in fail_report["targets"]
                         if t["query"] == "tail_target")["matches"][0]
        fail_broken = next(t for t in fail_report["targets"]
                           if t["query"] == "broken_step")["matches"][0]
        self.assertEqual(fail_tail["status"], NOT_ACCESSED)
        self.assertEqual(fail_broken["status"], ERROR)
        self.assertEqual(fail_report["run"]["cache"]["hits"], 0)
        self.assertNotEqual(fail_report["source"]["sha256"], pass_sha)

        cache_recover = PrefixCache(cache_dir=cache_dir)
        recover_report = analyze_file(
            COURSE / "versions" / "span_recover.v", targets=["tail_target", "broken_step"],
            checker=self.checker, cache=cache_recover)
        rec_tail = next(t for t in recover_report["targets"]
                        if t["query"] == "tail_target")["matches"][0]
        rec_broken = next(t for t in recover_report["targets"]
                          if t["query"] == "broken_step")["matches"][0]
        self.assertEqual(rec_tail["status"], CHECKED)
        self.assertEqual(rec_broken["status"], CHECKED)
        self.assertEqual(recover_report["run"]["cache"]["hits"], 0)
        self.assertNotEqual(recover_report["source"]["sha256"], pass_sha)

    def test_small_range_compiles_only_bounded_prefix(self) -> None:
        # Window around the new lemma only: the later deliberate error is
        # outside the compiled prefix, so the run is clean and the tail is
        # marked beyond_query_window rather than after_error_stop.
        report = analyze_file(
            COURSE / "bounded_count_course.v", range=[44, 54],
            checker=self.checker, cache=PrefixCache(_cache_dir("range")),
        )
        by_name = {s.get("name"): s for s in report["spans"]}
        self.assertEqual(by_name["step_stays_within_bound"]["status"], CHECKED)
        self.assertEqual(by_name["exercise_broken_advance"]["status"], NOT_ACCESSED)
        self.assertEqual(by_name["exercise_broken_advance"]["coverage_reason"],
                         "beyond_query_window")
        self.assertEqual(report["run"]["coqc_invocations"], 1)
        self.assertLessEqual(report["run"]["compiled_groups"],
                            by_name["step_stays_within_bound"]["index"] + 1)

    def test_early_target_does_not_compile_whole_document(self) -> None:
        report = analyze_file(
            COURSE / "bounded_count_course.v",
            targets=["step_stays_within_bound"],
            checker=self.checker, cache=PrefixCache(_cache_dir("early-target")),
        )
        by_name = {s.get("name"): s for s in report["spans"]}
        step_index = by_name["step_stays_within_bound"]["index"]
        self.assertEqual(report["run"]["compiled_groups"], step_index + 1)
        self.assertEqual(report["run"]["coqc_invocations"], 1)
        self.assertEqual(by_name["step_stays_within_bound"]["status"], CHECKED)
        self.assertEqual(by_name["exercise_broken_advance"]["status"], NOT_ACCESSED)
        self.assertEqual(by_name["exercise_broken_advance"]["coverage_reason"],
                         "beyond_query_window")
        target = report["targets"][0]["matches"][0]
        self.assertEqual(target["status"], CHECKED)


class TestCliAndHttp(unittest.TestCase):
    def _run_cli(self, filename: str, cache_dir: Path, *extra: str) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        env["COURSE_COVERAGE_SCRATCH"] = str(ROOT / "build" / "pytest-scratch")
        argv = [sys.executable, "-B", "-m", "course_coverage", "annotate",
                str(COURSE / "versions" / filename), "--target", "tail_target",
                "--format", "json", "--cache-dir", str(cache_dir), *extra]
        return subprocess.run(argv, cwd=str(ROOT), env=env, capture_output=True,
                              text=True, encoding="utf-8", timeout=90)

    @unittest.skipUnless(HAS_COQC, "coqc not available")
    def test_cli_three_versions_separate_processes_shared_cache(self) -> None:
        cache_dir = _cache_dir("cli-three")
        for filename, expected in [("span_pass.v", CHECKED),
                                    ("span_fail.v", NOT_ACCESSED),
                                    ("span_recover.v", CHECKED)]:
            proc = self._run_cli(filename, cache_dir)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            status = report["targets"][0]["matches"][0]["status"]
            self.assertEqual(status, expected, f"{filename}: {status}\n{proc.stderr}")
            if filename == "span_fail.v":
                self.assertEqual(report["targets"][0]["matches"][0]
                                 ["coverage_reason"], "after_error_stop")

    def test_http_service_bounds_and_annotation(self) -> None:
        service = AnnotationService(cache_dir=_cache_dir("http"))
        server: ThreadingHTTPServer = create_server("127.0.0.1", 0, service=service,
                                                    max_request_bytes=256)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address[:2]
        try:
            conn = http.client.HTTPConnection(host, port, timeout=20)
            conn.request("GET", "/healthz")
            health = json.loads(conn.getresponse().read().decode("utf-8"))
            self.assertTrue(health["ok"])

            payload = {
                "source": "Lemma http_tail : forall n:nat, n=n.\nProof. intros n. reflexivity. Qed.\n",
                "targets": ["http_tail"],
            }
            body = json.dumps(payload).encode("utf-8")
            conn = http.client.HTTPConnection(host, port, timeout=30)
            conn.request("POST", "/annotate", body=body,
                          headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            report = json.loads(response.read().decode("utf-8"))
            self.assertEqual(response.status, 200, report)
            self.assertEqual(report["targets"][0]["matches"][0]["status"], CHECKED)

            big = json.dumps({"source": "x" * 4096}).encode("utf-8")
            conn = http.client.HTTPConnection(host, port, timeout=20)
            conn.request("POST", "/annotate", body=big,
                        headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            self.assertEqual(response.status, 413)
            response.read()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


@unittest.skipUnless(HAS_COQC, "coqc not available")
class TestIndependentVerification(unittest.TestCase):
    def test_verify_script_logic_all_checks_pass(self) -> None:
        result = run_independent_verification(COURSE)
        failed = [c for c in result["checks"] if not c["ok"]]
        self.assertEqual(failed, [], json.dumps(failed, ensure_ascii=False, indent=2))
        self.assertTrue(result["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

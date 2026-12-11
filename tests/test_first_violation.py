"""Tests for the `FirstViolation` example development (examples/first_violation).

The Lean development checks batches of measurement records against a decidable
condition and delivers evidence-carrying results (overall verdict, first
failing member with its true index, retained prefix evidence, per-condition
reports, per-round batch verdicts). These tests drive it through the REPL:

* the whole file is valid in a clean session, without `sorry`;
* every command is an independent closed claim and confirms in order;
* one local failure neither invalidates nor blocks confirmed results;
* an edit after the old failure point reuses the confirmed prefix environment.
"""

import importlib.util
import os
import unittest
from pathlib import Path

from lean_interact.config import LeanREPLConfig
from lean_interact.interface import Command, CommandResponse
from lean_interact.server import AutoLeanServer

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_DIR = REPO_ROOT / "examples" / "first_violation"
LEAN_FILE = EXAMPLE_DIR / "FirstViolation.lean"
DEFAULT_TIMEOUT = 300

spec = importlib.util.spec_from_file_location("verify_first_violation", EXAMPLE_DIR / "verify_first_violation.py")
assert spec is not None and spec.loader is not None
verify_first_violation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify_first_violation)

split_commands = verify_first_violation.split_commands
make_config = verify_first_violation.make_config


class TestFirstViolation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = LEAN_FILE.read_text(encoding="utf-8-sig")
        cls.commands = split_commands(cls.src)
        cls.server = AutoLeanServer(make_config())

    def run_command(self, cmd: str, env: int | None = None) -> CommandResponse:
        response = self.server.run(Command(cmd=cmd, env=env), timeout=DEFAULT_TIMEOUT)
        self.assertIsInstance(response, CommandResponse)
        return response  # type: ignore[return-value]

    def test_whole_file_valid_in_clean_session(self):
        response = self.run_command(self.src)
        self.assertTrue(response.lean_code_is_valid(allow_sorry=False), response.get_errors())

    def test_each_command_confirmed_in_order(self):
        env = None
        for index, chunk in enumerate(self.commands):
            response = self.run_command(chunk, env=env)
            self.assertTrue(
                response.lean_code_is_valid(allow_sorry=False),
                f"command #{index} failed: {response.get_errors()}",
            )
            env = response.env

    def test_local_failure_does_not_block_confirmed_results(self):
        stale_index = next(
            i for i, c in enumerate(self.commands) if "firstViolation inRange [1, 99, 2] = some (1, 99)" in c
        )
        broken = list(self.commands)
        broken[stale_index] = broken[stale_index].replace(
            "firstViolation inRange [1, 99, 2] = some (1, 99)",
            "firstViolation inRange [1, 99, 2] = some (2, 99)",  # wrong on purpose
        )
        env = None
        confirmed_before = confirmed_after = 0
        for index, chunk in enumerate(broken):
            response = self.run_command(chunk, env=env)
            if index == stale_index:
                self.assertFalse(response.lean_code_is_valid(allow_sorry=False))
                continue  # keep the last good environment: the failed claim is not adopted
            self.assertTrue(response.lean_code_is_valid(allow_sorry=False), response.get_errors())
            env = response.env
            if index < stale_index:
                confirmed_before += 1
            else:
                confirmed_after += 1
        self.assertEqual(confirmed_before, stale_index)
        self.assertEqual(confirmed_after, len(self.commands) - stale_index - 1)

    def test_edit_after_failure_point_reuses_prefix_env(self):
        envs = []
        env = None
        for chunk in self.commands:
            response = self.run_command(chunk, env=env)
            self.assertTrue(response.lean_code_is_valid(allow_sorry=False), response.get_errors())
            env = response.env
            envs.append(env)

        stale_index = next(
            i for i, c in enumerate(self.commands) if "firstViolation inRange [1, 99, 2] = some (1, 99)" in c
        )
        # Previously confirmed prefix evidence is still usable as-is.
        response = self.run_command(
            "open FirstViolation in\n#eval firstViolation inRange [1, 99, 2]", env=envs[stale_index]
        )
        self.assertEqual([m.data for m in response.messages if m.severity == "info"], ["some (1, 99)"])

        # Edit a command after the old failure point; only the affected suffix
        # is re-elaborated, on top of the untouched prefix environment.
        edited = list(self.commands)
        edit_at = len(self.commands) - 2  # the last example (batch independence)
        self.assertIn("[[99], [1, 2], [12]]", edited[edit_at])
        edited[edit_at] = (
            edited[edit_at]
            .replace("[[99], [1, 2], [12]]", "[[99], [1, 2], [8, 12]]")
            .replace("some (some (0, 12))", "some (some (1, 12))")
        )
        env = envs[edit_at - 1]
        for chunk in edited[edit_at:]:
            response = self.run_command(chunk, env=env)
            self.assertTrue(response.lean_code_is_valid(allow_sorry=False), response.get_errors())
            env = response.env


if __name__ == "__main__":
    unittest.main()
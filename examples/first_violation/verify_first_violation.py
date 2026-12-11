# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "lean-interact",
# ]
# ///
"""
Interactive verification of the `FirstViolation` Lean development.

`FirstViolation.lean` checks batches of measurement records against a decidable
condition and delivers *evidence-carrying* results: the original overall
verdict (`allPass`), the first failing member with its true index
(`firstViolation`), retained prefix evidence (`PrefixValid`), per-condition
reports (`Report`), and independent per-round batch verdicts (`evaluateBatch`).

This script drives the development through LeanInteract and demonstrates:

1. Overall evaluation: the whole file is checked at once in a clean session,
   and the same short inputs can be evaluated interactively (`#eval`).
2. Closed states: every command is an independent closed claim; each one is
   confirmed sequentially, and key claims are re-verified from scratch in
   fresh sessions.
3. Local failure isolation: one broken claim neither invalidates nor blocks
   the results that were already confirmed.
4. Incremental updates: an edit that only touches commands *after* the old
   failure point keeps the previously confirmed prefix (environment) valid;
   the re-check work is proportional to the affected suffix.

Run with the default configuration (downloads a REPL automatically), or point
to a prebuilt REPL via environment variables:

    LEAN_INTERACT_LOCAL_REPL=/path/to/repl LEAN_INTERACT_LAKE=/path/to/lake \
        python verify_first_violation.py
"""

import os
from pathlib import Path

from lean_interact import AutoLeanServer, LeanREPLConfig
from lean_interact.interface import Command, CommandResponse

HERE = Path(__file__).resolve().parent
LEAN_FILE = HERE / "FirstViolation.lean"
DEFAULT_TIMEOUT = 300


def make_config() -> LeanREPLConfig:
    """Build a REPL configuration, honoring local overrides from the environment."""
    local_repl = os.environ.get("LEAN_INTERACT_LOCAL_REPL")
    if local_repl:
        return LeanREPLConfig(
            local_repl_path=local_repl,
            build_repl=False,
            lake_path=os.environ.get("LEAN_INTERACT_LAKE", "lake"),
        )
    return LeanREPLConfig(verbose=True)


def split_commands(src: str) -> list[str]:
    """Split the development into top-level commands.

    A new command starts at every non-indented line, except inside a block
    comment or right after a comment-only chunk: doc/section comments stay
    attached to the declaration they document.
    """
    src = src.replace("\r\n", "\n")
    commands: list[str] = []
    buffer: list[str] = []
    buffer_has_code = False
    comment_depth = 0
    for line in src.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue  # tolerate blank lines
        col0 = line == line.lstrip()
        is_comment_line = comment_depth > 0 or stripped.startswith("/-")
        if col0 and buffer and comment_depth == 0 and buffer_has_code:
            commands.append("\n".join(buffer))
            buffer = []
            buffer_has_code = False
        buffer.append(line)
        if not is_comment_line:
            buffer_has_code = True
        comment_depth += line.count("/-") - line.count("-/")
    if buffer:
        commands.append("\n".join(buffer))
    return commands


def run(server: AutoLeanServer, cmd: str, env: int | None = None) -> CommandResponse:
    response = server.run(Command(cmd=cmd, env=env), timeout=DEFAULT_TIMEOUT)
    assert isinstance(response, CommandResponse), response
    return response


def info_data(response: CommandResponse) -> list[str]:
    return [msg.data for msg in response.messages if msg.severity == "info"]


def main() -> None:
    src = LEAN_FILE.read_text(encoding="utf-8-sig")
    commands = split_commands(src)
    server = AutoLeanServer(make_config())

    # ------------------------------------------------------------------
    # 1. Overall evaluation: the whole development in one clean session.
    # ------------------------------------------------------------------
    print("[1] Overall evaluation of the whole development in a clean session")
    whole = run(server, src)
    assert whole.lean_code_is_valid(allow_sorry=False), whole.get_errors()
    env = whole.env
    print(f"    whole file checked, no errors, no sorries (env={env})")

    # The original usage is unchanged: overall boolean verdicts on records.
    queries = {
        "allPass inRange [1, 2, 99]": "false",  # read-back before the edit
        "allPass inRange [1, 99, 2]": "false",  # read-back after the edit
        "firstViolation inRange [1, 99, 2]": "some (1, 99)",  # new true index
        "firstViolation inRange []": "none",  # empty input: no members
        "evaluateBatch inRange [[1, 2, 99], [5, 5, 99, 5], 3 :: [5, 5, 99, 5], []]":
            "[some (2, 99), some (2, 99), some (3, 99), none]",
    }
    for expr, expected in queries.items():
        response = run(server, f"open FirstViolation in\n#eval {expr}", env=env)
        assert not response.has_errors(), response.get_errors()
        assert info_data(response) == [expected], (expr, info_data(response))
        print(f"    #eval {expr}  =>  {expected}")

    # ------------------------------------------------------------------
    # 2. Closed states: confirm every command, then re-verify key claims
    #    independently in fresh sessions.
    # ------------------------------------------------------------------
    print("[2] Sequential confirmation of every closed state")
    envs: list[int] = []
    current_env: int | None = None
    for index, chunk in enumerate(commands):
        response = run(server, chunk, env=current_env)
        assert response.lean_code_is_valid(allow_sorry=False), (index, response.get_errors())
        current_env = response.env
        envs.append(current_env)
    print(f"    {len(envs)}/{len(commands)} commands confirmed in order")

    key_claims = {
        "firstViolation_spec": "the delivered position is the true index of a failing member",
        "firstViolation_append": "joined fragments keep the prefix and first-failure position",
        "prefixValid_set_of_firstViolation": "edits at/after the old failure point keep the prefix",
        "evaluateBatch_getElem?": "each batch round keeps its own claimed position",
    }
    for index, chunk in enumerate(commands):
        if not any(f"theorem {name} " in chunk for name in key_claims):
            continue
        # Fresh session (env=None): the claim and everything it relies on are
        # re-elaborated from scratch, independently of any previous session.
        fresh = run(server, "\n\n".join(commands[: index + 1]))
        assert fresh.lean_code_is_valid(allow_sorry=False), fresh.get_errors()
        name = next(name for name in key_claims if f"theorem {name} " in chunk)
        print(f"    `{name}` re-verified in a clean session")

    # ------------------------------------------------------------------
    # 3. One local failure does not block already confirmed results.
    # ------------------------------------------------------------------
    print("[3] Local failure isolation")
    stale_index = next(i for i, c in enumerate(commands) if "firstViolation inRange [1, 99, 2] = some (1, 99)" in c)
    broken = list(commands)
    broken[stale_index] = broken[stale_index].replace(
        "firstViolation inRange [1, 99, 2] = some (1, 99)",
        "firstViolation inRange [1, 99, 2] = some (2, 99)",  # wrong on purpose
    )
    current_env = None
    confirmed_before, confirmed_after = 0, 0
    failure_seen = False
    for index, chunk in enumerate(broken):
        response = run(server, chunk, env=current_env)
        if response.lean_code_is_valid(allow_sorry=False):
            current_env = response.env
            if index < stale_index:
                confirmed_before += 1
            elif index > stale_index:
                confirmed_after += 1
        else:
            assert index == stale_index, (index, response.get_errors())
            failure_seen = True
            # Keep the last good environment: the failed claim is not adopted.
    assert failure_seen
    assert confirmed_before == stale_index
    assert confirmed_after == len(commands) - stale_index - 1
    print(f"    broken claim at command #{stale_index} reported as invalid")
    print(f"    {confirmed_before} earlier confirmations untouched, "
          f"{confirmed_after} later claims still confirmed")

    # ------------------------------------------------------------------
    # 4. Edit after the old failure point: the confirmed prefix (environment)
    #    stays valid; only the affected suffix is re-elaborated.
    # ------------------------------------------------------------------
    print("[4] Incremental update after an edit past the old failure point")
    prefix_env = envs[stale_index]  # everything up to the old failure point
    # Previously confirmed prefix evidence is still usable as-is.
    response = run(server, "open FirstViolation in\n#eval firstViolation inRange [1, 99, 2]", env=prefix_env)
    assert info_data(response) == ["some (1, 99)"]
    print("    previously confirmed prefix evidence still valid, no re-check needed")

    edited = list(commands)
    edit_at = len(commands) - 2  # the last example (batch independence)
    assert "[[99], [1, 2], [12]]" in edited[edit_at]
    edited[edit_at] = edited[edit_at].replace("[[99], [1, 2], [12]]", "[[99], [1, 2], [8, 12]]").replace(
        "some (some (0, 12))", "some (some (1, 12))"
    )
    # Re-elaborate only the commands at/after the edit point, reusing the
    # environment of the untouched prefix.
    current_env = envs[edit_at - 1]
    rechecked = 0
    for chunk in edited[edit_at:]:
        response = run(server, chunk, env=current_env)
        assert response.lean_code_is_valid(allow_sorry=False), response.get_errors()
        current_env = response.env
        rechecked += 1
    print(f"    edit accepted; re-elaborated {rechecked} of {len(commands)} commands "
          f"(work proportional to the affected range)")

    print("All checks passed.")


if __name__ == "__main__":
    main()
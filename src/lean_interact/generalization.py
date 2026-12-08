"""
**Module:** `lean_interact.generalization`

Universe-level generalization checks for candidate proofs.

A candidate proof that is only exercised against a concrete low-level instance (say, `Nat`)
does not necessarily satisfy the generalization requirements of a universe-polymorphic
statement. This module checks one candidate against several restricted instantiations of the
same statement at different type universe levels, all inside a single already-loaded Lean
session:

- genuinely general candidates are accepted: the restricted declarations they prove can be
  referenced directly by downstream proofs at every checked level;
- candidates that only pass a low-level sample are rejected, and the reported position points
  at the restricted declaration of the failing level instead of arbitrarily showing the first
  goal;
- the original, still-pending declaration is never replaced by instantiated results: its full
  constraints and remaining obligations can be re-read between two level checks.

Only Lean core is needed for these small exercises; no extra library dependencies are required.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Literal, Sequence

from lean_interact.interface import Command, CommandResponse, LeanError, Message
from lean_interact.server import LeanServer

DEFAULT_MAX_TARGETS = 4
"""Default upper bound on the number of instantiation targets checked per call."""

_DECL_NAME_RE = re.compile(r"\b(?:theorem|lemma|def|abbrev|instance|opaque|axiom)\s+([^\s(:{\[]+)")


@dataclass(frozen=True)
class InstantiationTarget:
    """One instantiation of the original statement at a specific universe level."""

    name: str
    """Short label of the level, e.g. `"low"` (`Nat`) or `"high"` (`Type`)."""

    declaration: str
    """Restricted theorem header (without proof body) instantiating the original statement."""

    downstream: tuple[str, ...] = ()
    """Subsequent proofs that directly reference the restricted declaration."""


@dataclass(frozen=True)
class OriginalStatementInfo:
    """Constraints and remaining obligations of the uninstantiated statement."""

    source: str
    """The Lean source of the original statement."""

    constraints: tuple[str, ...]
    """Pretty-printed signatures of the original declaration(s), including universe variables."""

    obligations: tuple[str, ...]
    """Remaining proof obligations (open goals) of the original declaration."""


@dataclass
class TargetResult:
    """Outcome of checking the candidate against one instantiation target."""

    target: InstantiationTarget
    """The instantiation target that was checked."""

    declaration_name: str
    """Name of the restricted declaration, i.e. the instance callers can reference."""

    declaration_span: tuple[int, int]
    """1-based line span of the restricted declaration inside the generated command."""

    success: bool
    """Whether the candidate proved the restricted declaration and all downstream proofs."""

    errors: list[Message]
    """Errors located inside the restricted declaration (candidate failures)."""

    downstream_errors: list[Message]
    """Errors located in the downstream proofs referencing the restricted declaration."""

    missing_premises: list[str]
    """Open goals the candidate left behind (e.g. `sorry` obligations)."""

    elapsed_seconds: float
    """Wall-clock time spent checking this target."""


@dataclass
class GeneralizationReport:
    """Aggregated result of a universe-level generalization check."""

    accepted: bool
    """Whether the candidate satisfies the generalization requirement on every checked level."""

    original: OriginalStatementInfo
    """Constraints and remaining obligations of the uninstantiated statement."""

    reread: OriginalStatementInfo | None
    """Re-read of the uninstantiated statement performed between two level checks."""

    targets: list[TargetResult]
    """Per-target results, in the order the targets were checked."""

    skipped_targets: list[InstantiationTarget]
    """Targets that were not checked because of `max_targets`."""

    usable_instances: list[str]
    """Names of the restricted declarations that are proven and safe to reference."""

    session_env: int
    """The session environment holding the original pending declaration; reusable across checks."""

    elapsed_seconds: float
    """Total wall-clock time of the check."""

    @property
    def pending_obligations(self) -> tuple[str, ...]:
        """Obligations of the original statement; instantiation results never discharge these."""
        return self.original.obligations

    @property
    def missing_premises(self) -> dict[str, list[str]]:
        """Open goals still missing per checked target, keyed by target name."""
        return {r.target.name: r.missing_premises for r in self.targets if r.missing_premises}


def _run_command(server: LeanServer, command: Command) -> CommandResponse:
    response = server.run(command)
    if isinstance(response, LeanError):
        raise RuntimeError(f"Lean server error while running command:\n{response.message}")
    return response


def read_original_statement(
    server: LeanServer, source: str, *, env: int | None = None
) -> tuple[OriginalStatementInfo, int]:
    """
    Elaborate the original (uninstantiated) statement and read its constraints and obligations.

    Args:
        server: The Lean server of an already-loaded session.
        source: The Lean source of the original statement, typically ending in `sorry`.
        env: The environment to elaborate in. Defaults to a fresh environment, so repeated
            reads never clash with a declaration already present in a session environment.

    Returns:
        A tuple of the statement info (constraints and remaining obligations) and the
        environment id holding the elaborated statement.
    """
    response = _run_command(server, Command(cmd=source, env=env, declarations=True))
    if errors := response.get_errors():
        details = "\n".join(error.data for error in errors)
        raise ValueError(f"The original statement does not elaborate:\n{details}")
    info = OriginalStatementInfo(
        source=source,
        constraints=tuple(decl.signature.pp for decl in response.declarations),
        obligations=tuple(sorry.goal for sorry in response.sorries),
    )
    return info, response.env


def _declaration_name(declaration: str) -> str | None:
    match = _DECL_NAME_RE.search(declaration)
    return match.group(1) if match else None


def _build_target_command(
    target: InstantiationTarget, candidate: str, proof_kind: Literal["tactic", "term"]
) -> tuple[str, tuple[int, int]]:
    declaration = target.declaration.strip("\n")
    body = "\n".join(("  " + line) if line.strip() else "" for line in candidate.strip("\n").split("\n"))
    if proof_kind == "tactic":
        restricted = f"{declaration} := by\n{body}"
    elif proof_kind == "term":
        restricted = f"{declaration} :=\n{body}"
    else:
        raise ValueError(f"Unknown proof_kind: {proof_kind!r}. Expected 'tactic' or 'term'.")
    command = "\n\n".join([restricted, *target.downstream])
    span = (1, restricted.count("\n") + 1)
    return command, span


def check_candidate_generalization(
    server: LeanServer,
    original: str,
    candidate: str,
    targets: Sequence[InstantiationTarget],
    *,
    max_targets: int = DEFAULT_MAX_TARGETS,
    env: int | None = None,
    proof_kind: Literal["tactic", "term"] = "tactic",
) -> GeneralizationReport:
    """
    Check whether a candidate proof generalizes across universe levels.

    The original statement is elaborated once to record its constraints and remaining
    obligations. Each target then splices the candidate into its restricted declaration,
    followed by the downstream proofs referencing it, and is checked as a child of the
    session environment. The session environment itself is never extended, so the original
    pending declaration stays intact and repeated checks in the same session are cheap.

    Args:
        server: The Lean server of an already-loaded session.
        original: The original universe-polymorphic statement, typically ending in `sorry`.
        candidate: The candidate proof (a tactic block or a proof term, see `proof_kind`).
        targets: Instantiations of the original statement at different universe levels.
        max_targets: Upper bound on the number of targets checked; extra targets are skipped.
        env: Session environment to check in (e.g. `session_env` of a previous report).
            Defaults to a fresh environment holding the original statement.
        proof_kind: Whether `candidate` is a `tactic` block or a `term` proof.

    Returns:
        A `GeneralizationReport` with per-target results, usable instances, missing premises,
        and the still-pending obligations of the original statement.
    """
    start = time.perf_counter()
    original_info, fresh_env = read_original_statement(server, original)
    base_env = fresh_env if env is None else env

    to_check = list(targets[:max_targets])
    skipped = list(targets[max_targets:])

    results: list[TargetResult] = []
    reread: OriginalStatementInfo | None = None
    for index, target in enumerate(to_check):
        if index == 1:
            # Between two level checks, re-read the uninstantiated statement: its full
            # constraints and remaining obligations must still be queryable.
            reread, _ = read_original_statement(server, original)

        command, span = _build_target_command(target, candidate, proof_kind)
        target_start = time.perf_counter()
        response = _run_command(server, Command(cmd=command, env=base_env))
        elapsed = time.perf_counter() - target_start

        errors = [msg for msg in response.get_errors() if msg.start_pos.line <= span[1]]
        downstream_errors = [msg for msg in response.get_errors() if msg.start_pos.line > span[1]]
        missing = [
            sorry.goal for sorry in response.sorries if sorry.start_pos is None or sorry.start_pos.line <= span[1]
        ]
        results.append(
            TargetResult(
                target=target,
                declaration_name=_declaration_name(target.declaration) or target.name,
                declaration_span=span,
                success=not errors and not downstream_errors and not missing,
                errors=errors,
                downstream_errors=downstream_errors,
                missing_premises=missing,
                elapsed_seconds=elapsed,
            )
        )

    accepted = len(results) > 0 and not skipped and all(result.success for result in results)
    return GeneralizationReport(
        accepted=accepted,
        original=original_info,
        reread=reread,
        targets=results,
        skipped_targets=skipped,
        usable_instances=[result.declaration_name for result in results if result.success],
        session_env=base_env,
        elapsed_seconds=time.perf_counter() - start,
    )

"""LeanInteract-backed runner for the exercise contract checks."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from lean_interact import AutoLeanServer, LeanREPLConfig
from lean_interact.interface import (
    Command,
    CommandResponse,
    DeclarationInfo,
    LeanError,
)
from lean_interact.project import LocalProject

from .project_scaffold import materialize_project
from .signature_diff import ContractChange, SignatureView, build_view, compare_views


@dataclass
class CallerCheck:
    """Outcome of replaying the old caller sample in one patched environment."""

    ok: bool
    errors: list[str]
    elapsed_s: float


@dataclass
class PatchReport:
    """Full comparison result for one patch sample."""

    patch_name: str
    module_compiles: bool
    module_errors: list[str]
    declarations: dict[str, SignatureView]
    contract_changes: dict[str, list[ContractChange]]
    missing_declarations: list[str]
    extra_declarations: list[str]
    caller_check: CallerCheck
    named_caller_check: CallerCheck
    module_load_s: float
    verdict: str = ""
    rationale: str = ""


@dataclass
class BatchTiming:
    """Timing comparison between reused environment and fresh REPL sessions."""

    reused_environment_s: float
    fresh_sessions_s: float
    declaration_count: int


@dataclass
class CheckSession:
    """One configured REPL pointed at a materialized Lake project."""

    server: AutoLeanServer
    import_env: int
    import_elapsed_s: float
    module_source: str

    @classmethod
    def start(cls, repl_path: Path, project_dir: Path) -> "CheckSession":
        config = LeanREPLConfig(
            local_repl_path=str(repl_path),
            build_repl=False,
            project=LocalProject(directory=str(project_dir)),
            verbose=False,
        )
        server = AutoLeanServer(config)
        started = time.perf_counter()
        response = server.run(Command(cmd="import ListExercise.Basic"), timeout=300)
        elapsed = time.perf_counter() - started
        if isinstance(response, LeanError) or response.has_errors():
            details = response.message if isinstance(response, LeanError) else response.get_errors()
            raise RuntimeError(f"import ListExercise.Basic failed: {details}")
        module_source = (project_dir / "ListExercise" / "Basic.lean").read_text(encoding="utf-8")
        return cls(
            server=server,
            import_env=response.env,
            import_elapsed_s=elapsed,
            module_source=module_source,
        )

    def close(self) -> None:
        self.server.kill()


def _error_text(response: CommandResponse | LeanError) -> list[str]:
    if isinstance(response, LeanError):
        return [response.message]
    return [message.data for message in response.get_errors()]


def extract_declarations(session: CheckSession) -> tuple[dict[str, DeclarationInfo], float]:
    """Extract module declarations by re-submitting the source in a fresh session.

    The REPL declaration-extraction hook only reports declarations introduced
    by the submitted command itself, so the source is elaborated once in a new
    session (no ``import``, no name clash) rather than re-verifying the whole
    compiled project.
    """

    started = time.perf_counter()
    response = session.server.run(
        Command(
            cmd=session.module_source,
            declarations=True,
        ),
        timeout=120,
    )
    elapsed = time.perf_counter() - started
    if isinstance(response, LeanError) or response.has_errors():
        raise RuntimeError(f"declaration extraction failed: {_error_text(response)}")
    return {decl.full_name: decl for decl in response.declarations}, elapsed


def replay_callers(session: CheckSession, caller_source: str) -> CallerCheck:
    """Elaborate the old caller sample against the patched environment."""

    source = caller_source
    for line in caller_source.splitlines():
        if line.startswith("import "):
            source = source.replace(line + "\n", "")

    started = time.perf_counter()
    response = session.server.run(
        Command(cmd=source, env=session.import_env),
        timeout=120,
    )
    elapsed = time.perf_counter() - started
    if isinstance(response, LeanError):
        return CallerCheck(ok=False, errors=[response.message], elapsed_s=elapsed)
    return CallerCheck(
        ok=not response.has_errors(),
        errors=_error_text(response),
        elapsed_s=elapsed,
    )


def _classify(changes: list[ContractChange], caller_ok: bool, module_compiles: bool) -> tuple[str, str]:
    if not module_compiles:
        return "INVALID", "补丁模块无法通过 Lean 检查，原命题不再可用。"
    if not changes:
        if caller_ok:
            return "EQUIVALENT", "仅绑定名/显示形式变化，对外契约与旧调用均保持一致。"
        return "REGRESSION", "签名结构未变但旧调用失败，需要人工检查证明内容。"

    categories = {change.category for change in changes}
    if "hypothesis-contract" in categories:
        return (
            "WEAKENED",
            "前提契约增强：新增额外条件，旧的无前提调用不再被满足（hypothesis contract）。",
        )
    if "implicit-binder-ordering" in categories:
        return (
            "WEAKENED",
            "隐式参数顺序契约变化：命名实参调用仍可用，@ 位置式旧调用会把依赖参数放反（implicit binder ordering）。",
        )
    if "default-argument-value" in categories:
        return (
            "WEAKENED",
            "默认参数值契约变化：参数类型未变，但省略该参数的旧调用得到不同行为。",
        )
    return "WEAKENED", f"对外契约变化类别：{', '.join(sorted(categories))}。"


@dataclass
class ContractChecker:
    """Run the full patch comparison workflow."""

    repl_path: Path
    workdir: Path
    baseline_source: Path
    caller_source: str
    named_caller_source: str
    tracked_declarations: tuple[str, ...] = (
        "list_map_map",
        "map_append",
        "foldThreshold",
        "foldThreshold_default",
    )
    _baseline_views: dict[str, SignatureView] = field(default_factory=dict, init=False)

    def _start_for_source(self, module_source: Path) -> tuple[CheckSession, Path]:
        project_dir = materialize_project(self.workdir / module_source.stem, module_source)
        return CheckSession.start(self.repl_path, project_dir), project_dir

    def baseline_views(self) -> dict[str, SignatureView]:
        if self._baseline_views:
            return self._baseline_views
        session, _ = self._start_for_source(self.baseline_source)
        try:
            decls, _ = extract_declarations(session)
        finally:
            session.close()
        self._baseline_views = {
            name: build_view(decls[name]) for name in self.tracked_declarations
        }
        return self._baseline_views

    def evaluate_patch(self, patch_file: Path) -> PatchReport:
        session, _ = self._start_for_source(patch_file)
        try:
            try:
                decls, _ = extract_declarations(session)
                module_compiles = True
                module_errors: list[str] = []
            except RuntimeError as exc:
                decls = {}
                module_compiles = False
                module_errors = [str(exc)]

            views = {name: build_view(decl) for name, decl in decls.items() if name in self.tracked_declarations}
            caller = replay_callers(session, self.caller_source)
            named_caller = replay_callers(session, self.named_caller_source)
            import_elapsed = session.import_elapsed_s
        finally:
            session.close()

        baseline = self.baseline_views()
        changes: dict[str, list[ContractChange]] = {}
        for name, base_view in baseline.items():
            candidate = views.get(name)
            if candidate is not None:
                changes[name] = compare_views(base_view, candidate)
        missing = [name for name in baseline if name not in views]
        extra = [name for name in views if name not in baseline]
        verdict, rationale = _classify(
            [item for sub in changes.values() for item in sub],
            caller.ok,
            module_compiles,
        )
        return PatchReport(
            patch_name=patch_file.name,
            module_compiles=module_compiles,
            module_errors=module_errors,
            declarations=views,
            contract_changes=changes,
            missing_declarations=missing,
            extra_declarations=extra,
            caller_check=caller,
            named_caller_check=named_caller,
            module_load_s=import_elapsed,
            verdict=verdict,
            rationale=rationale,
        )

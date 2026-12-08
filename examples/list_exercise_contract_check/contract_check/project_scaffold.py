"""Build isolated Lake projects for the list-traversal exercise patches.

The checker never rebuilds the whole LeanInteract repository.  For every
candidate patch it materializes a tiny, self-contained Lake project in a
working directory, builds it once through the regular toolchain, and then lets
the long-lived Lean REPL reuse the compiled environment for every follow-up
query.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

LAKEFILE = """name = "listexercise"
version = "0.1.0"
defaultTargets = ["ListExercise"]

[[lean_lib]]
name = "ListExercise"
"""

TOOLCHAIN = "leanprover/lean4:v4.33.1"
ROOT_MODULE = "-- 库根模块：补丁样本只替换 `ListExercise/Basic.lean`。\nimport ListExercise.Basic\n"


@dataclass(frozen=True)
class ExerciseLayout:
    """Locations of the exercise sources inside the repository."""

    root: Path

    @property
    def baseline(self) -> Path:
        return self.root / "lean" / "ListExercise" / "Basic.lean"

    @property
    def patches_dir(self) -> Path:
        return self.root / "patches"

    @property
    def callers(self) -> Path:
        return self.root / "callers" / "old_callers.lean"

    @property
    def named_callers(self) -> Path:
        return self.root / "callers" / "old_named_callers.lean"

    def patch_files(self) -> list[Path]:
        return sorted(self.patches_dir.glob("*_Basic.lean"))


def materialize_project(workdir: Path, module_source: Path) -> Path:
    """Create a fresh Lake project in ``workdir`` using ``module_source``.

    Returns the project directory so it can be wrapped by
    :class:`lean_interact.project.LocalProject`.
    """

    project_dir = workdir / "listexercise_project"
    lib_dir = project_dir / "ListExercise"
    lib_dir.mkdir(parents=True, exist_ok=True)

    (project_dir / "lakefile.toml").write_text(LAKEFILE, encoding="utf-8")
    (project_dir / "lean-toolchain").write_text(TOOLCHAIN, encoding="utf-8")
    (project_dir / "ListExercise.lean").write_text(ROOT_MODULE, encoding="utf-8")
    shutil.copyfile(module_source, lib_dir / "Basic.lean")
    return project_dir

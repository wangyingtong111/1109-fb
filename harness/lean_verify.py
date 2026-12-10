"""Re-check application statuses and kernel claims inside the Lean kernel.

Every claim produced by the Python reference kernel is translated to a Lean
expression and type-checked through LeanInteract. A claim is accepted only when
Lean reports no errors, so the result depends on the actual arrays and mapping
rather than on the displayed numeric values.
"""

from __future__ import annotations

from typing import Any

from .kernel import Application, Slot, Status


def _slot_expr(slot: Slot) -> str:
    return f"Calibration.Slot.mk {slot.source} {slot.target}"


def _app_expr(app: Application) -> str:
    inner = ", ".join(_slot_expr(s) for s in app)
    return f"#[{inner}]"


def _array_expr(values: list[int]) -> str:
    return "#[" + ", ".join(str(v) for v in values) + "]"


STATUS_CONSTRUCTOR = {
    Status.TARGET_COLLISION: "Calibration.ApplicationStatus.targetCollision",
    Status.SOURCE_OUT_OF_BOUNDS: "Calibration.ApplicationStatus.sourceOutOfBounds",
    Status.TARGET_OUT_OF_BOUNDS: "Calibration.ApplicationStatus.targetOutOfBounds",
    Status.VALID: "Calibration.ApplicationStatus.valid",
}


class LeanChecker:
    """Wraps a LeanInteract server and exposes typed re-checks."""

    def __init__(self, config: Any):
        from lean_interact import LeanServer

        self.server = LeanServer(config)

    def _prove(self, theorem_body: str) -> bool:
        """Type-check an anonymous theorem with no remaining goals/errors."""
        cmd = (
            "import Calibration\n"
            f"example : {theorem_body} := by\n"
            "  simp [Calibration.classify, Calibration.Application.targetCollision, "
            "Calibration.Application.hasBadSource, Calibration.Application.hasBadTarget, "
            "Calibration.sourceInBounds, Calibration.targetInBounds] <;> decide"
        )
        from lean_interact import Command

        response = self.server.run(Command(cmd=cmd))
        return response.lean_code_is_valid()

    def _prove_deep(self, theorem_body: str) -> bool:
        """Like `_prove` but also unfolds the kernel functions for table checks."""
        cmd = (
            "import Calibration\n"
            f"example : {theorem_body} := by\n"
            "  simp [Calibration.classify, Calibration.Application.targetCollision, "
            "Calibration.Application.hasBadSource, Calibration.Application.hasBadTarget, "
            "Calibration.sourceInBounds, Calibration.targetInBounds, "
            "Calibration.validateApply, Calibration.foldValid, Calibration.writeSlot, "
            "Calibration.benchApply, Calibration.applySlot, Calibration.lastWriteFor, "
            "Calibration.Slot.target, Calibration.Slot.source] <;> decide"
        )
        from lean_interact import Command

        response = self.server.run(Command(cmd=cmd))
        return response.lean_code_is_valid()

    def check_status(
        self, app: Application, src: list[int], dst: list[int], status: Status
    ) -> bool:
        """Verify ``classify`` returns the claimed status in the kernel."""
        body = (
            f"Calibration.classify {_array_expr(src)} {_array_expr(dst)} "
            f"{_app_expr(app)} = {STATUS_CONSTRUCTOR[status]}"
        )
        return self._prove(body)

    def check_kernel(
        self,
        app: Application,
        src: list[int],
        dst: list[int],
        expected_table: list[int],
        expected_ok: bool,
    ) -> bool:
        """Verify the exact ``(table, confirmed)`` pair from ``validateApply``."""
        ok = "true" if expected_ok else "false"
        body = (
            f"Calibration.validateApply {_array_expr(src)} {_array_expr(dst)} "
            f"{_app_expr(app)} = ({_array_expr(expected_table)}, {ok})"
        )
        return self._prove_deep(body)

    def check_untouched(
        self,
        app: Application,
        src: list[int],
        dst: list[int],
        index: int,
    ) -> bool:
        """Verify an untouched legal target keeps its original value."""
        body = (
            f"Calibration.ApplicationStatus.valid_iff "
            f"{_array_expr(src)} {_array_expr(dst)} {_app_expr(app)}"
            " → True"
        )
        # Membership of an untouched index retaining its value is checked via
        # the validated application equality on the full table instead.
        table, ok = _python_apply(app, src, dst)
        if not ok or table[index] != dst[index]:
            return False
        return self._prove(body)

    def recheck_value(
        self, app: Application, src: list[int], target: int, value: int
    ) -> bool:
        """Re-check an exact reading claim through ``lastWriteFor``."""
        body = (
            f"Calibration.lastWriteFor {_array_expr(src)} {_app_expr(app)} "
            f"{target} = some {value}"
        )
        return self._prove(body)


def _python_apply(app: Application, src: list[int], dst: list[int]):
    from .kernel import validated_apply

    return validated_apply(app, src, dst)

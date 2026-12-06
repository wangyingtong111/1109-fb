from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import enum
import math
from typing import TYPE_CHECKING

import optuna
from optuna import logging
from optuna import pruners
from optuna._warnings import optuna_warn
from optuna.exceptions import TellConflictError
from optuna.trial import FrozenTrial
from optuna.trial import TrialState


if TYPE_CHECKING:
    from optuna import Study
    from optuna import Trial


_logger = logging.get_logger(__name__)


class TellStatus(enum.Enum):
    """Outcome of a strict :func:`~optuna.study.Study.tell` call.

    Attributes:
        ACCEPTED:
            The request finished a previously running trial for the first time.
        DUPLICATE:
            The trial had already been finished with an identical payload, so the request
            was a retry of the original submission and did not modify the stored trial.
    """

    ACCEPTED = "ACCEPTED"
    DUPLICATE = "DUPLICATE"


@dataclass
class TellResult:
    """Result of a strict :func:`~optuna.study.Study.tell` call.

    Args:
        trial:
            A :class:`~optuna.trial.FrozenTrial` representing the stored trial. It reflects
            the original submission, both when the request was accepted and when it was a
            duplicate of an earlier submission.
        status:
            A :class:`~optuna.study.TellStatus` indicating whether the request was accepted
            for the first time or was a duplicate of an earlier, identical submission.
    """

    trial: FrozenTrial
    status: TellStatus


def _get_frozen_trial(study: Study, trial: Trial | int) -> FrozenTrial:
    if isinstance(trial, optuna.Trial):
        trial_id = trial._trial_id
    elif isinstance(trial, int):
        trial_number = trial
        try:
            trial_id = study._storage.get_trial_id_from_study_id_trial_number(
                study._study_id, trial_number
            )
        except KeyError as e:
            raise ValueError(
                f"Cannot tell for trial with number {trial_number} since it has not been created."
            ) from e
    else:
        raise TypeError("Trial must be a trial object or trial number.")

    return study._storage.get_trial(trial_id)


def _check_state_and_values(
    state: TrialState | None, values: float | Sequence[float] | None
) -> None:
    if state == TrialState.COMPLETE:
        if values is None:
            raise ValueError(
                "No values were told. Values are required when state is TrialState.COMPLETE."
            )
    elif state in (TrialState.PRUNED, TrialState.FAIL):
        if values is not None:
            raise ValueError(
                "Values were told. Values cannot be specified when state is "
                "TrialState.PRUNED or TrialState.FAIL."
            )
    elif state is not None:
        raise ValueError(f"Cannot tell with state {state}.")


def _check_values_are_feasible(study: Study, values: Sequence[float]) -> str | None:
    errors = []
    for v in values:
        try:
            float(v)
        except (ValueError, TypeError):
            errors.append(f"The value {repr(v)} could not be cast to float")
            continue
        if math.isnan(v):
            errors.append(f"The value {v} is not acceptable")
    if errors:
        return "; ".join(errors)
    if len(study.directions) != len(values):
        return (
            f"The number of the values {len(values)} did not match the number of the objectives "
            f"{len(study.directions)}"
        )
    return None


def _normalize_payload(
    study: Study,
    frozen_trial: FrozenTrial,
    value_or_values: float | Sequence[float] | None,
    state: TrialState | None,
) -> tuple[TrialState, list[float] | None]:
    """Normalize a tell request into the ``(state, values)`` pair stored in the storage.

    The same validation and conversions as the non-strict path are applied so that the
    resulting payload can be compared against the stored one regardless of how the values
    were passed (single value versus sequence, ``int`` versus ``float``).

    Raises:
        ValueError: If the payload is invalid for the requested state.
    """

    values: Sequence[float] | None
    if value_or_values is None:
        values = None
    elif isinstance(value_or_values, Sequence):
        values = value_or_values
    else:
        values = [value_or_values]

    _check_state_and_values(state, values)

    if state == TrialState.COMPLETE:
        assert values is not None
        failure_message = _check_values_are_feasible(study, values)
        if failure_message is not None:
            raise ValueError(failure_message)
    elif state == TrialState.PRUNED:
        # Mirror the pruned handling of the regular tell path: the last intermediate value
        # is registered as the trial value when present and feasible.
        assert values is None
        last_step = frozen_trial.last_step
        if last_step is not None:
            last_intermediate_value = frozen_trial.intermediate_values[last_step]
            if _check_values_are_feasible(study, [last_intermediate_value]) is None:
                values = [last_intermediate_value]
    elif state is None:
        if values is None:
            raise ValueError("The value None could not be cast to float.")
        failure_message = _check_values_are_feasible(study, values)
        if failure_message is not None:
            raise ValueError(failure_message)
        state = TrialState.COMPLETE

    assert state is not None
    normalized_values = [float(value) for value in values] if values is not None else None
    return state, normalized_values


def _handle_finished_trial_strict(
    study: Study,
    frozen_trial: FrozenTrial,
    value_or_values: float | Sequence[float] | None,
    state: TrialState | None,
) -> TellResult:
    """Resolve a strict tell request targeting an already finished trial."""

    requested_state, requested_values = _normalize_payload(
        study, frozen_trial, value_or_values, state
    )

    if requested_state == frozen_trial.state and requested_values == frozen_trial.values:
        _logger.info(
            f"Received a duplicate tell for trial {frozen_trial.number} with values "
            f"{requested_values} and state {requested_state.name}."
        )
        return TellResult(trial=frozen_trial, status=TellStatus.DUPLICATE)

    raise TellConflictError(
        f"Cannot tell trial {frozen_trial.number} with values {requested_values} and state "
        f"{requested_state.name} because it has already been finished with values "
        f"{frozen_trial.values} and state {frozen_trial.state.name}."
    )


def _tell_with_warning(
    study: Study,
    trial: Trial | int,
    value_or_values: float | Sequence[float] | None = None,
    state: TrialState | None = None,
    skip_if_finished: bool = False,
    strict: bool = False,
    suppress_warning: bool = False,
) -> tuple[TrialState, list[float] | None, str | None, TellStatus | None]:
    """Internal method of :func:`~optuna.study.Study.tell`.

    Refer to the document for :func:`~optuna.study.Study.tell` for the reference.
    This method has one additional parameter ``suppress_warning``.

    Args:
        suppress_warning:
            If :obj:`True`, tell will not show warnings when tell receives an invalid
            values. This flag is expected to be :obj:`True` only when it is invoked by
            Study.optimize.
        strict:
            If :obj:`True`, a request targeting an already finished trial is treated as a
            retry. Identical payloads return the stored trial without modifying it while
            conflicting payloads raise :class:`~optuna.exceptions.TellConflictError`.
    """

    # We must invalidate all trials cache here as it is only valid within a trial.
    study._thread_local.cached_all_trials = None

    # Validate the trial argument.
    frozen_trial = _get_frozen_trial(study, trial)
    if frozen_trial.state.is_finished() and strict:
        strict_result = _handle_finished_trial_strict(
            study, frozen_trial, value_or_values, state
        )
        return (
            strict_result.trial.state,
            strict_result.trial.values,
            None,
            strict_result.status,
        )
    elif frozen_trial.state.is_finished() and skip_if_finished:
        _logger.info(
            f"Skipped telling trial {frozen_trial.number} with values "
            f"{value_or_values} and state {state} since trial was already finished. "
            f"Finished trial has values {frozen_trial.values} and state {frozen_trial.state}."
        )
        return frozen_trial.state, frozen_trial.values, None, None
    elif frozen_trial.state != TrialState.RUNNING:
        raise ValueError(f"Cannot tell a {frozen_trial.state.name} trial.")

    # Validate the state and values arguments.
    values: Sequence[float] | None
    if value_or_values is None:
        values = None
    elif isinstance(value_or_values, Sequence):
        values = value_or_values
    else:
        values = [value_or_values]

    _check_state_and_values(state, values)

    values_conversion_failure_message = None

    if state == TrialState.COMPLETE:
        assert values is not None

        values_conversion_failure_message = _check_values_are_feasible(study, values)
        if values_conversion_failure_message is not None:
            raise ValueError(values_conversion_failure_message)
    elif state == TrialState.PRUNED:
        # Register the last intermediate value if present as the value of the trial.
        # TODO(hvy): Whether a pruned trials should have an actual value can be discussed.
        assert values is None

        last_step = frozen_trial.last_step
        if last_step is not None:
            last_intermediate_value = frozen_trial.intermediate_values[last_step]
            # intermediate_values can be unacceptable value, i.e., NaN.
            if _check_values_are_feasible(study, [last_intermediate_value]) is None:
                values = [last_intermediate_value]
    elif state is None:
        if values is None:
            values_conversion_failure_message = "The value None could not be cast to float."
        else:
            values_conversion_failure_message = _check_values_are_feasible(study, values)

        if values_conversion_failure_message is None:
            state = TrialState.COMPLETE
        else:
            state = TrialState.FAIL
            values = None
            if not suppress_warning:
                optuna_warn(values_conversion_failure_message)
                values_conversion_failure_message = None

    assert state is not None

    # Cast values to list of floats.
    if values is not None:
        # values have been checked to be castable to floats in _check_values_are_feasible.
        values = [float(value) for value in values]

    # Post-processing and storing the trial.
    try:
        # Sampler defined trial post-processing.
        study = pruners._filter_study(study, frozen_trial)
        study.sampler.after_trial(study, frozen_trial, state, values)
    finally:
        study._storage.set_trial_state_values(frozen_trial._trial_id, state, values)

    return state, values, values_conversion_failure_message, TellStatus.ACCEPTED

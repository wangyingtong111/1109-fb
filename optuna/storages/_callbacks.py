from __future__ import annotations

from typing import Any
from typing import TYPE_CHECKING

import optuna
from optuna._deprecated import deprecated_class
from optuna._experimental import experimental_class
from optuna._experimental import experimental_func


if TYPE_CHECKING:
    from optuna.trial import FrozenTrial


#: System attribute key holding the trial number of the original failed trial that a retried
#: trial originates from.
FAILED_TRIAL_KEY = "failed_trial"

#: System attribute key holding the trial numbers of the whole failure chain, ordered from the
#: original failed trial to the trial right before the current retried trial.
RETRY_HISTORY_KEY = "retry_history"


@experimental_class("2.8.0")
class RetryHeartbeatStaleTrialCallback:
    """Retry a heartbeat-stale trial up to a maximum number of times.

    When a running trial becomes stale due to the heartbeat mechanism, this callback can be
    used with a class in :mod:`optuna.storages` to recreate the trial in ``TrialState.WAITING``
    to queue up the trial to be run again.

    The original stale trial can be identified by the
    :func:`~optuna.storages.RetryHeartbeatStaleTrialCallback.retried_trial_number` function.
    Even if repetitive failure occurs (a retried trial becomes stale again), this method returns
    the number of the original trial. To get a full list including the numbers of the retried
    trials as well as their original trial, call the
    :func:`~optuna.storages.RetryHeartbeatStaleTrialCallback.retry_history` function.

    This callback is helpful in environments where running trials may become stale due to external
    conditions, such as worker preemption or unexpected process termination.

    When multiple workers share a storage (for example an :class:`~optuna.storages.RDBStorage`)
    and report the same stale trial, the retry is created at most once. A repeated notification of
    the same failure reconciles against the shared storage and returns the already created,
    claimable ``WAITING`` trial instead of queuing a duplicate.

    Usage:

        .. testcode::

            import optuna
            from optuna.storages import RetryHeartbeatStaleTrialCallback

            storage = optuna.storages.RDBStorage(
                url="sqlite:///:memory:",
                heartbeat_interval=60,
                grace_period=120,
                heartbeat_stale_trial_callback=RetryHeartbeatStaleTrialCallback(max_retry=3),
            )

            study = optuna.create_study(
                storage=storage,
            )

    .. seealso::
        See :class:`~optuna.storages.RDBStorage`.

    Args:
        max_retry:
            The max number of times a trial can be retried. Must be set to :obj:`None` or an
            integer. If set to the default value of :obj:`None` will retry indefinitely.
            If set to an integer, will only retry that many times.
        inherit_intermediate_values:
            Option to inherit `trial.intermediate_values` reported by
            :func:`optuna.trial.Trial.report` from the failed trial. Default is :obj:`False`.
    """

    def __init__(
        self, max_retry: int | None = None, inherit_intermediate_values: bool = False
    ) -> None:
        self._max_retry = max_retry
        self._inherit_intermediate_values = inherit_intermediate_values

    def __call__(self, study: "optuna.study.Study", trial: FrozenTrial) -> None:
        retry_history = [*trial.system_attrs.get(RETRY_HISTORY_KEY, []), trial.number]
        if self._max_retry is not None and self._max_retry < len(retry_history):
            return

        system_attrs: dict[str, Any] = {
            **trial.system_attrs,
            FAILED_TRIAL_KEY: trial.system_attrs.get(FAILED_TRIAL_KEY, trial.number),
            RETRY_HISTORY_KEY: retry_history,
        }

        # Delegate the actual creation to the storage so that duplicate notifications of the same
        # failure, possibly delivered by different workers sharing the storage, result in a single
        # claimable ``WAITING`` successor. Storages without an atomic implementation fall back to
        # creating the trial directly.
        template_trial = optuna.create_trial(
            state=optuna.trial.TrialState.WAITING,
            params=trial.params,
            distributions=trial.distributions,
            user_attrs=trial.user_attrs,
            system_attrs=system_attrs,
            intermediate_values=(
                trial.intermediate_values if self._inherit_intermediate_values else None
            )
        )
        study._storage.get_or_create_retry_trial(
            study._study_id, failed_trial_id=trial._trial_id, template_trial=template_trial
        )

    @staticmethod
    @experimental_func("2.8.0")
    def retried_trial_number(trial: FrozenTrial) -> int | None:
        """Return the number of the original trial being retried.

        Args:
            trial:
                The trial object.

        Returns:
            The number of the first failed trial. If not retry of a previous trial,
            returns :obj:`None`.
        """

        return trial.system_attrs.get(FAILED_TRIAL_KEY, None)

    @staticmethod
    @experimental_func("3.0.0")
    def retry_history(trial: FrozenTrial) -> list[int]:
        """Return the list of retried trial numbers with respect to the specified trial.

        Args:
            trial:
                The trial object.

        Returns:
            A list of trial numbers in ascending order of the series of retried trials.
            The first item of the list indicates the original trial which is identical
            to the :func:`~optuna.storages.RetryHeartbeatStaleTrialCallback.retried_trial_number`,
            and the last item is the one right before the specified trial in the retry series.
            If the specified trial is not a retry of any trial, returns an empty list.
        """
        return trial.system_attrs.get(RETRY_HISTORY_KEY, [])


@deprecated_class(
    "4.9.0",
    "6.0.0",
    text="Use `RetryHeartbeatStaleTrialCallback` instead.",
)
class RetryFailedTrialCallback(RetryHeartbeatStaleTrialCallback):
    """Deprecated alias of :class:`~optuna.storages.RetryHeartbeatStaleTrialCallback`.

    Deprecated in v4.9.0. This class will be removed in v6.0.0.
    """

    pass

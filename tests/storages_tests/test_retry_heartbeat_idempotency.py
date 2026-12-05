from __future__ import annotations

import threading
import warnings

import pytest

import optuna
from optuna.storages import BaseStorage
from optuna.storages import RDBStorage
from optuna.storages._cached_storage import _CachedStorage
from optuna.storages._callbacks import RetryHeartbeatStaleTrialCallback
from optuna.storages._rdb import models
from optuna.storages._rdb.storage import _create_scoped_session
from optuna.testing.tempfile_pool import NamedTemporaryFilePool
from optuna.trial import FrozenTrial
from optuna.trial import TrialState


def _make_rdb_storage(db_path: str, max_retry: int | None = None) -> RDBStorage:
    return RDBStorage(
        f"sqlite:///{db_path}",
        engine_kwargs={"connect_args": {"timeout": 300}},
        heartbeat_interval=1,
        grace_period=2,
        heartbeat_stale_trial_callback=RetryHeartbeatStaleTrialCallback(max_retry=max_retry),
    )


def _make_storage(
    db_path: str, max_retry: int | None = None, cached: bool = False
) -> BaseStorage:
    backend = _make_rdb_storage(db_path, max_retry=max_retry)
    return _CachedStorage(backend) if cached else backend


def _rdb_backend(storage: BaseStorage) -> RDBStorage:
    return storage._backend if isinstance(storage, _CachedStorage) else storage


def _waiting_trial_numbers(storage: BaseStorage, study_id: int) -> list[int]:
    return sorted(
        trial.number
        for trial in storage.get_all_trials(study_id)
        if trial.state == TrialState.WAITING
    )


def _fail_root_trial(study: optuna.Study) -> FrozenTrial:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        trial = study.ask({"x": optuna.distributions.FloatDistribution(-1, 1)})
    study.tell(trial, state=TrialState.FAIL)
    return study.trials[trial.number]


@pytest.mark.parametrize("cached", [False, True])
def test_duplicate_notifications_create_single_claimable_successor(cached: bool) -> None:
    with NamedTemporaryFilePool() as db_file:
        storage = _make_storage(db_file.name, cached=cached)
        study = optuna.create_study(storage=storage)
        failed_trial = _fail_root_trial(study)

        barrier = threading.Barrier(2)
        errors: list[Exception] = []

        def notify() -> None:
            try:
                worker_storage = _make_storage(db_file.name, cached=cached)
                worker_study = optuna.load_study(
                    study_name=study.study_name, storage=worker_storage
                )
                barrier.wait()
                callback = worker_storage.get_heartbeat_stale_trial_callback()
                assert callback is not None
                callback(worker_study, failed_trial)
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        threads = [threading.Thread(target=notify) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert errors == []

        # A third, independently reopened study must find exactly one claimable successor.
        checker_storage = _make_storage(db_file.name, cached=cached)
        checker_study = optuna.load_study(study_name=study.study_name, storage=checker_storage)
        assert _waiting_trial_numbers(checker_storage, checker_study._study_id) == [1]

        backend = _rdb_backend(checker_storage)
        with _create_scoped_session(backend.scoped_session) as session:
            registry = session.query(models.RetryTrialModel).all()
            assert len(registry) == 1
            registered_failed_trial_id = registry[0].failed_trial_id
            registered_retry_trial_id = registry[0].retry_trial_id
        assert registered_failed_trial_id == failed_trial._trial_id
        assert (
            registered_retry_trial_id
            == checker_storage.get_trial_id_from_study_id_trial_number(checker_study._study_id, 1)
        )


def test_redelivery_when_creation_was_unconfirmed() -> None:
    # The first attempt never reaches a confirmed outcome (e.g. the worker dies mid-way), so the
    # notification is redelivered. The shared storage must still hold a single successor.
    with NamedTemporaryFilePool() as db_file:
        storage = _make_storage(db_file.name)
        study = optuna.create_study(storage=storage)
        failed_trial = _fail_root_trial(study)
        callback = storage.get_heartbeat_stale_trial_callback()
        assert callback is not None

        template_trial = optuna.create_trial(
            state=TrialState.WAITING,
            system_attrs=failed_trial.system_attrs,
        )
        first_id = storage.get_or_create_retry_trial(
            study._study_id,
            failed_trial_id=failed_trial._trial_id,
            template_trial=template_trial,
        )
        # Redeliver the exact same notification from a freshly reopened study.
        reopened_storage = _make_storage(db_file.name)
        reopened_study = optuna.load_study(
            study_name=study.study_name, storage=reopened_storage
        )
        callback(reopened_study, failed_trial)
        second_id = reopened_storage.get_or_create_retry_trial(
            reopened_study._study_id,
            failed_trial_id=failed_trial._trial_id,
            template_trial=template_trial,
        )
        assert first_id == second_id
        assert _waiting_trial_numbers(storage, study._study_id) == [1]


def test_redelivery_after_commit_but_lost_response() -> None:
    # The successor is durably committed, but the originating worker crashes before receiving the
    # returned trial id. A later redelivery must reconcile to that committed, claimable successor.
    with NamedTemporaryFilePool() as db_file:
        storage = _make_storage(db_file.name)
        study = optuna.create_study(storage=storage)
        failed_trial = _fail_root_trial(study)

        template_trial = optuna.create_trial(
            state=TrialState.WAITING,
            system_attrs=failed_trial.system_attrs,
        )
        committed_id = storage.get_or_create_retry_trial(
            study._study_id,
            failed_trial_id=failed_trial._trial_id,
            template_trial=template_trial,
        )

        reopened_storage = _make_storage(db_file.name)
        reopened_study = optuna.load_study(
            study_name=study.study_name, storage=reopened_storage
        )
        reconciled_id = reopened_storage.get_or_create_retry_trial(
            reopened_study._study_id,
            failed_trial_id=failed_trial._trial_id,
            template_trial=template_trial,
        )
        assert reconciled_id == committed_id
        assert _waiting_trial_numbers(reopened_storage, reopened_study._study_id) == [1]


def test_retry_chain_history_and_remaining_quota_after_successor_fails() -> None:
    max_retry = 3
    with NamedTemporaryFilePool() as db_file:
        storage = _make_storage(db_file.name, max_retry=max_retry)
        study = optuna.create_study(storage=storage)
        callback = storage.get_heartbeat_stale_trial_callback()
        assert callback is not None

        failed_trial = _fail_root_trial(study)
        callback(study, failed_trial)

        # Each failed successor starts the next retry until the quota is exhausted.
        for expected_number in range(1, max_retry + 1):
            assert _waiting_trial_numbers(storage, study._study_id) == [expected_number]
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                running = study.ask()
            assert running.number == expected_number
            study.tell(running, state=TrialState.FAIL)

            current = study.trials[expected_number]
            assert RetryHeartbeatStaleTrialCallback.retried_trial_number(current) == 0
            assert RetryHeartbeatStaleTrialCallback.retry_history(current) == list(
                range(expected_number)
            )

            if expected_number < max_retry:
                callback(study, current)

        # The last successor consumed the final retry; further (even duplicate) reports add
        # nothing and do not consume an extra claimable slot.
        last_failed = study.trials[max_retry]
        callback(study, last_failed)
        callback(study, last_failed)
        assert _waiting_trial_numbers(storage, study._study_id) == []
        assert len(storage.get_all_trials(study._study_id)) == max_retry + 1


def test_unrelated_root_trials_recover_independently() -> None:
    with NamedTemporaryFilePool() as db_file:
        storage_a = _make_storage(db_file.name)
        study_a = optuna.create_study(storage=storage_a)
        storage_b = _make_storage(db_file.name)
        study_b = optuna.load_study(study_name=study_a.study_name, storage=storage_b)

        failed_a = _fail_root_trial(study_a)
        failed_b = _fail_root_trial(study_b)

        callback_a = storage_a.get_heartbeat_stale_trial_callback()
        callback_b = storage_b.get_heartbeat_stale_trial_callback()
        assert callback_a is not None and callback_b is not None
        callback_a(study_a, failed_a)
        callback_b(study_b, failed_b)

        trials = storage_a.get_all_trials(study_a._study_id)
        successors = {trial.number: trial for trial in trials if trial.state == TrialState.WAITING}
        assert sorted(successors) == [2, 3]
        assert RetryHeartbeatStaleTrialCallback.retried_trial_number(successors[2]) == 0
        assert RetryHeartbeatStaleTrialCallback.retried_trial_number(successors[3]) == 1


def test_retry_successor_inherits_trial_fields() -> None:
    with NamedTemporaryFilePool() as db_file:
        storage = _make_storage(db_file.name)
        study = optuna.create_study(storage=storage)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            trial = study.ask({"x": optuna.distributions.FloatDistribution(-1, 1)})
        trial.set_user_attr("tag", "kept")
        study.tell(trial, state=TrialState.FAIL)

        callback = storage.get_heartbeat_stale_trial_callback()
        assert callback is not None
        callback(study, study.trials[0])

        successor = study.trials[1]
        assert successor.state == TrialState.WAITING
        assert successor.params == study.trials[0].params
        assert successor.distributions == study.trials[0].distributions
        assert successor.user_attrs == {"tag": "kept"}
        assert successor.intermediate_values == {}

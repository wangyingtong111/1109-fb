import threading
import time
from types import SimpleNamespace

import pytest

from coqpyt.coq.exceptions import StaleGoalException
from coqpyt.coq.goal_cache import GoalCache, make_goal_key
from coqpyt.coq.lsp.client import CoqLspClient
from coqpyt.coq.proof_file import ProofFile
from coqpyt.coq.lsp.structs import GoalAnswer, GoalConfig, Position
from coqpyt.coq.structs import GoalObservation, ProofStep, Step
from coqpyt.coq.lsp.structs import RangedSpan, Range
from coqpyt.lsp.structs import VersionedTextDocumentIdentifier
from coqpyt.lsp.structs import TextDocumentIdentifier


URI_A = "file:///tmp/A.v"
URI_B = "file:///tmp/B.v"


def answer(uri, version, ty="A"):
    return GoalAnswer(
        VersionedTextDocumentIdentifier(uri, version),
        Position(0, 0),
        [],
        GoalConfig([], [], [], []),
    )


def test_observation_is_stable_across_document_versions():
    cache = GoalCache(max_entries=8)
    current = {"version": 1, "calls": 0}
    position = Position(2, 4)

    def loader():
        current["calls"] += 1
        return answer(URI_A, current["version"])

    first = cache.observation(
        URI_A, 1, position, loader, current_version=lambda: current["version"]
    )
    result = first.resolve()
    assert result.textDocument.version == 1
    assert result.observed_version == 1
    assert result.document_uri == URI_A

    current["version"] = 2
    assert first.resolve() is result
    assert cache.request_count == 1

    # The same line/column now denotes a different proof state.  A new
    # observation must not alias the cached answer from version 1.
    second = cache.observation(
        URI_A, 2, position, loader, current_version=lambda: current["version"]
    )
    second_result = second.resolve()
    assert second_result is not result
    assert second_result.textDocument.version == 2
    assert cache.request_count == 2
    assert len(cache) == 2


def test_uncached_old_observation_never_falls_back_to_new_document():
    cache = GoalCache()
    current = {"version": 1, "calls": 0}
    position = Position(3, 2)

    def loader():
        current["calls"] += 1
        return answer(URI_A, current["version"])

    old = cache.observation(
        URI_A, 1, position, loader, current_version=lambda: current["version"]
    )
    current["version"] = 2

    with pytest.raises(StaleGoalException) as error:
        old.resolve()
    assert error.value.version == 1
    assert old.stale
    assert current["calls"] == 0


def test_response_from_another_document_is_rejected():
    cache = GoalCache()

    with pytest.raises(StaleGoalException):
        cache.get_or_load(
            URI_A,
            1,
            Position(0, 0),
            lambda: answer(URI_B, 1),
            current_version=1,
        )
    assert len(cache) == 0


def test_concurrent_requests_for_same_state_are_coalesced():
    cache = GoalCache()
    started = threading.Event()
    release = threading.Event()
    calls = []

    def loader():
        calls.append(time.monotonic())
        started.set()
        release.wait(1)
        return answer(URI_A, 1)

    results = []

    def query():
        results.append(cache.get_or_load(URI_A, 1, Position(0, 0), loader, 1))

    threads = [threading.Thread(target=query) for _ in range(4)]
    for thread in threads:
        thread.start()
    assert started.wait(1)
    time.sleep(0.02)
    release.set()
    for thread in threads:
        thread.join(1)

    assert len(calls) == 1
    assert len(results) == 4
    assert all(result is results[0] for result in results)
    assert cache.request_count == 1
    assert cache.coalesced_count == 3


def test_lru_bound_and_per_document_close_are_independent():
    cache = GoalCache(max_entries=4, max_entries_per_document=2)

    for version in (1, 2, 3):
        cache.put(
            URI_A,
            version,
            Position(0, version),
            answer(URI_A, version, ty=str(version)),
        )

    assert len(cache) == 2
    assert not cache.contains(URI_A, 1, Position(0, 1))
    assert cache.eviction_count == 1

    cache.put(URI_B, 1, Position(0, 0), answer(URI_B, 1))
    cache.close_document(URI_A)

    assert len(cache) == 1
    assert cache.get(URI_B, 1, Position(0, 0)) is not None


def test_proof_step_replacement_preserves_historical_record():
    step = Step(" reflexivity.", "reflexivity.", None)
    old_goals = GoalAnswer(
        VersionedTextDocumentIdentifier(URI_A, 1),
        Position(0, 0),
        [],
        GoalConfig([], [], [], []),
    )
    old_goals.observed_version = 1
    old_record = ProofStep(step, old_goals, [])

    new_observation = GoalObservation(
        URI_A,
        2,
        Position(1, 0),
        result=GoalAnswer(
            VersionedTextDocumentIdentifier(URI_A, 2),
            Position(1, 0),
            [],
            GoalConfig([], [], [], []),
        ),
    )
    live_step = old_record.with_goals(new_observation)

    assert old_record.goals is old_goals
    assert old_record.observed_version == 1
    assert live_step.goals.textDocument.version == 2
    assert live_step.observed_version == 2


def test_cache_key_distinguishes_swapped_positions_by_version():
    first = make_goal_key(URI_A, 1, Position(4, 3))
    second = make_goal_key(URI_A, 2, Position(3, 4))
    assert first != second


def test_refresh_keeps_external_step_record_and_updates_live_view():
    step = Step(
        " reflexivity.",
        "reflexivity.",
        RangedSpan(Range(Position(0, 0), Position(0, 12)), None),
    )
    cache = GoalCache()
    current = {"version": 1}
    old_observation = cache.observation(
        URI_A,
        1,
        Position(0, 0),
        lambda: answer(URI_A, 1),
        current_version=lambda: current["version"],
    )
    old_record = ProofStep(step, old_observation, [])

    proof = SimpleNamespace(steps=[old_record])
    proof_file = object.__new__(ProofFile)
    proof_file.version = 2
    proof_file._ProofFile__proofs = [proof]
    proof_file._ProofFile__open_proofs = []
    proof_file._ProofFile__goal_cache = cache
    proof_file._ProofFile__goal_uri = URI_A
    current["version"] = 2

    proof_file._ProofFile__refresh_goal_views()

    assert proof.steps[0] is not old_record
    assert proof.steps[0].observed_version == 2
    assert old_record.observed_version == 1

    # The external record was never fetched, so its version is now explicitly
    # unavailable instead of being answered from version 2.
    with pytest.raises(StaleGoalException):
        old_record.goals


def test_client_cache_uses_request_start_time_and_document_identity():
    client = object.__new__(CoqLspClient)
    client.goal_cache = GoalCache()
    client._document_versions = {URI_A: 1}
    calls = []

    def raw(text_document, position):
        calls.append((text_document.uri, position.line, position.character))
        return answer(text_document.uri, client._document_versions[text_document.uri])

    client.proof_goals_raw = raw
    position = Position(7, 2)

    first = client.proof_goals(TextDocumentIdentifier(URI_A), position)
    second = client.proof_goals(TextDocumentIdentifier(URI_A), position)

    assert first is second
    assert first.uri == URI_A
    assert first.version == 1
    assert first.requested_at is not None
    assert len(calls) == 1

    client._document_versions[URI_B] = 1
    other = client.proof_goals(TextDocumentIdentifier(URI_B), position)
    assert other.uri == URI_B
    assert other.document_uri == URI_B

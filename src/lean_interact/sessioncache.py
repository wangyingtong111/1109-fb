"""
**Module:** `lean_interact.sessioncache`

This module implements the session cache classes responsible for storing and retrieving Lean proof states and environments.
Session cache is used internally by the `AutoLeanServer` class.
It enables efficient resumption of proofs and environments after server restarts, timeouts, and automated recover from crashes.
Additionally, `ReplaySessionCache` and `PickleSessionCache` are thread-safe and can be used to share session states between multiple `AutoLeanServer` instances within the same process.
While by default `AutoLeanServer` instantiates a fresh `ReplaySessionCache` instance, you can also use a custom one.
It can be useful to implement more advanced caching strategies, shareable cache across processes / compute nodes, ...

Examples:
    ```python
    from lean_interact.sessioncache import PickleSessionCache, ReplaySessionCache
    from lean_interact.server import AutoLeanServer

    # Create a session cache
    replay_cache = ReplaySessionCache()
    pickle_cache = PickleSessionCache(working_dir="./cache")

    # Create Lean servers with a given cache
    server = AutoLeanServer(config=..., session_cache=replay_cache)
    legacy = AutoLeanServer(config=..., session_cache=pickle_cache)
    ```
"""

import hashlib
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from os import PathLike
from pathlib import Path
from threading import RLock
from typing import TYPE_CHECKING, Iterator, cast
from uuid import uuid4
from weakref import WeakKeyDictionary

if TYPE_CHECKING:
    from lean_interact.server import LeanServer

from filelock import FileLock

from lean_interact.interface import (
    BaseREPLQuery,
    BaseREPLResponse,
    Command,
    CommandResponse,
    FileCommand,
    LeanError,
    PickleEnvironment,
    PickleProofState,
    ProofStep,
    ProofStepResponse,
    UnpickleEnvironment,
    UnpickleProofState,
)

ReplayableRequest = Command | FileCommand | ProofStep | UnpickleEnvironment | UnpickleProofState


def _request_dependencies(request: BaseREPLQuery) -> set[int]:
    """Return the negative session-state ids referenced by a replayable request."""
    dependencies: set[int] = set()
    for field_name in ("env", "proof_state"):
        value = getattr(request, field_name, None)
        if isinstance(value, int) and value < 0:
            dependencies.add(value)
    return dependencies


DependencySpec = tuple[int, int | None]
"""A cached state id plus, optionally, the index of a proof state created by that command."""


@dataclass(kw_only=True)
class SessionState:
    session_id: int
    is_proof_state: bool
    repl_ids: dict[str, int | None] = field(default_factory=dict)


class BaseSessionCache(ABC):
    def __init__(self):
        self._lock = RLock()
        self._server_keys: WeakKeyDictionary["LeanServer", str] = WeakKeyDictionary()

    @abstractmethod
    def add(
        self, lean_server: "LeanServer", request: BaseREPLQuery, response: BaseREPLResponse, verbose: bool = False
    ) -> int:
        """Add a new item into the session cache.

        Args:
            lean_server: The Lean server to use.
            request: The request to send to the Lean server.
            response: The response from the Lean server.
            verbose: Whether to print verbose output.

        Returns:
            An identifier session_state_id, that can be used to access or remove the item.
        """

    @abstractmethod
    def remove(self, session_state_id: int, verbose: bool = False) -> None:
        """Remove an item from the session cache.

        Args:
            session_state_id: The identifier of the item to remove.
            verbose: Whether to print verbose output.
        """

    @abstractmethod
    def reload(self, lean_server: "LeanServer", timeout_per_state: int | float | None, verbose: bool = False) -> None:
        """Reload the session cache.
        This is useful when the Lean server has been restarted and the session cache
        needs to be reloaded.

        Args:
            lean_server: The Lean server to use.
            timeout_per_state: The timeout for each state in seconds.
            verbose: Whether to print verbose output.
        """

    @abstractmethod
    def is_empty(self) -> bool:
        """Check if the session cache is empty."""

    @abstractmethod
    def clear(self, verbose: bool = False) -> None:
        """Clear the session cache by removing all items.

        Args:
            verbose: Whether to print verbose output.
        """

    @abstractmethod
    def __iter__(self) -> Iterator[SessionState]: ...

    @abstractmethod
    def __contains__(self, session_id: int) -> bool: ...

    @abstractmethod
    def __getitem__(self, session_id: int) -> SessionState: ...

    @abstractmethod
    def keys(self) -> list[int]:
        """Get all keys (session state IDs) currently in the cache.

        Returns:
            A list of all session state IDs.
        """

    @abstractmethod
    def get_repl_id(self, session_state_id: int, lean_server: "LeanServer") -> int | None: ...

    def _get_server_key(self, lean_server: "LeanServer") -> str:
        with self._lock:
            key = self._server_keys.get(lean_server)
            if key is None:
                key = uuid4().hex
                self._server_keys[lean_server] = key
            return key


@dataclass(kw_only=True)
class ReplaySessionState(SessionState):
    request: BaseREPLQuery
    _materializing_servers: set[str] = field(default_factory=set, repr=False)
    dependencies: set[int] = field(default_factory=set, repr=False)
    dependency_specs: dict[str, DependencySpec] = field(default_factory=dict, repr=False)
    derived_repl_ids: dict[str, tuple[int | None, ...]] = field(default_factory=dict, repr=False)


class ReplaySessionCache(BaseSessionCache):
    """Automatically replays cached Lean commands to restore proof states and environments when needed.

    Cached states form an explicit dependency graph through the negative session ids referenced
    in their replay requests. When a state is removed, it stops being a usable cache key, but it
    is retained privately for as long as a still-cached descendant needs it to rebuild its
    original environment. Once the last such descendant is removed, the released ancestry is
    pruned as well.

    Args:
        lazy: When `True` (default) cached states are re-materialized on demand the next time
            they are requested. When `False`, `reload()` eagerly replays every cached command for
            the target `LeanServer`, which can reduce latency after restarts at the cost of
            upfront work.
    """

    def __init__(self, lazy: bool = True):
        super().__init__()
        self._cache: dict[int, ReplaySessionState] = {}
        self._replay_states: dict[int, ReplaySessionState] = {}
        self._provenance_env: dict[str, dict[int, int]] = {}
        self._provenance_proof: dict[str, dict[int, DependencySpec]] = {}
        self._state_counter = 0
        self._lazy = lazy

    def _get_state_repl_id(self, state: SessionState, lean_server: "LeanServer") -> int | None:
        with self._lock:
            return state.repl_ids.get(self._get_server_key(lean_server))

    def _set_state_repl_id(self, state: SessionState, lean_server: "LeanServer", repl_id: int | None) -> None:
        with self._lock:
            state.repl_ids[self._get_server_key(lean_server)] = repl_id

    def _set_state_derived_ids(
        self,
        state: ReplaySessionState,
        lean_server: "LeanServer",
        proof_state_ids: tuple[int | None, ...],
    ) -> None:
        with self._lock:
            state.derived_repl_ids[self._get_server_key(lean_server)] = proof_state_ids

    def _get_state_derived_ids(
        self, state: ReplaySessionState, lean_server: "LeanServer"
    ) -> tuple[int | None, ...] | None:
        with self._lock:
            return state.derived_repl_ids.get(self._get_server_key(lean_server))

    def _canonical_dependency_specs(
        self, lean_server: "LeanServer", request: BaseREPLQuery
    ) -> dict[str, DependencySpec]:
        """Translate references in a request to the session states that produced them."""
        with self._lock:
            server_key = self._get_server_key(lean_server)
            env_provenance = self._provenance_env.get(server_key, {})
            proof_provenance = self._provenance_proof.get(server_key, {})
            specs: dict[str, DependencySpec] = {}

            env_id = getattr(request, "env", None)
            if isinstance(env_id, int):
                if env_id < 0:
                    specs["env"] = (env_id, None)
                elif env_id in env_provenance:
                    specs["env"] = (env_provenance[env_id], None)

            proof_state_id = getattr(request, "proof_state", None)
            if isinstance(proof_state_id, int):
                if proof_state_id < 0:
                    specs["proof_state"] = (proof_state_id, None)
                elif proof_state_id in proof_provenance:
                    specs["proof_state"] = proof_provenance[proof_state_id]
            return specs

    def _record_provenance(
        self,
        lean_server: "LeanServer",
        session_id: int,
        response: BaseREPLResponse,
    ) -> None:
        """Remember which positive REPL ids the newly cached state produced."""
        with self._lock:
            server_key = self._get_server_key(lean_server)
            if isinstance(response, ProofStepResponse):
                if response.proof_state >= 0:
                    self._provenance_proof.setdefault(server_key, {})[response.proof_state] = (session_id, None)
            elif isinstance(response, CommandResponse):
                if response.env >= 0:
                    self._provenance_env.setdefault(server_key, {})[response.env] = session_id
                proof_provenance = self._provenance_proof.setdefault(server_key, {})
                for index, sorry in enumerate(response.sorries):
                    if sorry.proof_state is not None and sorry.proof_state >= 0:
                        proof_provenance[sorry.proof_state] = (session_id, index)

    def _get_state_for_replay(self, session_id: int) -> ReplaySessionState | None:
        with self._lock:
            return self._cache.get(session_id) or self._replay_states.get(session_id)

    def _resolve_request(
        self,
        lean_server: "LeanServer",
        state: ReplaySessionState,
        request: BaseREPLQuery,
        *,
        timeout: int | float | None = None,
        verbose: bool = False,
    ) -> BaseREPLQuery:
        """Materialize the dependencies of a request and replace their ids with REPL ids."""
        updates: dict[str, int] = {}
        for field_name in ("env", "proof_state"):
            value = getattr(request, field_name, None)
            spec = state.dependency_specs.get(field_name)
            if spec is None:
                if not isinstance(value, int) or value >= 0:
                    continue
                spec = (value, None)
            dependency_id, proof_index = spec
            dependency = self._get_state_for_replay(dependency_id)
            if dependency is None:
                raise ValueError(
                    f"Could not replay the cached state: its dependency {dependency_id} is no longer available."
                )
            self._materialize_state(lean_server, dependency, timeout=timeout, verbose=verbose)
            if proof_index is None:
                repl_id = self._get_state_repl_id(dependency, lean_server)
            else:
                derived_ids = self._get_state_derived_ids(dependency, lean_server)
                repl_id = None if derived_ids is None or proof_index >= len(derived_ids) else derived_ids[proof_index]
            if repl_id is None:
                raise ValueError(
                    f"Could not replay the cached state: its dependency {dependency_id} could not be restored."
                )
            updates[field_name] = repl_id
        if not updates:
            return request
        return request.model_copy(update=updates)

    def _materialize_state(
        self,
        lean_server: "LeanServer",
        state: ReplaySessionState,
        *,
        timeout: int | float | None = None,
        verbose: bool = False,
    ) -> None:
        with self._lock:
            if self._get_state_repl_id(state, lean_server) is not None:
                return
            server_key = self._get_server_key(lean_server)
            if server_key in state._materializing_servers:
                raise RuntimeError(f"Session state {state.session_id} is already being materialized.")
            request_for_server = cast(ReplayableRequest, state.request.model_copy(deep=True))
            state._materializing_servers.add(server_key)
        try:
            request_for_server = cast(
                ReplayableRequest,
                self._resolve_request(
                    lean_server,
                    state,
                    request_for_server,
                    timeout=timeout,
                    verbose=verbose,
                ),
            )
            response = lean_server.run(request_for_server, verbose=verbose, timeout=timeout)
        finally:
            with self._lock:
                state._materializing_servers.discard(server_key)

        if isinstance(response, LeanError):
            raise ValueError(
                f"Could not replay the cached state. The Lean server returned an error: {response.message}"
            )
        if state.is_proof_state:
            if not isinstance(response, ProofStepResponse):
                raise ValueError(
                    "Could not replay the cached proof state. The Lean server returned an unexpected response."
                )
            self._set_state_repl_id(state, lean_server, response.proof_state)
            self._set_state_derived_ids(state, lean_server, ())
        else:
            if not isinstance(response, CommandResponse):
                raise ValueError(
                    "Could not replay the cached environment. The Lean server returned an unexpected response."
                )
            self._set_state_repl_id(state, lean_server, response.env)
            self._set_state_derived_ids(
                state,
                lean_server,
                tuple(sorry.proof_state for sorry in response.sorries),
            )
        # Re-register the positive ids produced by this process so later cached states can
        # refer back to them without assuming ids from a pre-restart process.
        self._record_provenance(lean_server, state.session_id, response)

    def add(
        self,
        lean_server: "LeanServer",
        request: BaseREPLQuery,
        response: BaseREPLResponse,
        verbose: bool = False,
    ) -> int:
        if isinstance(response, ProofStepResponse):
            repl_id = response.proof_state
            is_proof_state = True
        elif isinstance(response, CommandResponse):
            repl_id = response.env
            is_proof_state = False
        else:
            raise NotImplementedError(
                f"Cannot store the session state for unsupported response of type {type(response).__name__}."
            )

        request_copy = request.model_copy(deep=True)
        dependency_specs = self._canonical_dependency_specs(lean_server, request_copy)
        dependencies = {state_id for state_id, _ in dependency_specs.values()}
        with self._lock:
            self._state_counter -= 1
            session_id = self._state_counter
            self._cache[session_id] = ReplaySessionState(
                session_id=session_id,
                is_proof_state=is_proof_state,
                request=request_copy,
                dependencies=dependencies or _request_dependencies(request_copy),
                dependency_specs=dependency_specs,
            )
        self._set_state_repl_id(self._cache[session_id], lean_server, repl_id)
        if isinstance(response, CommandResponse):
            self._set_state_derived_ids(
                self._cache[session_id],
                lean_server,
                tuple(sorry.proof_state for sorry in response.sorries),
            )
        self._record_provenance(lean_server, session_id, response)
        return session_id

    def remove(self, session_state_id: int, verbose: bool = False) -> None:
        with self._lock:
            state = self._cache.pop(session_state_id, None)
            if state is not None:
                # Keep the released state available internally only if a live descendant
                # still needs it. _prune_replay_states will drop it otherwise.
                self._replay_states[session_state_id] = state
            self._prune_replay_states()

    def _prune_replay_states(self) -> None:
        """Drop released states that are not reachable from any visible cached state."""
        with self._lock:
            needed: set[int] = set()
            stack = list(self._cache.keys())
            while stack:
                session_id = stack.pop()
                if session_id in needed:
                    continue
                needed.add(session_id)
                state = self._cache.get(session_id) or self._replay_states.get(session_id)
                if state is not None:
                    stack.extend(state.dependencies)
            for session_id in list(self._replay_states):
                if session_id not in needed:
                    del self._replay_states[session_id]
            self._prune_provenance()

    def _prune_provenance(self) -> None:
        """Drop provenance entries whose producing state is no longer retained."""
        with self._lock:
            live = set(self._cache) | set(self._replay_states)
            active_server_keys = set(self._server_keys.values())
            for server_key, provenance in list(self._provenance_env.items()):
                if server_key not in active_server_keys:
                    del self._provenance_env[server_key]
                    continue
                for repl_id, session_id in list(provenance.items()):
                    if session_id not in live:
                        del provenance[repl_id]
                if not provenance:
                    del self._provenance_env[server_key]
            for server_key, provenance in list(self._provenance_proof.items()):
                if server_key not in active_server_keys:
                    del self._provenance_proof[server_key]
                    continue
                for repl_id, (session_id, _) in list(provenance.items()):
                    if session_id not in live:
                        del provenance[repl_id]
                if not provenance:
                    del self._provenance_proof[server_key]

    def reload(
        self,
        lean_server: "LeanServer",
        timeout_per_state: int | float | None,
        verbose: bool = False,
    ) -> None:
        with self._lock:
            server_key = self._get_server_key(lean_server)
            # Positive REPL ids from the previous process are no longer meaningful.
            self._provenance_env.pop(server_key, None)
            self._provenance_proof.pop(server_key, None)
            visible_states = list(self._cache.values())
            replay_states = list(self._replay_states.values())
        for state in visible_states + replay_states:
            self._set_state_repl_id(state, lean_server, None)
            self._set_state_derived_ids(state, lean_server, ())
        if not self._lazy:
            for state in visible_states:
                self._materialize_state(
                    lean_server,
                    state,
                    timeout=timeout_per_state,
                    verbose=verbose,
                )

    def is_empty(self) -> bool:
        with self._lock:
            return len(self._cache) == 0 and len(self._replay_states) == 0

    def clear(self, verbose: bool = False) -> None:
        with self._lock:
            self._cache.clear()
            self._replay_states.clear()
            self._provenance_env.clear()
            self._provenance_proof.clear()

    def __iter__(self) -> Iterator[ReplaySessionState]:
        with self._lock:
            return iter(list(self._cache.values()))

    def __contains__(self, session_id: int) -> bool:
        with self._lock:
            return session_id in self._cache

    def __getitem__(self, session_id: int) -> ReplaySessionState:
        with self._lock:
            return self._cache[session_id]

    def keys(self) -> list[int]:
        with self._lock:
            return list(self._cache.keys())

    def get_repl_id(self, session_state_id: int, lean_server: "LeanServer") -> int | None:
        state = self.__getitem__(session_state_id)
        repl_id = self._get_state_repl_id(state, lean_server)
        if repl_id is None:
            self._materialize_state(lean_server, state)
            repl_id = self._get_state_repl_id(state, lean_server)
        return repl_id


@dataclass(kw_only=True)
class PickleSessionState(SessionState):
    pickle_file: str


class PickleSessionCache(BaseSessionCache):
    """A session cache based on the local file storage and the REPL pickle feature.

    Warning:
        Pickled Lean states are not fully reliable yet and are not always reloaded correctly. Prefer
        `ReplaySessionCache` unless you explicitly need serialized states on disk.
    """

    def __init__(self, working_dir: str | PathLike):
        super().__init__()
        self._cache: dict[int, PickleSessionState] = {}
        self._state_counter = 0
        self._working_dir = Path(working_dir)

    def _set_state_repl_id(self, state: SessionState, lean_server: "LeanServer", repl_id: int | None) -> None:
        with self._lock:
            state.repl_ids[self._get_server_key(lean_server)] = repl_id

    def _get_state_repl_id(self, state: SessionState, lean_server: "LeanServer") -> int | None:
        with self._lock:
            return state.repl_ids.get(self._get_server_key(lean_server))

    def add(
        self, lean_server: "LeanServer", request: BaseREPLQuery, response: BaseREPLResponse, verbose: bool = False
    ) -> int:
        with self._lock:
            self._state_counter -= 1
            session_id = self._state_counter
        process_id = os.getpid()  # use process id to avoid conflicts in multiprocessing
        hash_key = f"request_{type(request).__name__}_{id(request)}"
        pickle_file = (
            self._working_dir / "session_cache" / f"{hashlib.sha256(hash_key.encode()).hexdigest()}_{process_id}.olean"
        )
        pickle_file.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(response, ProofStepResponse):
            repl_id = response.proof_state
            is_proof_state = True
            request = PickleProofState(proof_state=response.proof_state, pickle_to=str(pickle_file))
        elif isinstance(response, CommandResponse):
            repl_id = response.env
            is_proof_state = False
            request = PickleEnvironment(env=response.env, pickle_to=str(pickle_file))
        else:
            raise NotImplementedError(
                f"Cannot pickle the session state for unsupported request of type {type(request).__name__}."
            )

        # Use file lock when accessing the pickle file to prevent cache invalidation
        # from concurrent access
        with FileLock(f"{pickle_file}.lock", timeout=60):
            response_pickle = lean_server.run(request, verbose=verbose)
            if isinstance(response_pickle, LeanError):
                raise ValueError(
                    f"Could not store the result in the session cache. The Lean server returned an error: {response_pickle.message}"
                )

            with self._lock:
                self._cache[session_id] = PickleSessionState(
                    session_id=session_id,
                    pickle_file=str(pickle_file),
                    is_proof_state=is_proof_state,
                )
            self._set_state_repl_id(self._cache[session_id], lean_server, repl_id)
        return session_id

    def remove(self, session_state_id: int, verbose: bool = False) -> None:
        with self._lock:
            state_cache = self._cache.pop(session_state_id, None)
        if state_cache is not None:
            pickle_file = state_cache.pickle_file
            with FileLock(f"{pickle_file}.lock", timeout=60):
                if os.path.exists(pickle_file):
                    os.remove(pickle_file)

    def reload(self, lean_server: "LeanServer", timeout_per_state: int | float | None, verbose: bool = False) -> None:
        with self._lock:
            state_snapshot = list(self._cache.values())
        for state_data in state_snapshot:
            # Use file lock when accessing the pickle file to prevent cache invalidation
            # from multiple concurrent processes
            with FileLock(
                f"{state_data.pickle_file}.lock", timeout=float(timeout_per_state) if timeout_per_state else -1
            ):
                if state_data.is_proof_state:
                    cmd = UnpickleProofState(
                        unpickle_proof_state_from=state_data.pickle_file,
                        env=self._get_state_repl_id(state_data, lean_server),
                    )
                else:
                    cmd = UnpickleEnvironment(unpickle_env_from=state_data.pickle_file)
                result = lean_server.run(
                    cmd,
                    verbose=verbose,
                    timeout=timeout_per_state,
                )
                if isinstance(result, LeanError):
                    raise ValueError(
                        f"Could not reload the session cache. The Lean server returned an error: {result.message}"
                    )
                elif isinstance(result, CommandResponse):
                    self._set_state_repl_id(state_data, lean_server, result.env)
                elif isinstance(result, ProofStepResponse):
                    self._set_state_repl_id(state_data, lean_server, result.proof_state)
                else:
                    raise ValueError(
                        f"Could not reload the session cache. The Lean server returned an unexpected response: {result}"
                    )

    def is_empty(self) -> bool:
        with self._lock:
            return len(self._cache) == 0

    def clear(self, verbose: bool = False) -> None:
        with self._lock:
            state_snapshot = list(self._cache.values())
        for state_data in state_snapshot:
            self.remove(session_state_id=state_data.session_id, verbose=verbose)
        with self._lock:
            assert not self._cache, f"Cache is not empty after clearing: {self._cache}"

    def __iter__(self) -> Iterator[PickleSessionState]:
        with self._lock:
            return iter(list(self._cache.values()))

    def __contains__(self, session_id: int) -> bool:
        with self._lock:
            return session_id in self._cache

    def __getitem__(self, session_id: int) -> PickleSessionState:
        with self._lock:
            return self._cache[session_id]

    def keys(self) -> list[int]:
        with self._lock:
            return list(self._cache.keys())

    def get_repl_id(self, session_state_id: int, lean_server: "LeanServer") -> int | None:
        state = self.__getitem__(session_state_id)
        return self._get_state_repl_id(state, lean_server)

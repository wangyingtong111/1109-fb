import os
from contextlib import contextmanager
from threading import Event, Lock, Thread
from typing import TYPE_CHECKING

import sentry_sdk
from sentry_sdk.envelope import Envelope
from sentry_sdk.session import Session
from sentry_sdk.utils import format_timestamp

if TYPE_CHECKING:
    from typing import Any, Callable, Dict, Generator, List, Optional


def _is_auto_session_tracking_enabled(scope: "sentry_sdk.Scope") -> bool:
    """
    Utility function to find out if session tracking is enabled.
    """

    should_track = scope._force_auto_session_tracking
    if should_track is None:
        client_options = sentry_sdk.get_client().options
        should_track = client_options.get("auto_session_tracking", False)

    return should_track


@contextmanager
def track_session(
    scope: "sentry_sdk.Scope", session_mode: str = "application"
) -> "Generator[None, None, None]":
    """
    Start a new session in the provided scope, assuming session tracking is enabled.
    This is a no-op context manager if session tracking is not enabled.
    """

    should_track = _is_auto_session_tracking_enabled(scope)
    if should_track:
        scope.start_session(session_mode=session_mode)
    try:
        yield
    finally:
        if should_track:
            scope.end_session()


MAX_ENVELOPE_ITEMS = 100


def make_aggregate_envelope(aggregate_states: "Any", attrs: "Any") -> "Any":
    return {"attrs": dict(attrs), "aggregates": list(aggregate_states.values())}


def _merge_aggregate_states(source: "Any", target: "Any") -> None:
    for attrs, states in source.items():
        target_states = target.setdefault(attrs, {})
        for started, state in states.items():
            target_state = target_states.setdefault(started, {})
            for key, value in state.items():
                if key == "started":
                    target_state[key] = value
                else:
                    target_state[key] = target_state.get(key, 0) + value


class SessionFlusher:
    def __init__(
        self,
        capture_func: "Callable[[Envelope], None]",
        flush_interval: int = 60,
    ) -> None:
        self.capture_func = capture_func
        self.flush_interval = flush_interval
        self.pending_sessions: "List[Any]" = []
        self.pending_aggregates: "Dict[Any, Any]" = {}
        self._thread: "Optional[Thread]" = None
        self._thread_lock = Lock()
        self._pending_lock = Lock()
        self._flush_lock = Lock()
        self._thread_for_pid: "Optional[int]" = None
        self.__shutdown_requested = Event()

    def flush(self) -> None:
        with self._flush_lock:
            with self._pending_lock:
                pending_sessions = self.pending_sessions
                self.pending_sessions = []
                pending_aggregates = self.pending_aggregates
                self.pending_aggregates = {}

            pending_items: "List[Any]" = [
                ("session", session) for session in pending_sessions
            ]
            pending_items.extend(
                ("aggregate", attrs, states)
                for attrs, states in pending_aggregates.items()
            )

            for start in range(0, len(pending_items), MAX_ENVELOPE_ITEMS):
                chunk = pending_items[start : start + MAX_ENVELOPE_ITEMS]
                envelope = Envelope()
                for item in chunk:
                    if item[0] == "session":
                        envelope.add_session(item[1])
                    else:
                        envelope.add_sessions(
                            make_aggregate_envelope(item[2], item[1])
                        )

                try:
                    self.capture_func(envelope)
                except BaseException:
                    self._requeue(pending_items[start:])
                    raise

    def _requeue(self, pending_items: "List[Any]") -> None:
        pending_sessions: "List[Any]" = []
        pending_aggregates: "Dict[Any, Any]" = {}

        for item in pending_items:
            if item[0] == "session":
                pending_sessions.append(item[1])
            else:
                _merge_aggregate_states({item[1]: item[2]}, pending_aggregates)

        with self._pending_lock:
            self.pending_sessions[:0] = pending_sessions
            merged_aggregates: "Dict[Any, Any]" = {}
            _merge_aggregate_states(pending_aggregates, merged_aggregates)
            _merge_aggregate_states(self.pending_aggregates, merged_aggregates)
            self.pending_aggregates = merged_aggregates

    def _ensure_running(self) -> None:
        """
        Check that we have an active thread to run in, or create one if not.

        Note that this might fail (e.g. in Python 3.12 it's not possible to
        spawn new threads at interpreter shutdown). In that case self._running
        will be False after running this function.
        """
        if self._thread_for_pid == os.getpid() and self._thread is not None:
            return None
        with self._thread_lock:
            if self._thread_for_pid == os.getpid() and self._thread is not None:
                return None

            def _thread() -> None:
                running = True
                while running:
                    running = not self.__shutdown_requested.wait(self.flush_interval)
                    try:
                        self.flush()
                    except Exception:
                        pass

            thread = Thread(target=_thread)
            thread.daemon = True
            try:
                thread.start()
            except RuntimeError:
                # Unfortunately at this point the interpreter is in a state that no
                # longer allows us to spawn a thread and we have to bail.
                self.__shutdown_requested.set()
                return None

            self._thread = thread
            self._thread_for_pid = os.getpid()

        return None

    def add_aggregate_session(
        self,
        session: "Session",
    ) -> None:
        # NOTE on `session.did`:
        # the protocol can deal with buckets that have a distinct-id, however
        # in practice we expect the python SDK to have an extremely high cardinality
        # here, effectively making aggregation useless, therefore we do not
        # aggregate per-did.

        # For this part we can get away with using the global interpreter lock
        with self._pending_lock:
            attrs = session.get_json_attrs(with_user_info=False)
            primary_key = tuple(sorted(attrs.items()))
            secondary_key = session.truncated_started  # (, session.did)
            states = self.pending_aggregates.setdefault(primary_key, {})
            state = states.setdefault(secondary_key, {})

            if "started" not in state:
                state["started"] = format_timestamp(session.truncated_started)
            # if session.did is not None:
            #     state["did"] = session.did
            if session.status == "crashed":
                state["crashed"] = state.get("crashed", 0) + 1
            elif session.status == "abnormal":
                state["abnormal"] = state.get("abnormal", 0) + 1
            elif session.errors > 0:
                state["errored"] = state.get("errored", 0) + 1
            else:
                state["exited"] = state.get("exited", 0) + 1

    def add_session(
        self,
        session: "Session",
    ) -> None:
        if session.session_mode == "request":
            self.add_aggregate_session(session)
        else:
            with self._pending_lock:
                self.pending_sessions.append(session.to_json())
        self._ensure_running()

    def kill(self) -> None:
        self.__shutdown_requested.set()

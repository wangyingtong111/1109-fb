import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Dict, Optional, Tuple, Union
from urllib.parse import unquote

from coqpyt.coq.exceptions import StaleGoalException
from coqpyt.coq.lsp.structs import GoalAnswer, Position
from coqpyt.coq.structs import GoalObservation, stamp_goal_answer


GoalKey = Tuple[str, int, int, int]


def make_goal_key(uri: str, version: int, position: Position) -> GoalKey:
    """Build the identity of one observed proof state.

    The version is part of the key on purpose.  A position on its own is not
    stable across edits: inserting a tactic can move a later tactic and, in
    small inputs, two tactics can even swap line/column ranges.
    """
    return (uri, int(version), int(position.line), int(position.character))


def _normalise_uri(uri: Optional[str]) -> Optional[str]:
    if uri is None:
        return None
    uri = unquote(uri)
    if uri[:7].lower() == "file://":
        uri = uri[len("file://") :]
    uri = uri.replace("\\", "/").rstrip("/")
    # Windows file URIs are commonly written both as file://C:/... and
    # file:///C:/....  Normalise the optional leading slash before the drive.
    if (
        len(uri) >= 3
        and uri.startswith("/")
        and uri[2] == ":"
        and uri[1].isalpha()
    ):
        uri = uri[1:]
    return uri.lower()


def _same_document(left: Optional[str], right: Optional[str]) -> bool:
    left_norm = _normalise_uri(left)
    right_norm = _normalise_uri(right)
    return left_norm is not None and left_norm == right_norm


class _Pending:
    def __init__(self):
        self.event = threading.Event()
        self.result: Optional[GoalAnswer] = None
        self.error: Optional[BaseException] = None


class GoalCache:
    """A bounded, document-aware cache for proof goals.

    Important properties:

    * Entries are keyed by ``(uri, version, line, character)``.  A response
      from another document can never satisfy a request for this document.
    * Repeated requests for the same state are coalesced.  A slow request is
      represented by one pending entry and N waiters, so the number of slow
      coq-lsp calls is proportional to the number of distinct observed states,
      not the number of reads.
    * Old entries are retained through an LRU bound.  If the caller keeps a
      few historical observations, they can be read exactly.  Once evicted,
      the observation fails with :class:`StaleGoalException` rather than
      silently returning goals for the current version.
    * ``close_document`` only drops that URI.  Other open proofs and their
      pending requests are untouched.
    """

    def __init__(
        self,
        max_entries: int = 128,
        max_entries_per_document: Optional[int] = None,
    ):
        self.max_entries = max_entries
        self.max_entries_per_document = max_entries_per_document
        self._entries: "OrderedDict[GoalKey, GoalAnswer]" = OrderedDict()
        self._pending: Dict[Tuple[GoalKey, int], _Pending] = {}
        self._generation: Dict[str, int] = {}
        self._lock = threading.RLock()
        self._request_count = 0
        self._hit_count = 0
        self._miss_count = 0
        self._coalesced_count = 0
        self._eviction_count = 0
        self._last_request_at: Dict[str, float] = {}

    @property
    def request_count(self) -> int:
        """Number of slow loader invocations actually started."""
        return self._request_count

    @property
    def hit_count(self) -> int:
        return self._hit_count

    @property
    def miss_count(self) -> int:
        return self._miss_count

    @property
    def coalesced_count(self) -> int:
        return self._coalesced_count

    @property
    def eviction_count(self) -> int:
        return self._eviction_count

    @property
    def last_request_at(self) -> Dict[str, float]:
        """Caller-side start timestamp of the last slow query per document."""
        with self._lock:
            return self._last_request_at.copy()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "entries": len(self._entries),
                "pending": len(self._pending),
                "requests": self._request_count,
                "hits": self._hit_count,
                "misses": self._miss_count,
                "coalesced": self._coalesced_count,
                "evictions": self._eviction_count,
                "max_entries": self.max_entries,
            }

    def get(
        self, uri: str, version: int, position: Position
    ) -> Optional[GoalAnswer]:
        key = make_goal_key(uri, version, position)
        with self._lock:
            answer = self._entries.get(key)
            if answer is None:
                return None
            self._entries.move_to_end(key)
            self._hit_count += 1
            return answer

    def contains(self, uri: str, version: int, position: Position) -> bool:
        key = make_goal_key(uri, version, position)
        with self._lock:
            return key in self._entries

    def put(
        self,
        uri: str,
        version: int,
        position: Position,
        answer: GoalAnswer,
        requested_at: Optional[float] = None,
    ) -> GoalAnswer:
        if answer is None:
            return answer
        self._validate_answer(uri, version, position, answer)
        stamp = stamp_goal_answer(
            answer,
            uri=uri,
            version=version,
            position=position,
            requested_at=requested_at,
        )
        key = make_goal_key(uri, version, position)
        with self._lock:
            self._entries[key] = stamp
            self._entries.move_to_end(key)
            self._trim(uri)
        return stamp

    def get_or_load(
        self,
        uri: str,
        version: int,
        position: Position,
        loader: Callable[[], GoalAnswer],
        current_version: Optional[Union[int, Callable[[], Optional[int]]]] = None,
    ) -> GoalAnswer:
        """Return the exact answer for ``(uri, version, position)``.

        ``requested_at`` is sampled before any lock wait or slow call, which
        records the time the caller initiated the query rather than the time
        the server eventually replied.  If the document has already advanced
        and this exact state was not cached, the request is rejected instead
        of being answered from the newest state.
        """
        key = make_goal_key(uri, version, position)
        requested_at = time.time()
        if callable(current_version):
            current_version = current_version()

        with self._lock:
            answer = self._entries.get(key)
            if answer is not None:
                self._entries.move_to_end(key)
                self._hit_count += 1
                return answer

            pending_generation = self._generation.get(uri, 0)
            pending_key = (key, pending_generation)
            pending = self._pending.get(pending_key)
            if pending is not None:
                self._coalesced_count += 1
                waiter = pending
                waiter_is_owner = False
            else:
                if current_version is not None and int(version) != int(current_version):
                    raise StaleGoalException(uri, version, position)
                waiter = _Pending()
                self._pending[pending_key] = waiter
                self._miss_count += 1
                waiter_is_owner = True

        if not waiter_is_owner:
            waiter.event.wait()
            if waiter.error is not None:
                raise waiter.error
            return waiter.result

        generation = pending_generation
        try:
            with self._lock:
                self._last_request_at[uri] = requested_at
                self._request_count += 1
            answer = loader()
            self._validate_answer(uri, version, position, answer)
            stamp = stamp_goal_answer(
                answer,
                uri=uri,
                version=version,
                position=position,
                requested_at=requested_at,
            )
        except BaseException as error:
            with self._lock:
                self._pending.pop(pending_key, None)
            waiter.error = error
            waiter.event.set()
            raise

        with self._lock:
            # A document may have been closed while the slow query was in
            # flight.  The caller that initiated it may still receive the
            # answer, but it must not become visible to a newly opened
            # document at the same URI or to later readers.
            if self._generation.get(uri, 0) == generation:
                self._entries[key] = stamp
                self._entries.move_to_end(key)
                self._trim(uri)
            self._pending.pop(pending_key, None)
        waiter.result = stamp
        waiter.event.set()
        return stamp

    def observation(
        self,
        uri: str,
        version: int,
        position: Position,
        loader: Callable[[], GoalAnswer],
        current_version: Optional[Union[int, Callable[[], Optional[int]]]] = None,
    ) -> GoalObservation:
        """Create a lazy, version-pinned record for a proof step."""
        return GoalObservation(
            uri=uri,
            version=version,
            position=position,
            resolver=lambda: self.get_or_load(
                uri, version, position, loader, current_version=current_version
            ),
            cache_key=make_goal_key(uri, version, position),
        )

    def clear(self):
        with self._lock:
            documents = set(self._generation)
            documents.update(key[0] for key in self._entries)
            documents.update(pending_key[0][0] for pending_key in self._pending)
            for uri in documents:
                self._generation[uri] = self._generation.get(uri, 0) + 1
            self._entries.clear()
            self._last_request_at.clear()

    def clear_document(self, uri: str):
        self.close_document(uri)

    def close_document(self, uri: str):
        with self._lock:
            self._generation[uri] = self._generation.get(uri, 0) + 1
            for key in [key for key in self._entries if key[0] == uri]:
                del self._entries[key]
            self._last_request_at.pop(uri, None)

    def _trim(self, uri: Optional[str] = None):
        if self.max_entries is not None:
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)
                self._eviction_count += 1

        if self.max_entries_per_document is not None and uri is not None:
            document_keys = [key for key in self._entries if key[0] == uri]
            excess = len(document_keys) - self.max_entries_per_document
            for key in document_keys[: max(0, excess)]:
                del self._entries[key]
                self._eviction_count += 1

    @staticmethod
    def _validate_answer(
        uri: str,
        version: int,
        position: Position,
        answer: Optional[GoalAnswer],
    ):
        if answer is None:
            raise StaleGoalException(
                uri,
                version,
                position,
                reason="coq-lsp returned no goal answer",
            )

        text_document = getattr(answer, "textDocument", None)
        response_uri = getattr(text_document, "uri", None)
        if response_uri is not None and not _same_document(response_uri, uri):
            raise StaleGoalException(
                uri,
                version,
                position,
                reason="coq-lsp returned goals for another document ({})".format(
                    response_uri
                ),
            )

        response_version = getattr(text_document, "version", None)
        if response_version is not None and int(response_version) != int(version):
            raise StaleGoalException(
                uri,
                version,
                position,
                reason="coq-lsp answered with version {}".format(response_version),
            )

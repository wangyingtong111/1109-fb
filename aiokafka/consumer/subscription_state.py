from __future__ import annotations

import asyncio
import contextlib
import copy
import logging
import time
from collections.abc import Iterable
from enum import Enum
from re import Pattern

from aiokafka.abc import ConsumerRebalanceListener
from aiokafka.errors import IllegalStateError
from aiokafka.structs import OffsetAndMetadata, TopicPartition

log = logging.getLogger(__name__)


class SubscriptionType(Enum):
    NONE = 1
    AUTO_TOPICS = 2
    AUTO_PATTERN = 3
    USER_ASSIGNED = 4


class SubscriptionState:
    """Intermediate bridge to coordinate work between Consumer, Coordinator
    and Fetcher primitives.

        The class is different from kafka-python's implementation to provide
    a more friendly way to interact in asynchronous paradigm. The changes
    focus on making the internals less mutable (subscription, topic state etc.)
    paired with futures for when those change.
        Before there was a lot of trouble if user say did a subscribe between
    yield statements of a rebalance or other critical IO operation.
    """

    _subscription_type = SubscriptionType.NONE  # type: SubscriptionType
    _subscribed_pattern = None  # type: str
    _subscription = None  # type: Subscription
    _listener = None  # type: ConsumerRebalanceListener

    def __init__(self, loop=None):
        if loop is None:
            loop = asyncio.get_running_loop()
        self._loop = loop

        self._subscription_waiters = []  # type: List[Future]
        self._assignment_waiters = []  # type: List[Future]

        # Fetch contexts
        self._fetch_count = 0
        self._last_fetch_ended = time.monotonic()

    @property
    def subscription(self) -> Subscription:
        return self._subscription

    @property
    def subscribed_pattern(self) -> Pattern:
        return self._subscribed_pattern

    @property
    def listener(self) -> ConsumerRebalanceListener:
        return self._listener

    @property
    def topics(self):
        if self._subscription is not None:
            return self._subscription.topics
        return set()

    def assigned_partitions(self) -> set[TopicPartition]:
        if self._subscription is None:
            return set()
        if self._subscription.assignment is None:
            return set()
        return self._subscription.assignment.tps

    @property
    def reassignment_in_progress(self):
        if self._subscription is None:
            return True
        return self._subscription._reassignment_in_progress

    def partitions_auto_assigned(self) -> bool:
        return self._subscription_type in [
            SubscriptionType.AUTO_TOPICS,
            SubscriptionType.AUTO_PATTERN,
        ]

    def is_assigned(self, tp: TopicPartition) -> bool:
        if self._subscription is None:
            return False
        if self._subscription.assignment is None:
            return False
        return tp in self._subscription.assignment.tps

    def _set_subscription_type(self, subscription_type: SubscriptionType):
        if self._subscription_type in [SubscriptionType.NONE, subscription_type]:
            self._subscription_type = subscription_type
        else:
            raise IllegalStateError(
                "Subscription to topics, partitions and pattern are mutually exclusive"
            )

    def _change_subscription(self, subscription: Subscription):
        log.info("Updating subscribed topics to: %s", subscription.topics)
        # Set old subscription as inactive
        if self._subscription is not None:
            self._subscription._unsubscribe()
        self._subscription = subscription
        self._notify_subscription_waiters()

    def _assigned_state(self, tp: TopicPartition) -> TopicPartitionState:
        assert self._subscription is not None
        assert self._subscription.assignment is not None
        tp_state = self._subscription.assignment.state_value(tp)
        if tp_state is None:
            raise IllegalStateError(f"No current assignment for partition {tp}")
        return tp_state

    def _notify_subscription_waiters(self):
        for waiter in self._subscription_waiters:
            if not waiter.done():
                waiter.set_result(None)
        self._subscription_waiters.clear()

    def _notify_assignment_waiters(self):
        for waiter in self._assignment_waiters:
            if not waiter.done():
                waiter.set_result(None)
        self._assignment_waiters.clear()

    # Consumer callable API:

    def subscribe(self, topics: set[str], listener=None):
        """Subscribe to a list (or tuple) of topics

        Caller: Consumer.
        Affects: SubscriptionState.subscription
        """
        assert isinstance(topics, set)
        assert listener is None or isinstance(listener, ConsumerRebalanceListener)
        self._set_subscription_type(SubscriptionType.AUTO_TOPICS)

        self._change_subscription(Subscription(topics, loop=self._loop))
        self._listener = listener
        self._notify_subscription_waiters()

    def subscribe_pattern(self, pattern: Pattern, listener=None):
        """Subscribe to all topics matching a regex pattern.
        Subsequent calls `subscribe_from_pattern()` by Coordinator will provide
        the actual subscription topics.

        Caller: Consumer.
        Affects: SubscriptionState.subscribed_pattern
        """
        assert hasattr(pattern, "match"), "Expected Pattern type"
        assert listener is None or isinstance(listener, ConsumerRebalanceListener)
        self._set_subscription_type(SubscriptionType.AUTO_PATTERN)

        self._subscribed_pattern = pattern
        self._listener = listener

    def assign_from_user(self, partitions: Iterable[TopicPartition]):
        """Manually assign partitions. After this call automatic assignment
        will be impossible and will raise an ``IllegalStateError``.

        Caller: Consumer.
        Affects: SubscriptionState.subscription
        """
        self._set_subscription_type(SubscriptionType.USER_ASSIGNED)

        self._change_subscription(ManualSubscription(partitions, loop=self._loop))
        self._notify_assignment_waiters()

    def unsubscribe(self):
        """Unsubscribe from the last subscription. This will also clear the
        subscription type.

        Caller: Consumer.
        Affects: SubscriptionState.subscription
        """
        # Set old subscription as inactive
        if self._subscription is not None:
            self._subscription._unsubscribe()

        self._subscription = None
        self._subscribed_pattern = None
        self._listener = None
        self._subscription_type = SubscriptionType.NONE

    # Coordinator callable API:

    def subscribe_from_pattern(self, topics: set[str]):
        """Change subscription on cluster metadata update if a new topic
        created or one is removed.

        Caller: Coordinator
        Affects: SubscriptionState.subscription
        """
        assert self._subscription_type == SubscriptionType.AUTO_PATTERN
        self._change_subscription(Subscription(topics))

    def assign_from_subscribed(self, assignment: set[TopicPartition]):
        """Set assignment if automatic assignment is used.

        Caller: Coordinator
        Affects: SubscriptionState.subscription.assignment
        """
        assert self._subscription_type in [
            SubscriptionType.AUTO_PATTERN,
            SubscriptionType.AUTO_TOPICS,
        ]

        self._subscription._assign(assignment)
        self._notify_assignment_waiters()

    def begin_reassignment(self):
        """Signal from Coordinator that a group re-join is needed. For example
        this will be called if a commit or heartbeat fails with an
        InvalidMember error.

        Caller: Coordinator
        """
        if self._subscription is not None:
            self._subscription._begin_reassignment()

    # Fetcher callable API:

    def seek(self, tp: TopicPartition, offset: int):
        """Force reset of position to the specified offset.

        Caller: Consumer, Fetcher
        Affects: TopicPartitionState.position
        """
        self._assigned_state(tp).seek(offset)

    # Waiters

    def wait_for_subscription(self):
        """Wait for subscription change. This will always wait for next
        subscription.
        """
        fut = asyncio.get_running_loop().create_future()
        self._subscription_waiters.append(fut)
        return fut

    def wait_for_assignment(self):
        """Wait for next assignment. Be careful, as this will always wait for
        next assignment, even if the current one is active.
        """
        fut = asyncio.get_running_loop().create_future()
        self._assignment_waiters.append(fut)
        return fut

    def register_fetch_waiters(self, waiters):
        self._fetch_waiters = waiters

    def abort_waiters(self, exc):
        """Critical error occurred, we will abort any pending waiter"""
        for waiter in self._assignment_waiters:
            if not waiter.done():
                waiter.set_exception(copy.copy(exc))
        self._subscription_waiters.clear()

        for waiter in self._fetch_waiters:
            if not waiter.done():
                waiter.set_exception(copy.copy(exc))

    # Pause/Resume API

    def pause(
        self,
        tp: TopicPartition,
        source=None,
        *,
        token=None,
        reason=None,
    ) -> PauseToken:
        """Register a pause of ``tp`` for an independent source.

        Calling this without a source preserves the original ``pause(tp)``
        behaviour. Each call returns a token that can be released
        independently of other pauses on the same partition.
        """
        if reason is not None and source is None:
            source = reason
        if token is not None and source is None:
            source = token
        return self._assigned_state(tp).pause(source)

    def paused_partitions(self) -> set[TopicPartition]:
        res = set()
        for tp in self.assigned_partitions():
            if self._assigned_state(tp).paused:
                res.add(tp)
        return res

    def paused_sources(self, tp: TopicPartition):
        """Return the sources that currently hold a pause on ``tp``."""
        return self._assigned_state(tp).pause_sources

    def resume(
        self,
        tp_or_token=None,
        source=None,
        *,
        token=None,
        reason=None,
    ) -> None:
        """Release a pause previously registered on ``tp``.

        ``tp_or_token`` may be either a ``TopicPartition`` or a token returned
        by :meth:`pause`. A token is bound to the assignment it was created
        for, so a stale token can never release a pause belonging to a newer
        assignment.
        """
        if isinstance(tp_or_token, PauseToken):
            if token is not None:
                raise TypeError("Cannot pass both a pause token and token=")
            tp_or_token.release()
            return

        if isinstance(token, PauseToken):
            token.release()
            return

        if tp_or_token is None:
            if token is not None:
                self._resume_source(token)
                return
            if source is not None or reason is not None:
                self._resume_source(source if source is not None else reason)
                return
            raise TypeError("A TopicPartition or pause token is required")

        if reason is not None and source is None:
            source = reason
        if token is not None and source is None:
            source = token

        if not isinstance(tp_or_token, TopicPartition):
            self._resume_source(tp_or_token)
            return

        self._assigned_state(tp_or_token).resume(source=source)

    def _resume_source(self, source):
        for tp in self.assigned_partitions():
            tp_state = self._assigned_state(tp)
            if source in tp_state.pause_sources:
                tp_state.resume(source=source)

    def register_pause(
        self,
        tp: TopicPartition,
        source=None,
        *,
        token=None,
        reason=None,
    ) -> PauseToken:
        return self.pause(tp, source, token=token, reason=reason)

    def release_pause(
        self,
        tp_or_token,
        source=None,
        *,
        token=None,
        reason=None,
    ) -> None:
        return self.resume(tp_or_token, source, token=token, reason=reason)

    unregister_pause = release_pause

    # Fetch context

    @contextlib.contextmanager
    def fetch_context(self):
        self._fetch_count += 1
        yield
        self._fetch_count -= 1
        if self._fetch_count == 0:
            self._last_fetch_ended = time.monotonic()

    @property
    def fetcher_idle_time(self):
        """How much time (in seconds) spent without consuming any records"""
        if self._fetch_count == 0:
            return time.monotonic() - self._last_fetch_ended
        else:
            return 0


class Subscription:
    """Describes current subscription to a list of topics. In case of pattern
    subscription a new instance of this class will be created if number of
    matched topics change.

    States:
        * Subscribed
        * Assigned (assignment was set)
        * Unsubscribed
    """

    def __init__(self, topics: Iterable[str], loop=None):
        if loop is None:
            loop = asyncio.get_running_loop()

        self._topics = frozenset(topics)  # type: FrozenSet[str]
        self._assignment = None  # type: Assignment
        self.unsubscribe_future = loop.create_future()  # type: Future
        self._reassignment_in_progress = True

    @property
    def active(self):
        return self.unsubscribe_future.done() is False

    @property
    def topics(self):
        return self._topics

    @property
    def assignment(self):
        return self._assignment

    def _assign(self, topic_partitions: Iterable[TopicPartition]):
        for tp in topic_partitions:
            assert tp.topic in self._topics, (
                f"Received an assignment for unsubscribed topic: {tp}"
            )

        if self._assignment is not None:
            self._assignment._unassign()

        self._assignment = Assignment(topic_partitions)
        self._reassignment_in_progress = False

    def _unsubscribe(self):
        self.unsubscribe_future.set_result(None)
        if self._assignment is not None:
            self._assignment._unassign()

    def _begin_reassignment(self):
        self._reassignment_in_progress = True


class ManualSubscription(Subscription):
    """Describes a user assignment"""

    def __init__(self, user_assignment: Iterable[TopicPartition], loop=None):
        topics = (tp.topic for tp in user_assignment)
        super().__init__(topics, loop=loop)
        self._assignment = Assignment(user_assignment)

    def _assign(self, topic_partitions: set[TopicPartition]):  # pragma: no cover
        raise AssertionError("Should not be called")

    @property
    def _reassignment_in_progress(self):
        return False

    @_reassignment_in_progress.setter
    def _reassignment_in_progress(self, value):
        pass

    def _begin_reassignment(self):  # pragma: no cover
        raise AssertionError("Should not be called")


class Assignment:
    """Describes current partition assignment. New instance will be created
    on each group rebalance if automatic assignment is used.

    States:
        * Assigned
        * Unassigned
    """

    def __init__(self, topic_partitions: Iterable[TopicPartition]):
        assert isinstance(topic_partitions, list | set | tuple)

        self._topic_partitions = frozenset(topic_partitions)

        self._tp_state = {}  # type: Dict[TopicPartition, TopicPartitionState]
        for tp in self._topic_partitions:
            self._tp_state[tp] = TopicPartitionState(self, tp)

        self.unassign_future = asyncio.get_running_loop().create_future()
        self.commit_refresh_needed = asyncio.Event()

    @property
    def tps(self):
        return self._topic_partitions

    @property
    def active(self):
        return self.unassign_future.done() is False

    def _unassign(self):
        self.unassign_future.set_result(None)

    def state_value(self, tp: TopicPartition) -> TopicPartitionState:
        return self._tp_state.get(tp)

    def all_consumed_offsets(self) -> dict[TopicPartition, OffsetAndMetadata]:
        """Returns consumed offsets as {TopicPartition: OffsetAndMetadata}"""
        all_consumed = {}
        for tp in self._topic_partitions:
            state = self.state_value(tp)
            if state.has_valid_position:
                all_consumed[tp] = OffsetAndMetadata(state.position, "")
        return all_consumed

    def requesting_committed(self):
        """Return all partitions that are requesting commit point fetch"""
        requesting = []
        for tp in self._topic_partitions:
            tp_state = self.state_value(tp)
            if tp_state._committed_futs:
                requesting.append(tp)
        return requesting


class PartitionStatus(Enum):
    AWAITING_RESET = 0
    CONSUMING = 1
    UNASSIGNED = 2


class TopicPartitionState:
    """Shared Partition metadata state.

    After creation the workflow is similar to:

        * Partition assigned to this consumer (AWAITING_RESET)
        * Fetcher either uses commit save point or resets position in respect
          to defined reset policy (AWAITING_RESET -> CONSUMING)
        * Fetcher loads a new batch of records, yields results to consumer
          and updates consumed position (CONSUMING)
        * Assignment changed or subscription changed (CONSUMING -> UNASSIGNED)

    """

    def __init__(self, assignment, tp: TopicPartition | None = None):
        # Synchronized values
        self._committed_futs = []

        self.highwater = None  # Last fetched highwater mark
        self.lso = None  # Last fetched stable offset mark
        self.timestamp = None  # timestamp of last poll
        self._position = None  # The current position of the topic
        self._position_fut = asyncio.get_running_loop().create_future()

        # Will be set by `seek_to_beginning` or `seek_to_end` if called by user
        # or by Fetcher after confirming that current position is no longer
        # reachable.
        self._reset_strategy = None  # type: int
        self._status = PartitionStatus.AWAITING_RESET  # type: PartitionStatus

        self._assignment = assignment

        self._topic_partition = tp
        self._pause_tokens = {}  # type: dict[PauseToken, object]
        self._resume_fut = None

    @property
    def paused(self):
        return bool(self._pause_tokens)

    @property
    def _paused(self):
        # Backwards-compatible read-only view of the original boolean flag.
        return bool(self._pause_tokens)

    @property
    def resume_fut(self):
        return self._resume_fut

    @property
    def topic_partition(self):
        return self._topic_partition

    @property
    def pause_sources(self):
        sources = [
            source for source in self._pause_tokens.values() if source is not None
        ]
        with contextlib.suppress(TypeError):
            sources = set(sources)
        return sources

    @property
    def pause_count(self):
        return len(self._pause_tokens)

    @property
    def has_valid_position(self) -> bool:
        return self._position is not None

    @property
    def position(self) -> int:
        assert self._position is not None
        return self._position

    @property
    def awaiting_reset(self):
        return self._reset_strategy is not None

    @property
    def reset_strategy(self) -> int:
        return self._reset_strategy

    def await_reset(self, strategy):
        """Called by either Coonsumer in `seek_to_*` or by Coordinator after
        setting initial committed point.
        """
        self._reset_strategy = strategy
        self._position = None
        if self._position_fut.done():
            self._position_fut = asyncio.get_running_loop().create_future()
        self._status = PartitionStatus.AWAITING_RESET

    # Committed manipulation

    def fetch_committed(self):
        fut = asyncio.get_running_loop().create_future()
        self._committed_futs.append(fut)
        self._assignment.commit_refresh_needed.set()
        return fut

    def update_committed(self, offset_meta: OffsetAndMetadata):
        """Called by Coordinator on successful commit to update commit cache."""
        for fut in self._committed_futs:
            if not fut.done():
                fut.set_result(offset_meta)
        self._committed_futs.clear()

    # Position manipulation

    def consumed_to(self, position: int):
        """Called by Fetcher when yielding results to Consumer"""
        assert self._status == PartitionStatus.CONSUMING
        self._position = position

    def reset_to(self, position: int):
        """Called by Fetcher after performing a reset to force position to
        a new point.
        """
        assert self._status == PartitionStatus.AWAITING_RESET
        self._position = position
        self._reset_strategy = None
        self._status = PartitionStatus.CONSUMING
        if not self._position_fut.done():
            self._position_fut.set_result(None)

    def seek(self, position: int):
        """Called by Consumer to force position to a specific offset"""
        self._position = position
        self._reset_strategy = None
        self._status = PartitionStatus.CONSUMING
        if not self._position_fut.done():
            self._position_fut.set_result(None)

    def wait_for_position(self):
        return asyncio.shield(self._position_fut)

    # Pause/Unpause
    def pause(self, source=None, *, reason=None):
        if reason is not None and source is None:
            source = reason
        if source is not None:
            for pause_token, pause_source in self._pause_tokens.items():
                if pause_source == source:
                    return pause_token
        token = PauseToken(self, source)
        self._pause_tokens[token] = source
        if len(self._pause_tokens) == 1 and self._resume_fut is None:
            self._resume_fut = asyncio.get_running_loop().create_future()
        return token

    def resume(self, source=None, token=None, *, reason=None):
        if reason is not None and source is None:
            source = reason
        if isinstance(token, PauseToken):
            token.release()
            return
        if isinstance(source, PauseToken):
            source.release()
            return
        if token is not None and source is None:
            source = token

        if source is None:
            matching = [
                pause_token
                for pause_token in self._pause_tokens
                if self._pause_tokens[pause_token] is None
            ]
        else:
            matching = [
                pause_token
                for pause_token, pause_source in self._pause_tokens.items()
                if pause_source == source
            ]

        if not matching:
            return

        pause_token = matching[-1]
        pause_token._released = True
        del self._pause_tokens[pause_token]
        self._wake_if_resumed()

    def _release_token(self, token):
        if token not in self._pause_tokens:
            return
        del self._pause_tokens[token]
        token._released = True
        self._wake_if_resumed()

    def _wake_if_resumed(self):
        if self._pause_tokens:
            return
        if not self._assignment.active:
            # The assignment is gone. Its waiting fetch sees the unassign
            # future; an old release must not wake a newer assignment.
            self._resume_fut = None
            return
        if self._resume_fut is not None:
            self._resume_fut.set_result(None)
            self._resume_fut = None

    def __repr__(self):
        return f"TopicPartitionState<Status={self._status} position={self._position}>"


class PauseToken:
    """A pause registration owned by one independent source.

    A token is valid only for the partition-state (and therefore the
    assignment) that created it. Releasing a token is idempotent and does not
    affect pauses registered by other sources.
    """

    __slots__ = ("_state", "_source", "_released")

    def __init__(self, state: TopicPartitionState, source=None):
        self._state = state
        self._source = source
        self._released = False

    @property
    def source(self):
        return self._source

    @property
    def topic_partition(self):
        return self._state.topic_partition

    @property
    def partition(self):
        return self._state.topic_partition

    @property
    def assignment(self):
        return self._state._assignment

    @property
    def released(self):
        return self._released

    @property
    def is_released(self):
        return self._released

    @property
    def active(self):
        return (
            not self._released
            and self._state._assignment.active
            and self in self._state._pause_tokens
        )

    @property
    def paused(self):
        return self.active

    @property
    def is_active(self):
        return self.active

    def release(self):
        if not self._released:
            self._state._release_token(self)

    resume = release
    unpause = release
    close = release

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.release()

    def __repr__(self):
        return (
            f"PauseToken<partition={self.topic_partition!r} "
            f"source={self._source!r} active={self.active}>"
        )


PauseRegistration = PauseToken
PauseHandle = PauseToken

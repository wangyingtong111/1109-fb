import warnings
from collections.abc import Callable
from functools import wraps
from typing import Any, Literal, cast

from pyee.base import EventEmitter


class _Link:
    """One directional half of an uplift relationship.

    A link records how events emitted on one side of a bridge are delivered
    to the other side, including the choices made when the relationship was
    established.
    """

    def __init__(
        self,
        bridge: "_Bridge",
        owner: EventEmitter,
        peer: EventEmitter,
        proxy_new_listener: bool,
        error_handler: EventEmitter,
    ) -> None:
        self.bridge = bridge
        self.owner = owner
        self.peer = peer
        self.proxy_new_listener = proxy_new_listener
        self.error_handler = error_handler


class _Bridge:
    """A relationship joining two uplifted event emitters.

    Tearing the relationship down removes only its own links, leaving any
    other adapters of the same emitters untouched.
    """

    def __init__(self) -> None:
        self.links: list[_Link] = []

    def detach(self) -> None:
        for link in list(self.links):
            emitter = link.owner
            state = _UPLIFT_STATES.get(emitter)
            if state is not None and link in state.links:
                state.links.remove(link)
                if not state.links:
                    _restore_emitter(emitter, state)
        self.links.clear()


class _EmitterState:
    """Bookkeeping for every bridge an emitter currently participates in."""

    def __init__(self, original_emit: Callable[..., bool]) -> None:
        self.original_emit = original_emit
        self.links: list[_Link] = []


_UPLIFT_STATES: dict[EventEmitter, _EmitterState] = {}


def _restore_emitter(emitter: EventEmitter, state: _EmitterState) -> None:
    if _UPLIFT_STATES.get(emitter) is not state:
        return

    del _UPLIFT_STATES[emitter]
    cast(Any, emitter).emit = state.original_emit
    del emitter.unwrap  # type: ignore


def _bridged_emit(
    emitter: EventEmitter,
    event: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> bool:
    state = _UPLIFT_STATES.get(emitter)

    if state is None:
        handled = emitter._call_handlers(event, args, kwargs)
        if not handled:
            emitter._emit_handle_potential_error(event, args[0] if args else None)
        return handled

    # Snapshot the links so a relationship removed by a handler while an
    # event is being dispatched still finishes that in-flight event, while
    # events emitted afterwards skip the removed relationship.
    links = list(state.links)

    handled = emitter._call_handlers(event, args, kwargs)

    consulted_links: list[_Link] = []
    for link in links:
        if link.proxy_new_listener or event != "new_listener":
            consulted_links.append(link)
            if link.peer._call_handlers(event, args, kwargs):
                handled = True

    if not handled:
        invoked_error_handlers: set[EventEmitter] = set()
        for link in consulted_links:
            error_handler = link.error_handler
            if error_handler not in invoked_error_handlers:
                invoked_error_handlers.add(error_handler)
                error_handler._emit_handle_potential_error(
                    event, args[0] if args else None
                )

    return handled


def _attach_link(emitter: EventEmitter, link: _Link) -> None:
    state = _UPLIFT_STATES.get(emitter)

    if state is None:
        original_emit = emitter.emit

        @wraps(original_emit)
        def patched_emit(event: str, *args: Any, **kwargs: Any) -> bool:
            return _bridged_emit(emitter, event, args, kwargs)

        def _unwrap() -> None:
            warnings.warn(
                DeprecationWarning(
                    "Patched ee.unwrap() is deprecated and will be removed in a "
                    "future release. Use pyee.uplift.unwrap instead."
                )
            )
            unwrap(emitter)

        state = _EmitterState(original_emit)
        _UPLIFT_STATES[emitter] = state
        cast(Any, emitter).emit = patched_emit
        cast(Any, emitter).unwrap = _unwrap

    state.links.append(link)


def unwrap(event_emitter: EventEmitter) -> None:
    """Unwrap an uplifted EventEmitter, returning it to its prior state.

    Only the relationships involving this emitter are torn down, so
    unwrapping one adapter leaves any other adapters of the same
    underlying emitter in place. When the emitter is an underlying with
    several adapters, every one of those relationships is removed.

    Args:
        event_emitter: Emitter to restore. No effect when this emitter is
            not uplifted.
    """
    state = _UPLIFT_STATES.get(event_emitter)
    if state is not None:
        bridges = {link.bridge for link in state.links}
        for bridge in bridges:
            bridge.detach()


_PROXY_NEW_LISTENER_SETTINGS: dict[str, tuple[bool, bool]] = {
    "forward": (False, True),
    "backward": (True, False),
    "both": (True, True),
    "neither": (False, False),
}


ErrorStrategy = Literal["new", "underlying", "neither"]
ProxyStrategy = Literal["forward", "backward", "both", "neither"]


def uplift[UpliftingEventEmitter: EventEmitter](
    cls: type[UpliftingEventEmitter],
    underlying: EventEmitter,
    error_handling: ErrorStrategy = "new",
    proxy_new_listener: ProxyStrategy = "forward",
    *args: Any,
    **kwargs: Any,
) -> UpliftingEventEmitter:
    """A helper to create instances of an event emitter `cls` that inherits
    event behavior from an `underlying` event emitter instance.

    This is mostly helpful if you have a simple underlying event emitter
    that you don't have direct control over, but you want to use that
    event emitter in a new context - for example, you may want to `uplift` a
    `EventEmitter` supplied by a third party library into an
    `AsyncIOEventEmitter` so that you may register async event handlers
    in your `asyncio` app but still be able to receive events from the
    underlying event emitter and call the underlying event emitter's existing
    handlers.

    When called, `uplift` instantiates a new instance of `cls`, passing
    along any unrecognized arguments, and overwrites the `emit` method on
    the `underlying` event emitter to also emit events on the new event
    emitter and vice versa. In both cases, they return whether the `emit`
    method was handled by either emitter. Execution order prefers the event
    emitter on which `emit` was called.

    The same `underlying` emitter may be uplifted into more than one new
    emitter. Each call establishes an independent relationship with its
    own links and its own `error_handling` and `proxy_new_listener`
    choices. Calling `unwrap` on one adapter tears down only that
    relationship; the other adapters keep working, and the underlying
    emitter's original `emit` method is only restored once its last
    relationship is removed.

    The `error_handling` flag can be configured to control what happens to
    unhandled errors:

    - 'new': Error handling for the new event emitter is always used and the
      underlying library's non-event-based error handling is inert.
    - 'underlying': Error handling on the underlying event emitter is always
      used and the new event emitter can not implement non-event-based error
      handling.
    - 'neither': Error handling for the new event emitter is used if the
      handler was registered on the new event emitter, and vice versa.

    Tuning this option can be useful depending on how the underlying event
    emitter does error handling. The default is 'new'.

    The `proxy_new_listener` option can be configured to control how
    `new_listener` events are treated:

    - 'forward': `new_listener` events are propagated from the underlying
      event emitter to the new event emitter but not vice versa.
    - 'both': `new_listener` events are propagated as with other events.
    - 'neither': `new_listener` events are only fired on their respective
      event emitters.
    - 'backward': `new_listener` events are propagated from the new event
      emitter to the underlying event emitter, but not vice versa.

    Tuning this option can be useful depending on how the `new_listener`
    event is used by the underlying event emitter, if at all. The default is
    'forward', since `underlying` may not know how to handle certain
    handlers, such as asyncio coroutines.

    Each event emitter tracks its own internal table of handlers.
    `remove_listener`, `remove_all_listeners` and `listeners` only ever
    inspect the emitter they are called on, preserving the order in which
    handlers were registered on that emitter. This means you will have to
    remember which event emitter an event handler was added to!

    Note that both the new event emitter returned by `cls` and the
    underlying event emitter should inherit from `EventEmitter`, or at
    least implement the interface for the undocumented `_call_handlers` and
    `_emit_handle_potential_error` methods.

    Args:
        cls: Event emitter class to instantiate.
        underlying: Emitter whose handlers and events are linked with the
            new instance.
        error_handling: Which side handles an event that nobody listened
            for. `"new"`, `"underlying"`, or `"neither"`. Defaults to
            `"new"`.
        proxy_new_listener: How `new_listener` events are copied.
            `"forward"`, `"backward"`, `"both"`, or `"neither"`. Defaults
            to `"forward"`.
        args: Extra positional arguments passed to `cls`.
        kwargs: Extra keyword arguments passed to `cls`.

    Returns:
        The new instance of `cls`.

    Raises:
        KeyError: `error_handling` or `proxy_new_listener` is not one of
            the values listed above.
    """

    (
        new_proxy_new_listener,
        underlying_proxy_new_listener,
    ) = _PROXY_NEW_LISTENER_SETTINGS[proxy_new_listener]

    new: UpliftingEventEmitter = cls(*args, **kwargs)

    uplift_error_handlers: dict[str, tuple[EventEmitter, EventEmitter]] = {
        "new": (new, new),
        "underlying": (underlying, underlying),
        "neither": (new, underlying),
    }

    new_error_handler, underlying_error_handler = uplift_error_handlers[
        error_handling
    ]

    bridge = _Bridge()

    new_link = _Link(
        bridge=bridge,
        owner=new,
        peer=underlying,
        proxy_new_listener=new_proxy_new_listener,
        error_handler=new_error_handler,
    )
    underlying_link = _Link(
        bridge=bridge,
        owner=underlying,
        peer=new,
        proxy_new_listener=underlying_proxy_new_listener,
        error_handler=underlying_error_handler,
    )

    bridge.links.extend((new_link, underlying_link))
    _attach_link(new, new_link)
    _attach_link(underlying, underlying_link)

    return new

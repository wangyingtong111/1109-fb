from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping
from threading import Lock
from typing import (
    Any,
    Self,
    overload,
)


class PyeeException(Exception):
    """An exception internal to pyee. Deprecated in favor of PyeeError."""


class PyeeError(PyeeException):
    """An error internal to pyee."""


class EventEmitter:
    """The base event emitter class. All other event emitters inherit from
    this class.

    Most events are registered with an emitter via the `on` and `once`
    methods, and fired with the `emit` method. However, pyee event emitters
    have two *special* events:

    - `new_listener`: Fires whenever a new listener is created. Listeners for
      this event do not fire upon their own creation.

    - `error`: When emitted raises an Exception by default, behavior can be
      overridden by attaching callback to the event.

      For example:

    ```py
    @ee.on('error')
    def on_error(message):
        logging.err(message)

    ee.emit('error', Exception('something blew up'))
    ```

    All callbacks are handled in a synchronous, blocking manner. As in node.js,
    raised exceptions are not automatically handled for you---you must catch
    your own exceptions, and treat them accordingly.
    """

    def __init__(self: Self) -> None:
        self._events: dict[
            str,
            OrderedDict[Callable, Callable],
        ] = {}
        self._lock: Lock = Lock()

    def __getstate__(self: Self) -> Mapping[str, Any]:
        state = self.__dict__.copy()
        del state["_lock"]
        return state

    def __setstate__(self: Self, state: Mapping[str, Any]) -> None:
        self.__dict__.update(state)
        self._lock = Lock()

    @overload
    def on[Handler: Callable](
        self: Self, event: str
    ) -> Callable[[Handler], Handler]: ...
    @overload
    def on[Handler: Callable](self: Self, event: str, f: Handler) -> Handler: ...

    def on[Handler: Callable](
        self: Self, event: str, f: Handler | None = None
    ) -> Handler | Callable[[Handler], Handler]:
        """Registers the function `f` to the event name `event`, if provided.

        If `f` isn't provided, this method calls `EventEmitter#listens_to`, and
        otherwise calls `EventEmitter#add_listener`. In other words, you may either
        use it as a decorator:

        ```py
        @ee.on('data')
        def data_handler(data):
            print(data)
        ```

        Or directly:

        ```py
        ee.on('data', data_handler)
        ```

        In both the decorated and undecorated forms, the event handler is
        returned. The upshot of this is that you can call decorated handlers
        directly, as well as use them in remove_listener calls.

        Note that this method's return type is a union type. If you are using
        mypy or pyright, you will probably want to use either
        `EventEmitter#listens_to` or `EventEmitter#add_listener`.

        Args:
            event: Event name to listen for.
            f: Handler to register. Omit `f` to use this method as a
                decorator.

        Returns:
            The handler `f` when it is given. When `f` is omitted, a
                decorator that registers the decorated function and returns
                it.
        """
        if f is None:
            return self.listens_to(event)
        else:
            return self.add_listener(event, f)

    def listens_to[Handler: Callable](
        self: Self, event: str
    ) -> Callable[[Handler], Handler]:
        """Returns a decorator which will register the decorated function to
        the event name `event`:

        ```py
        @ee.listens_to("event")
        def data_handler(data):
            print(data)
        ```

        By only supporting the decorator use case, this method has improved
        type safety over `EventEmitter#on`.

        Args:
            event: Event name the decorated function listens for.

        Returns:
            A decorator that registers the decorated function for `event`
                and returns that function.
        """

        def on(f: Handler) -> Handler:
            self._add_event_handler(event, f, f)
            return f

        return on

    def add_listener[Handler: Callable](self: Self, event: str, f: Handler) -> Handler:
        """Register the function `f` to the event name `event`:

        ```
        def data_handler(data):
            print(data)

        h = ee.add_listener("event", data_handler)
        ```

        By not supporting the decorator use case, this method has improved
        type safety over `EventEmitter#on`.

        Args:
            event: Event name to listen for.
            f: Handler to register.

        Returns:
            The handler `f`.
        """
        self._add_event_handler(event, f, f)
        return f

    def _add_event_handler(self: Self, event: str, k: Callable, v: Callable):
        # Fire 'new_listener' *before* adding the new listener!
        self.emit("new_listener", event, k)

        # Add the necessary function
        # Note that k and v are the same for `on` handlers, but
        # different for `once` handlers, where v is a wrapped version
        # of k which removes itself before calling k
        with self._lock:
            if event not in self._events:
                self._events[event] = OrderedDict()
            self._events[event][k] = v

    def add_listeners(
        self: Self,
        handlers: Iterable[tuple[str, Callable, bool]],
    ) -> None:
        """Registers a group of handlers as a single, atomic operation.

        Each entry is an `(event, f, once)` triple, where `event` is the
        event name, `f` is the handler, and `once` mirrors
        `EventEmitter#once` when `True` and `EventEmitter#on` when
        `False`:

        ```py
        ee.add_listeners([
            ("data", data_handler, False),
            ("ready", ready_handler, True),
        ])
        ```

        Entries are registered in order, and `new_listener` fires for each
        entry exactly as it does for `on` and `once`. If a `new_listener`
        handler raises, the whole group fails: entries the group added are
        removed and entries the group overwrote are restored to their
        previous handlers, synchronously, before the exception propagates.
        Listeners that other code registered independently---including
        listeners registered by `new_listener` handlers while the group
        was being added---are left untouched.

        Args:
            handlers: An iterable of `(event, f, once)` triples to
                register as one atomic group.

        Raises:
            Exception: Whatever a `new_listener` handler raised. The
                emitter is restored to its prior state before the
                exception propagates.
        """
        # Journals the first pre-batch state and the latest batch value
        # for each (event, handler) pair the group touches, so rollback
        # can tell entries the group overwrote apart from entries the
        # group added, and can tell both apart from entries other code
        # changed after the group touched them.
        journal: dict[tuple[str, Callable], list[Any]] = {}
        try:
            for event, f, once in handlers:
                v = self._once_handler(event, f) if once else f
                self._add_event_handler_journaled(event, f, v, journal)
        except BaseException:
            self._rollback_listeners(journal)
            raise

    def _add_event_handler_journaled(
        self: Self,
        event: str,
        k: Callable,
        v: Callable,
        journal: dict[tuple[str, Callable], list[Any]],
    ) -> None:
        # Fire 'new_listener' *before* adding the new listener!
        self.emit("new_listener", event, k)

        with self._lock:
            if event not in self._events:
                self._events[event] = OrderedDict()
            handlers = self._events[event]
            key = (event, k)
            if key in journal:
                journal[key][2] = v
            elif k in handlers:
                journal[key] = [True, handlers[k], v]
            else:
                journal[key] = [False, None, v]
            handlers[k] = v

    def _rollback_listeners(
        self: Self,
        journal: dict[tuple[str, Callable], list[Any]],
    ) -> None:
        with self._lock:
            for event, k in reversed(list(journal.keys())):
                had_old, old, new = journal[(event, k)]
                handlers = self._events.get(event)
                if handlers is None or handlers.get(k) is not new:
                    # Other code touched this entry after the group did;
                    # leave it alone.
                    continue
                if had_old:
                    handlers[k] = old
                else:
                    del handlers[k]
                    if not handlers:
                        del self._events[event]

    def _emit_run(
        self: Self,
        f: Callable,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> None:
        f(*args, **kwargs)

    def event_names(self: Self) -> set[str]:
        """Get a set of events that this emitter is listening to.

        Returns:
            A set of event names that currently have listeners.
        """
        return set(self._events.keys())

    def _emit_handle_potential_error(self: Self, event: str, error: Any) -> None:
        if event == "error":
            if isinstance(error, Exception):
                raise error
            else:
                raise PyeeError(f"Uncaught, unspecified 'error' event: {error}")

    def _call_handlers(
        self: Self,
        event: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> bool:
        handled = False

        with self._lock:
            funcs = list(self._events.get(event, OrderedDict()).values())
        for f in funcs:
            self._emit_run(f, args, kwargs)
            handled = True

        return handled

    def emit(
        self: Self,
        event: str,
        *args: Any,
        **kwargs: Any,
    ) -> bool:
        """Emit `event`, passing `*args` and `**kwargs` to each attached
        function. Returns `True` if any functions are attached to `event`;
        otherwise returns `False`.

        Example:

        ```py
        ee.emit('data', '00101001')
        ```

        Assuming `data` is an attached function, this will call
        `data('00101001')'`.

        Args:
            event: Event name to emit.
            args: Positional arguments passed to each handler.
            kwargs: Keyword arguments passed to each handler.

        Returns:
            `True` if any handlers are attached to `event`, otherwise
                `False`.

        Raises:
            Exception: When `event` is `"error"` and no handlers are
                attached, the first positional argument is raised if it is
                an `Exception`.
            PyeeError: When `event` is `"error"`, no handlers are attached,
                and the first positional argument is missing or is not an
                `Exception`.
        """
        handled = self._call_handlers(event, args, kwargs)

        if not handled:
            self._emit_handle_potential_error(event, args[0] if args else None)

        return handled

    def once(
        self: Self,
        event: str,
        f: Callable | None = None,
    ) -> Callable:
        """The same as `ee.on`, except that the listener is automatically
        removed after being called.

        Args:
            event: Event name to listen for once.
            f: Handler to register. Omit `f` to use this method as a
                decorator.

        Returns:
            The handler `f` when it is given. When `f` is omitted, a
                decorator that registers the decorated function and returns
                it.
        """

        def _wrapper(f: Callable) -> Callable:
            self._add_event_handler(event, f, self._once_handler(event, f))
            return f

        if f is None:
            return _wrapper
        else:
            return _wrapper(f)

    def _once_handler(self: Self, event: str, f: Callable) -> Callable:
        def g(
            *args: Any,
            **kwargs: Any,
        ) -> Any:
            with self._lock:
                # Check that the event wasn't removed already right
                # before the lock
                if event in self._events and f in self._events[event]:
                    self._remove_listener(event, f)
                else:
                    return None
            # f may return a coroutine, so we need to return that
            # result here so that emit can schedule it
            return f(*args, **kwargs)

        return g

    def _remove_listener(self: Self, event: str, f: Callable) -> None:
        """Naked unprotected removal."""
        if event in self._events:
            self._events[event].pop(f, None)
            if not self._events[event]:
                del self._events[event]

    def remove_listener(self: Self, event: str, f: Callable) -> None:
        """Removes the function `f` from `event`.
        If `f` is not registered to `event`, this has no effect.

        Args:
            event: Event name to remove `f` from.
            f: Handler to remove. Has no effect when `f` is not registered
                for `event`.
        """
        with self._lock:
            self._remove_listener(event, f)

    def remove_all_listeners(self: Self, event: str | None = None) -> None:
        """Remove all listeners attached to `event`.
        If `event` is `None`, remove all listeners on all events.

        Args:
            event: Event whose listeners are removed. `None` removes
                listeners for every event.
        """
        with self._lock:
            if event is not None:
                if event in self._events:
                    del self._events[event]
            else:
                self._events = {}

    def listeners(self: Self, event: str) -> list[Callable]:
        """Returns a list of all listeners registered to the `event`.

        Args:
            event: Event name.

        Returns:
            Handlers registered for `event`, in the order they were added.
        """
        return list(self._events.get(event, OrderedDict()).keys())

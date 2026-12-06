from typing import Any, cast
from unittest.mock import Mock, call

import pytest

from pyee import EventEmitter
from pyee.uplift import unwrap, uplift


class UpliftedEventEmitter(EventEmitter):
    pass


def test_uplift_emit():
    call_me = Mock()

    base_ee = EventEmitter()

    @base_ee.on("base_event")
    def base_handler():
        call_me("base event on base emitter")

    @base_ee.on("shared_event")
    def shared_base_handler():
        call_me("shared event on base emitter")

    uplifted_ee = uplift(UpliftedEventEmitter, base_ee)

    assert isinstance(uplifted_ee, UpliftedEventEmitter), "Returns an uplifted emitter"

    @uplifted_ee.on("uplifted_event")
    def uplifted_handler():
        call_me("uplifted event on uplifted emitter")

    @uplifted_ee.on("shared_event")
    def shared_uplifted_handler():
        call_me("shared event on uplifted emitter")

    # Events on uplifted proxy correctly
    assert uplifted_ee.emit("base_event")
    assert uplifted_ee.emit("shared_event")
    assert uplifted_ee.emit("uplifted_event")

    call_me.assert_has_calls(
        [
            call("base event on base emitter"),
            call("shared event on uplifted emitter"),
            call("shared event on base emitter"),
            call("uplifted event on uplifted emitter"),
        ]
    )

    call_me.reset_mock()

    # Events on underlying proxy correctly
    assert base_ee.emit("base_event")
    assert base_ee.emit("shared_event")
    assert base_ee.emit("uplifted_event")

    call_me.assert_has_calls(
        [
            call("base event on base emitter"),
            call("shared event on base emitter"),
            call("shared event on uplifted emitter"),
            call("uplifted event on uplifted emitter"),
        ]
    )

    call_me.reset_mock()

    # Quick check for unwrap
    unwrap(uplifted_ee)

    assert not hasattr(uplifted_ee, "unwrap")
    assert not hasattr(base_ee, "unwrap")

    assert not uplifted_ee.emit("base_event")
    assert uplifted_ee.emit("shared_event")
    assert uplifted_ee.emit("uplifted_event")

    assert base_ee.emit("base_event")
    assert base_ee.emit("shared_event")
    assert not base_ee.emit("uplifted_event")

    call_me.assert_has_calls(
        [
            # No listener for base event on uplifted
            call("shared event on uplifted emitter"),
            call("uplifted event on uplifted emitter"),
            call("base event on base emitter"),
            call("shared event on base emitter"),
            # No listener for uplifted event on uplifted
        ]
    )


@pytest.mark.parametrize("error_handling", ["new", "underlying", "neither"])
def test_exception_handling(error_handling):
    base_ee = EventEmitter()
    uplifted_ee = uplift(UpliftedEventEmitter, base_ee, error_handling=error_handling)

    # Exception handling always prefers uplifted
    base_error = Exception("base error")
    uplifted_error = Exception("uplifted error")

    # Hold my beer
    base_error_handler = Mock()
    cast(Any, base_ee)._emit_handle_potential_error = base_error_handler

    # Hold my other beer
    uplifted_error_handler = Mock()
    cast(Any, uplifted_ee)._emit_handle_potential_error = uplifted_error_handler

    base_ee.emit("error", base_error)
    uplifted_ee.emit("error", uplifted_error)

    if error_handling == "new":
        base_error_handler.assert_not_called()
        uplifted_error_handler.assert_has_calls(
            [call("error", base_error), call("error", uplifted_error)]
        )
    elif error_handling == "underlying":
        base_error_handler.assert_has_calls(
            [call("error", base_error), call("error", uplifted_error)]
        )
        uplifted_error_handler.assert_not_called()
    elif error_handling == "neither":
        base_error_handler.assert_called_once_with("error", base_error)
        uplifted_error_handler.assert_called_once_with("error", uplifted_error)
    else:
        raise Exception("unrecognized setting")  # noqa


@pytest.mark.parametrize(
    "proxy_new_listener", ["both", "neither", "forward", "backward"]
)
def test_proxy_new_listener(proxy_new_listener):
    call_me = Mock()

    base_ee = EventEmitter()

    uplifted_ee = uplift(
        UpliftedEventEmitter, base_ee, proxy_new_listener=proxy_new_listener
    )

    @base_ee.on("new_listener")
    def base_new_listener_handler(event, f):
        assert event in ("event", "new_listener")
        call_me("base new listener handler", f)

    @uplifted_ee.on("new_listener")
    def uplifted_new_listener_handler(event, f):
        assert event in ("event", "new_listener")
        call_me("uplifted new listener handler", f)

    def fresh_base_handler():
        pass

    def fresh_uplifted_handler():
        pass

    base_ee.on("event", fresh_base_handler)
    uplifted_ee.on("event", fresh_uplifted_handler)

    if proxy_new_listener == "both":
        call_me.assert_has_calls(
            [
                call("base new listener handler", fresh_base_handler),
                call("uplifted new listener handler", fresh_base_handler),
                call("uplifted new listener handler", fresh_uplifted_handler),
                call("base new listener handler", fresh_uplifted_handler),
            ]
        )
    elif proxy_new_listener == "neither":
        call_me.assert_has_calls(
            [
                call("base new listener handler", fresh_base_handler),
                call("uplifted new listener handler", fresh_uplifted_handler),
            ]
        )
    elif proxy_new_listener == "forward":
        call_me.assert_has_calls(
            [
                call("base new listener handler", fresh_base_handler),
                call("uplifted new listener handler", fresh_base_handler),
                call("uplifted new listener handler", fresh_uplifted_handler),
            ]
        )
    elif proxy_new_listener == "backward":
        call_me.assert_has_calls(
            [
                call("base new listener handler", fresh_base_handler),
                call("uplifted new listener handler", fresh_uplifted_handler),
                call("base new listener handler", fresh_uplifted_handler),
            ]
        )
    else:
        raise Exception("unrecognized proxy_new_listener")  # noqa


def test_two_independent_adapters_share_an_underlying():
    call_me = Mock()

    base_ee = EventEmitter()

    @base_ee.on("data")
    def base_handler(data):
        call_me("base", data)

    adapter_a = uplift(UpliftedEventEmitter, base_ee)
    adapter_b = uplift(UpliftedEventEmitter, base_ee)

    @adapter_a.on("data")
    def handler_a(data):
        call_me("a", data)

    @adapter_b.on("data")
    def handler_b(data):
        call_me("b", data)

    # A publish from the underlying reaches the base listener and each
    # adapter's own listener exactly once.
    assert base_ee.emit("data", "first")
    call_me.assert_has_calls(
        [
            call("base", "first"),
            call("a", "first"),
            call("b", "first"),
        ]
    )
    assert call_me.call_count == 3

    # Tear down the earlier relationship only.
    unwrap(adapter_a)

    assert not hasattr(adapter_a, "unwrap")
    assert hasattr(base_ee, "unwrap")
    assert hasattr(adapter_b, "unwrap")

    call_me.reset_mock()

    # A new publish from the underlying still reaches B once, but not A.
    assert base_ee.emit("data", "second")
    call_me.assert_has_calls([call("base", "second"), call("b", "second")])
    assert call_me.call_count == 2

    # A local publish on the detached A stays local and is not forwarded.
    call_me.reset_mock()
    assert adapter_a.emit("data", "local")
    call_me.assert_called_once_with("a", "local")

    call_me.reset_mock()

    # Only after the last relationship goes does the underlying restore
    # its original emit.
    unwrap(adapter_b)

    assert not hasattr(base_ee, "unwrap")

    assert base_ee.emit("data", "third")
    call_me.assert_called_once_with("base", "third")


def test_detached_adapter_does_not_leak_events_to_other_adapters():
    call_me = Mock()

    base_ee = EventEmitter()
    adapter_a = uplift(UpliftedEventEmitter, base_ee)
    adapter_b = uplift(UpliftedEventEmitter, base_ee)

    @adapter_a.on("ping")
    def handler_a():
        call_me("a")

    @adapter_b.on("ping")
    def handler_b():
        call_me("b")

    unwrap(adapter_a)

    call_me.reset_mock()

    # Emitting from a detached adapter never crosses another bridge.
    adapter_a.emit("ping")
    assert call_me.call_count == 1
    call_me.assert_called_once_with("a")

    # B is still bridged in both directions with the underlying.
    call_me.reset_mock()
    adapter_b.emit("ping")
    call_me.assert_called_once_with("b")


def test_listener_queries_remain_local_and_ordered():
    base_ee = EventEmitter()
    adapter_a = uplift(UpliftedEventEmitter, base_ee)
    adapter_b = uplift(UpliftedEventEmitter, base_ee)

    def base_first():
        pass

    def base_second():
        pass

    def a_first():
        pass

    def a_second():
        pass

    def b_handler():
        pass

    base_ee.on("data", base_first)
    adapter_a.on("data", a_first)
    base_ee.on("data", base_second)
    adapter_b.on("data", b_handler)
    adapter_a.on("data", a_second)

    assert base_ee.listeners("data") == [base_first, base_second]
    assert adapter_a.listeners("data") == [a_first, a_second]
    assert adapter_b.listeners("data") == [b_handler]

    adapter_a.remove_listener("data", a_first)
    assert adapter_a.listeners("data") == [a_second]
    assert base_ee.listeners("data") == [base_first, base_second]
    assert adapter_b.listeners("data") == [b_handler]


def test_unwrapping_the_underlying_removes_every_relationship():
    call_me = Mock()

    base_ee = EventEmitter()
    adapter_a = uplift(UpliftedEventEmitter, base_ee)
    adapter_b = uplift(UpliftedEventEmitter, base_ee)

    @adapter_a.on("data")
    def handler_a(data):
        call_me("a", data)

    @adapter_b.on("data")
    def handler_b(data):
        call_me("b", data)

    unwrap(base_ee)

    assert not hasattr(base_ee, "unwrap")
    assert not hasattr(adapter_a, "unwrap")
    assert not hasattr(adapter_b, "unwrap")

    base_ee.emit("data", "base")
    adapter_a.emit("data", "a")
    adapter_b.emit("data", "b")

    call_me.assert_has_calls([call("a", "a"), call("b", "b")])
    assert call_me.call_count == 2


def test_unwrap_during_dispatch_finishes_the_in_flight_event():
    call_me = Mock()

    base_ee = EventEmitter()
    adapter_a = uplift(UpliftedEventEmitter, base_ee)
    adapter_b = uplift(UpliftedEventEmitter, base_ee)

    @adapter_a.on("data")
    def handler_a(data):
        call_me("a", data)
        unwrap(adapter_a)

    @adapter_b.on("data")
    def handler_b(data):
        call_me("b", data)

    # The in-flight event still reaches every relationship captured when
    # the dispatch began, including A's handler.
    base_ee.emit("data", "in-flight")
    call_me.assert_has_calls(
        [call("a", "in-flight"), call("b", "in-flight")]
    )

    call_me.reset_mock()

    # Events emitted after the unwrap skip A entirely.
    base_ee.emit("data", "after")
    call_me.assert_called_once_with("b", "after")


def test_each_relationship_keeps_its_own_error_strategy():
    base_ee = EventEmitter()
    adapter_a = uplift(
        UpliftedEventEmitter, base_ee, error_handling="new"
    )
    adapter_b = uplift(
        UpliftedEventEmitter, base_ee, error_handling="underlying"
    )

    base_error_handler = Mock()
    cast(Any, base_ee)._emit_handle_potential_error = base_error_handler
    a_error_handler = Mock()
    cast(Any, adapter_a)._emit_handle_potential_error = a_error_handler
    b_error_handler = Mock()
    cast(Any, adapter_b)._emit_handle_potential_error = b_error_handler

    error = Exception("unhandled")
    base_ee.emit("error", error)

    # A's relationship says the new emitter handles unhandled errors,
    # while B's relationship still consults the underlying.
    a_error_handler.assert_called_once_with("error", error)
    base_error_handler.assert_called_once_with("error", error)
    b_error_handler.assert_not_called()


def test_each_relationship_keeps_its_own_new_listener_strategy():
    call_me = Mock()

    base_ee = EventEmitter()
    adapter_a = uplift(
        UpliftedEventEmitter, base_ee, proxy_new_listener="forward"
    )
    adapter_b = uplift(
        UpliftedEventEmitter, base_ee, proxy_new_listener="neither"
    )

    @adapter_a.on("new_listener")
    def a_new_listener(event, f):
        call_me("a", event)

    @adapter_b.on("new_listener")
    def b_new_listener(event, f):
        call_me("b", event)

    def handler():
        pass

    base_ee.on("data", handler)

    # A forwards new_listener from the underlying, B does not.
    call_me.assert_called_once_with("a", "data")


def test_shared_error_handler_is_invoked_once_per_emit():
    base_ee = EventEmitter()
    adapter_a = uplift(UpliftedEventEmitter, base_ee, error_handling="new")
    adapter_b = uplift(UpliftedEventEmitter, base_ee, error_handling="new")

    a_error_handler = Mock()
    cast(Any, adapter_a)._emit_handle_potential_error = a_error_handler
    b_error_handler = Mock()
    cast(Any, adapter_b)._emit_handle_potential_error = b_error_handler

    error = Exception("unhandled")
    base_ee.emit("error", error)

    a_error_handler.assert_called_once_with("error", error)
    b_error_handler.assert_called_once_with("error", error)


def test_deprecated_instance_unwrap_only_removes_its_relationship():
    base_ee = EventEmitter()
    adapter_a = uplift(UpliftedEventEmitter, base_ee)
    adapter_b = uplift(UpliftedEventEmitter, base_ee)

    with pytest.warns(DeprecationWarning):
        adapter_a.unwrap()

    assert not hasattr(adapter_a, "unwrap")
    assert hasattr(adapter_b, "unwrap")
    assert hasattr(base_ee, "unwrap")

    # Unwrapping again, or unwrapping an emitter that was never uplifted,
    # is a no-op.
    unwrap(adapter_a)
    unwrap(EventEmitter())

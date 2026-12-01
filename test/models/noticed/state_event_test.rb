require "test_helper"

class Noticed::StateEventTest < ActiveSupport::TestCase
  setup do
    @event = Noticed::Event.create!(type: "CommentNotifier", params: {foo: "bar"})
    @notification = Noticed::Notification.create!(
      event: @event,
      recipient: users(:one),
      type: "CommentNotifier::Notification"
    )
  end

  test "belongs to a notification and validates channel and decision" do
    state_event = Noticed::StateEvent.new(
      notification: @notification,
      channel: "read",
      active: true,
      observed_at: Time.current,
      applied_at: Time.current,
      sequence: 1,
      source: "device-a",
      decision: "applied",
      governed: true
    )

    assert state_event.valid?
    assert state_event.read_channel?
    assert_not state_event.seen_channel?
    assert state_event.governing?
  end

  test "rejects unknown channels and decisions" do
    state_event = Noticed::StateEvent.new(
      notification: @notification,
      channel: "bogus",
      observed_at: Time.current,
      applied_at: Time.current,
      sequence: 1,
      source: "device-a",
      decision: "bogus"
    )

    assert_not state_event.valid?
    assert_includes state_event.errors[:channel], "is not included in the list"
    assert_includes state_event.errors[:decision], "is not included in the list"
  end

  test "reception order scope sorts by sequence" do
    @notification.state_events.create!(
      channel: "read", active: true, observed_at: Time.current, applied_at: Time.current,
      sequence: 2, source: "device-a", decision: "stale", governed: false
    )
    @notification.state_events.create!(
      channel: "read", active: true, observed_at: Time.current, applied_at: Time.current,
      sequence: 1, source: "device-b", decision: "applied", governed: true
    )

    assert_equal [1, 2], @notification.state_events.reception_order.map(&:sequence)
    assert_equal [1], Noticed::StateEvent.governing.map(&:sequence)
  end
end

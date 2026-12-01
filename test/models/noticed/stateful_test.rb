require "test_helper"

class Noticed::StatefulTest < ActiveSupport::TestCase
  setup do
    @event = Noticed::Event.create!(type: "CommentNotifier", params: {foo: "bar"})
    @recipient = users(:one)
    @notification = Noticed::Notification.create!(
      event: @event,
      recipient: @recipient,
      type: "CommentNotifier::Notification"
    )
    @t = ->(point) { Time.at(1_000_000 + point) }
  end

  test "legacy mark_as_read still updates current state without writing state events" do
    assert_difference -> { Noticed::StateEvent.count }, 0 do
      @notification.mark_as_read!
    end
    assert @notification.reload.read?
  end

  test "first observation applies and records the effective time" do
    outcome = submit(channel: "seen", observed_at: @t.call(1), source: "device-a")

    assert_equal "applied", outcome.decision
    assert outcome.applied?
    assert @notification.reload.seen?
    assert_equal 1, @notification.seen_version
    assert_equal 1, outcome.sequence
    assert outcome.applied_at.present?
  end

  test "explicit revoke stores the actual effective time and clears the state" do
    submit(channel: "seen", observed_at: @t.call(4), source: "device-a", active: true)
    revoke = submit(channel: "seen", observed_at: @t.call(6), source: "admin-1", active: false)

    assert_equal "applied", revoke.decision
    assert revoke.applied_at.present?
    assert_nil @notification.reload.seen_at
    assert_not @notification.seen?
    assert_equal 2, @notification.seen_version
  end

  test "late observation arriving after a newer revoke is retained as stale history" do
    submit(channel: "seen", observed_at: @t.call(4), source: "device-a", active: true)
    submit(channel: "seen", observed_at: @t.call(6), source: "admin-1", active: false)
    late = submit(channel: "seen", observed_at: @t.call(5), source: "device-a", active: true)

    assert_equal "stale", late.decision
    assert_not late.applied?
    assert late.reason.present?
    assert_not @notification.reload.seen?
    # The expired action is still visible when querying the original history.
    assert_includes @notification.state_history.map(&:observed_at), @t.call(5)
  end

  test "read channel changes independently of seen history" do
    submit(channel: "seen", observed_at: @t.call(4), source: "device-a")
    submit(channel: "seen", observed_at: @t.call(6), source: "admin-1", active: false)
    submit(channel: "seen", observed_at: @t.call(5), source: "device-a")
    read = submit(channel: "read", observed_at: @t.call(7), source: "device-a")

    @notification.reload
    assert read.applied?
    assert @notification.read?
    assert_not @notification.seen?
    assert_equal 3, @notification.state_events.seen_channel.count
    assert_equal 1, @notification.state_events.read_channel.count
  end

  test "equal timestamps from different sources resolve deterministically by source" do
    mark = submit(channel: "seen", observed_at: @t.call(5), source: "device-b", active: true)
    clear = submit(channel: "seen", observed_at: @t.call(5), source: "device-a", active: false)

    assert mark.applied?
    assert_equal "conflict", clear.decision
    assert clear.applied?
    assert_not @notification.reload.seen?
  end

  test "conflict outcome is identical regardless of reception order" do
    other = new_notification
    clear = other.submit_state_action(
      channel: "seen", active: false, observed_at: @t.call(5), source: "device-a"
    )
    mark = other.submit_state_action(
      channel: "seen", active: true, observed_at: @t.call(5), source: "device-b"
    )

    assert clear.applied?
    assert_not mark.applied?
    assert_not other.reload.seen?
  end

  test "history shows reception sequence and collection time together" do
    submit(channel: "seen", observed_at: @t.call(4), source: "device-a")
    submit(channel: "seen", observed_at: @t.call(6), source: "admin-1", active: false)
    submit(channel: "seen", observed_at: @t.call(5), source: "device-a")

    history = @notification.state_history
    assert_equal [1, 2, 3], history.map(&:sequence)
    assert_equal [4, 6, 5], history.map { |event| event.observed_at.to_i - 1_000_000 }
  end

  test "idempotency key replay creates no new event" do
    submit(channel: "read", observed_at: @t.call(1), source: "device-a", idempotency_key: "key-1")

    assert_no_difference -> { Noticed::StateEvent.count } do
      replay = submit(channel: "read", observed_at: @t.call(1), source: "device-a", idempotency_key: "key-1")
      assert_equal "duplicate", replay.decision
    end
  end

  test "same source and timestamp without an idempotency key is also a duplicate" do
    submit(channel: "read", observed_at: @t.call(1), source: "device-a")

    assert_no_difference -> { Noticed::StateEvent.count } do
      replay = submit(channel: "read", observed_at: @t.call(1), source: "device-a")
      assert_equal "duplicate", replay.decision
    end
  end

  test "a rejected observation does not advance the channel version" do
    submit(channel: "seen", observed_at: @t.call(2), source: "admin-1", active: false)
    assert_equal 1, @notification.reload.seen_version

    submit(channel: "seen", observed_at: @t.call(1), source: "device-a", active: true)
    assert_equal 1, @notification.reload.seen_version
  end

  test "stale expected version cannot reset a newer state" do
    submit(channel: "seen", observed_at: @t.call(1), source: "device-a", active: true)
    submit(channel: "seen", observed_at: @t.call(2), source: "admin-1", active: false)

    stale = submit(
      channel: "seen", observed_at: @t.call(3), source: "old-device",
      active: true, expected_version: 1
    )
    assert_equal "version_conflict", stale.decision
    assert_not @notification.reload.seen?

    current = submit(
      channel: "seen", observed_at: @t.call(4), source: "new-device",
      active: true, expected_version: 2
    )
    assert current.applied?
    assert @notification.reload.seen?
  end

  test "a late observation is stale even when the expected version matches" do
    submit(channel: "seen", observed_at: @t.call(10), source: "device-a", active: true)
    late = submit(
      channel: "seen", observed_at: @t.call(5), source: "device-b",
      active: false, expected_version: 1
    )

    assert_equal "stale", late.decision
    assert @notification.reload.seen?
  end

  test "read can apply while seen is revoked within the same submission" do
    submit(channel: "seen", observed_at: @t.call(3), source: "admin-1", active: false)

    result = @notification.submit_state_actions(
      [
        {channel: "read", active: true, observed_at: @t.call(2), source: "device-a", idempotency_key: "r"},
        {channel: "seen", active: true, observed_at: @t.call(2), source: "device-a", idempotency_key: "s"}
      ]
    )

    read_outcome, seen_outcome = result.results
    assert read_outcome.applied?
    assert_equal "stale", seen_outcome.decision
    assert @notification.reload.read?
    assert_not @notification.seen?
  end

  test "batch over a relation reports every item and can be retried" do
    others = 2.times.map { new_notification }
    relation = Noticed::Notification.where(id: [@notification.id, others.map(&:id)].flatten)

    result = relation.submit_state_action(
      Noticed::State::Action.new(channel: "read", active: true, observed_at: @t.call(1), source: "device-a"),
      batch_id: "batch-1"
    )

    assert_equal 3, result.size
    assert result.all_applied?
    assert_equal 3, result.still_valid_ids.size
    assert(Noticed::StateEvent.where(batch_id: "batch-1").count == 3)
  end

  test "retrying a batch does not change prior decisions" do
    action = {channel: "read", active: true, observed_at: @t.call(1), source: "device-a", idempotency_key: "batch-key"}
    @notification.submit_state_action(action)

    assert_no_difference -> { Noticed::StateEvent.count } do
      outcome = @notification.submit_state_action(action)
      assert_equal "duplicate", outcome.decision
    end
    assert_includes @notification.class.where(id: @notification.id).submit_state_action(
      Noticed::State::Action.new(action)
    ).still_valid_ids, @notification.id
  end

  test "multi notification item batch returns independent outcomes" do
    second = new_notification
    items = [
      [@notification.id, {channel: "seen", active: true, observed_at: @t.call(1), source: "device-a"}],
      [second.id, {channel: "seen", active: true, observed_at: @t.call(2), source: "device-a"}]
    ]

    result = Noticed::Notification.submit_state_actions(items, batch_id: "batch-2")

    assert_equal 2, result.size
    assert result.all_applied?
    assert_equal [1, 1], result.results.map(&:version)
  end

  test "invalid action raises instead of writing an event" do
    assert_no_difference -> { Noticed::StateEvent.count } do
      assert_raises ActiveModel::ValidationError do
        @notification.submit_state_action(channel: "bogus", observed_at: @t.call(1), source: "device-a")
      end
    end
  end

  test "unread list still uses the same entry point and scope" do
    assert_includes users(:one).notifications.unread.map(&:id), @notification.id
    submit(channel: "read", observed_at: @t.call(1), source: "device-a", active: true)
    assert_not_includes users(:one).notifications.unread.map(&:id), @notification.id
  end

  private

  def submit(**attributes)
    @notification.submit_state_action(Noticed::State::Action.new(attributes))
  end

  def new_notification
    Noticed::Notification.create!(
      event: @event,
      recipient: @recipient,
      type: "CommentNotifier::Notification"
    )
  end
end

# frozen_string_literal: true

require "test_helper"

class Noticed::Deliverable::DeliverByTest < ActiveSupport::TestCase
  class TestDelivery < Noticed::Deliverable::DeliverBy; end

  test "#perform? returns true when before_enqueue is missing" do
    config = ActiveSupport::OrderedOptions.new.merge({})
    assert_equal true, TestDelivery.new(:test, config).perform?({})
  end

  test "#perform? returns false when before_enqueue throws" do
    config = ActiveSupport::OrderedOptions.new.merge({})
    config.before_enqueue = -> { throw :abort }
    assert_equal false, TestDelivery.new(:test, config).perform?({})
  end

  test "#perform? returns true when before_enqueue does not throw" do
    config = ActiveSupport::OrderedOptions.new.merge({})
    config.before_enqueue = -> { false }
    assert_equal true, TestDelivery.new(:test, config).perform?({})
  end

  test "#validate! only requires options to be set, not present" do
    deliver_by = Noticed::Deliverable::DeliverBy.new(:action_cable, ActiveSupport::OrderedOptions.new.merge(message: false))
    assert_nothing_raised { deliver_by.validate! }

    deliver_by = Noticed::Deliverable::DeliverBy.new(:action_cable, ActiveSupport::OrderedOptions.new.merge(message: nil))
    assert_raises(Noticed::ValidationError) { deliver_by.validate! }
  end

  test "#perform? takes context into account" do
    config = ActiveSupport::OrderedOptions.new.merge({})
    config.before_enqueue = -> { throw :abort if key?(:test_value) }
    assert_equal false, TestDelivery.new(:test, config).perform?({test_value: true})
    assert_equal true, TestDelivery.new(:test, config).perform?({other_value: true})
  end

  test "#resolve_option returns the configured value and :config source" do
    config = ActiveSupport::OrderedOptions.new.merge(wait: 5.minutes)
    deliver_by = TestDelivery.new(:test, config)
    assert_equal [5.minutes, :config], deliver_by.resolve_option(:wait, notification_double)
  end

  test "#resolve_option returns [nil, nil] when the option is not set anywhere" do
    deliver_by = TestDelivery.new(:test, ActiveSupport::OrderedOptions.new)
    assert_equal [nil, nil], deliver_by.resolve_option(:wait, notification_double)
  end

  test "#resolve_option prefers per-recipient selections over config" do
    recipient = users(:one)
    config = ActiveSupport::OrderedOptions.new.merge(wait: 5.minutes)
    deliver_by = TestDelivery.new(:test, config)
    options = {wait: {recipient => 1.minute}}
    assert_equal [1.minute, :recipient], deliver_by.resolve_option(:wait, notification_double(recipient), options)
  end

  test "#resolve_option treats a nil per-recipient selection as immediate and skips config" do
    recipient = users(:one)
    config = ActiveSupport::OrderedOptions.new.merge(wait: 5.minutes)
    deliver_by = TestDelivery.new(:test, config)
    options = {wait: {recipient => nil}}
    assert_equal [nil, :recipient], deliver_by.resolve_option(:wait, notification_double(recipient), options)
  end

  test "#resolve_option matches selections by GlobalID after serialization" do
    recipient = users(:one)
    config = ActiveSupport::OrderedOptions.new.merge(wait: 5.minutes)
    deliver_by = TestDelivery.new(:test, config)
    options = {wait: {recipient.to_gid_param => nil}}
    assert_equal [nil, :recipient], deliver_by.resolve_option(:wait, notification_double(User.find(recipient.id)), options)
  end

  test "#resolve_option falls back to config for recipients without a selection" do
    config = ActiveSupport::OrderedOptions.new.merge(wait: 5.minutes)
    deliver_by = TestDelivery.new(:test, config)
    options = {wait: {users(:one) => nil}}
    assert_equal [5.minutes, :config], deliver_by.resolve_option(:wait, notification_double(users(:two)), options)
  end

  test "#resolve_option supports selections scoped to a delivery method" do
    recipient = users(:one)
    config = ActiveSupport::OrderedOptions.new.merge(wait: 5.minutes)
    deliver_by = TestDelivery.new(:test, config)
    options = {wait: {test: {recipient => nil}, other: {recipient => 1.minute}}}
    assert_equal [nil, :recipient], deliver_by.resolve_option(:wait, notification_double(recipient), options)
  end

  test "#resolve_option reads per-recipient waits from config hashes" do
    recipient = users(:one)
    config = ActiveSupport::OrderedOptions.new.merge(wait: {recipient => 1.minute})
    deliver_by = TestDelivery.new(:test, config)
    assert_equal [1.minute, :config], deliver_by.resolve_option(:wait, notification_double(recipient))
    assert_equal [nil, nil], deliver_by.resolve_option(:wait, notification_double(users(:two)))
  end

  test "#resolve_option ignores per-recipient selections for contexts without a recipient" do
    config = ActiveSupport::OrderedOptions.new.merge(wait: 5.minutes)
    deliver_by = TestDelivery.new(:test, config)
    options = {wait: {users(:one) => nil}}
    assert_equal [5.minutes, :config], deliver_by.resolve_option(:wait, Object.new, options)
  end

  private

  def notification_double(recipient = nil)
    Struct.new(:recipient).new(recipient)
  end
end

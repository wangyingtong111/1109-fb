require "test_helper"

class DeliveryConditionTest < ActiveSupport::TestCase
  include ActiveJob::TestHelper

  class ConditionEmail < Noticed::DeliveryMethod
    class_attribute :delivered, default: []

    def deliver
      delivered << notification
    end
  end

  class ConditionSms < Noticed::DeliveryMethod
    class_attribute :delivered, default: []

    def deliver
      delivered << notification
    end
  end

  TEMPLATE_READS = []
  WITHDRAWAL_READS = []
  TEMPLATE_ALLOWED = [true]
  WITHDRAWN = [false]

  TEMPLATE = -> {
    TEMPLATE_READS << true
    TEMPLATE_ALLOWED.first
  }
  EMAIL_WITHDRAWN = -> {
    WITHDRAWAL_READS << :email
    WITHDRAWN.first
  }
  SMS_WITHDRAWN = -> {
    WITHDRAWAL_READS << :sms
    WITHDRAWN.first
  }

  class SharedConditionNotifier < Noticed::Event
    deliver_by :condition_email, class: "DeliveryConditionTest::ConditionEmail" do |config|
      config.if = {phase: :before_enqueue, name: :template, condition: -> { DeliveryConditionTest::TEMPLATE.call }}
      config.unless = {phase: :delivery, condition: DeliveryConditionTest::EMAIL_WITHDRAWN}
    end

    deliver_by :condition_sms, class: "DeliveryConditionTest::ConditionSms" do |config|
      config.if = {phase: :before_enqueue, name: :template, condition: -> { DeliveryConditionTest::TEMPLATE.call }}
      config.unless = {phase: :delivery, condition: DeliveryConditionTest::SMS_WITHDRAWN}
    end
  end

  class MutableConditionNotifier < Noticed::Event
    deliver_by :condition_email, class: "DeliveryConditionTest::ConditionEmail" do |config|
      config.if = {phase: :before_enqueue, condition: DeliveryConditionTest::TEMPLATE}
    end
  end

  setup do
    DeliveryConditionTest::TEMPLATE_READS.clear
    DeliveryConditionTest::WITHDRAWAL_READS.clear
    DeliveryConditionTest::TEMPLATE_ALLOWED[0] = true
    DeliveryConditionTest::WITHDRAWN[0] = false
    ConditionEmail.delivered = []
    ConditionSms.delivered = []
  end

  test "shares enqueue phase reads and evaluates withdrawals per delivery" do
    event = SharedConditionNotifier.with(message: "test").deliver(users(:one), enqueue_job: false)

    Noticed::EventJob.perform_now(event)
    assert_equal 1, TEMPLATE_READS.size

    WITHDRAWN[0] = true
    perform_enqueued_jobs

    assert_empty ConditionEmail.delivered
    assert_empty ConditionSms.delivered
    assert_equal [:email, :sms], WITHDRAWAL_READS
    assert_equal 1, TEMPLATE_READS.size

    notification = event.notifications.first.reload
    assert_equal "withdrawn", notification.delivery_status
    assert_equal "delivery", notification.rejected_phase
    assert_equal ["delivery", "enqueue"], notification.decision_phases.sort
    assert_equal false, notification.delivery_receipt.dig("delivery_methods", "condition_email", "transport", "entered")
  end

  test "delivers when the delivery phase condition allows it" do
    event = SharedConditionNotifier.with(message: "test").deliver(users(:one), enqueue_job: false)

    Noticed::EventJob.perform_now(event)
    perform_enqueued_jobs

    assert_equal 2, ConditionEmail.delivered.size + ConditionSms.delivered.size
    assert_equal "delivered", event.notifications.first.reload.delivery_status
    assert_equal 1, TEMPLATE_READS.size
    assert_equal [:email, :sms], WITHDRAWAL_READS
  end

  test "prepared jobs keep their original template decision" do
    event = MutableConditionNotifier.with(message: "test").deliver(users(:one), enqueue_job: false)
    deliver_by = MutableConditionNotifier.delivery_methods[:condition_email]
    original = deliver_by.config.if

    Noticed::EventJob.perform_now(event)
    deliver_by.config.if = {phase: :before_enqueue, condition: -> { false }}

    perform_enqueued_jobs

    assert_equal 1, ConditionEmail.delivered.size
    assert_equal 1, TEMPLATE_READS.size

    new_event = MutableConditionNotifier.with(message: "new").deliver(users(:one), enqueue_job: false)
    Noticed::EventJob.perform_now(new_event)
    assert_equal "enqueue", new_event.notifications.first.reload.rejected_phase
  ensure
    deliver_by&.config&.if = original
  end
end

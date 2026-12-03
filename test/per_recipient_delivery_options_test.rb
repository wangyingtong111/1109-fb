require "test_helper"

module ::Noticed
  class DeliveryMethods::TestExtra < DeliveryMethod
    def deliver
    end
  end
end

class PerRecipientDeliveryOptionsTest < ActiveSupport::TestCase
  include ActiveJob::TestHelper

  # Each recipient has their own rule: one waits 60 seconds, everyone else waits 120
  class LocalizedReviewNotifier < Noticed::Event
    deliver_by :test, wait: -> { (recipient.email == "one@example.org") ? 60.seconds : 120.seconds }
  end

  class ScheduledReviewNotifier < Noticed::Event
    deliver_by :test, wait: 60.seconds
  end

  class MultiChannelReviewNotifier < Noticed::Event
    deliver_by :test, wait: -> { 60.seconds }
    deliver_by :test_extra, wait_until: -> { 1.hour.from_now }
  end

  class TrackedWaitNotifier < Noticed::Event
    TRACKED_RECIPIENTS = []
    deliver_by :test, wait: -> { TRACKED_RECIPIENTS << recipient and 60.seconds }
  end

  class EphemeralReviewNotifier < Noticed::Ephemeral
    deliver_by :test, wait: -> { 60.seconds }
  end

  def delivery_jobs
    enqueued_jobs.select { |job| [Noticed::DeliveryMethods::Test, Noticed::DeliveryMethods::TestExtra].include?(job[:job]) }
  end

  def recipient_of(job)
    ActiveJob::Arguments.deserialize(job[:args])[1].recipient
  end

  def ephemeral_recipient_of(job)
    ActiveJob::Arguments.deserialize(job[:args]).last[:recipient]
  end

  test "per-recipient selection delivers immediately while others keep their configured wait" do
    freeze_time
    one, two = users(:one), users(:two)

    LocalizedReviewNotifier.deliver([one, two], wait: {one => nil})
    perform_enqueued_jobs

    one_job = delivery_jobs.find { |job| recipient_of(job) == one }
    two_job = delivery_jobs.find { |job| recipient_of(job) == two }

    assert_nil one_job[:at], "selected recipient's job should not wait"
    assert_in_delta 120.seconds.from_now.to_f, two_job[:at], 1
  end

  test "each recipient's selection source is readable" do
    one, two = users(:one), users(:two)
    event = LocalizedReviewNotifier.deliver([one, two], wait: {one => nil})

    deliver_by = LocalizedReviewNotifier.delivery_methods[:test]
    selections = {wait: {one.to_gid_param => nil}}

    value, source = deliver_by.resolve_option(:wait, event.notifications.find_by(recipient: one), selections)
    assert_nil value
    assert_equal :recipient, source

    value, source = deliver_by.resolve_option(:wait, event.notifications.find_by(recipient: two), selections)
    assert_equal 120.seconds, value
    assert_equal :config, source
  end

  test "changing the shared config only affects recipients without a local selection" do
    freeze_time
    one, two = users(:one), users(:two)
    deliver_by = ScheduledReviewNotifier.delivery_methods[:test]

    ScheduledReviewNotifier.deliver([one, two], wait: {one => nil})
    perform_enqueued_jobs
    assert_nil delivery_jobs.find { |job| recipient_of(job) == one }[:at]
    assert_in_delta 60.seconds.from_now.to_f, delivery_jobs.find { |job| recipient_of(job) == two }[:at], 1

    enqueued_jobs.clear
    deliver_by.config[:wait] = 30.seconds

    ScheduledReviewNotifier.deliver([one, two], wait: {one => nil})
    perform_enqueued_jobs
    assert_nil delivery_jobs.find { |job| recipient_of(job) == one }[:at]
    assert_in_delta 30.seconds.from_now.to_f, delivery_jobs.find { |job| recipient_of(job) == two }[:at], 1
  ensure
    deliver_by.config[:wait] = 60.seconds
  end

  test "per-recipient selections survive job serialization" do
    freeze_time
    one, two = users(:one), users(:two)

    LocalizedReviewNotifier.deliver([one, two], wait: {one => nil})

    payload = enqueued_jobs.find { |job| job[:job] == Noticed::EventJob }
    serialized_selections = payload["arguments"].last
    assert_equal({one.to_gid_param => nil}, serialized_selections["wait"].except("_aj_symbol_keys"))

    # Re-read the job from its serialized form, like a real queue would
    Noticed::EventJob.deserialize(payload).perform_now

    one_job = delivery_jobs.find { |job| recipient_of(job) == one }
    two_job = delivery_jobs.find { |job| recipient_of(job) == two }
    assert_nil one_job[:at]
    assert_in_delta 120.seconds.from_now.to_f, two_job[:at], 1
  end

  test "recipients left out of the plan get no job and their wait is never evaluated" do
    one, two = users(:one), users(:two)
    TrackedWaitNotifier::TRACKED_RECIPIENTS.clear

    TrackedWaitNotifier.deliver(one)
    perform_enqueued_jobs

    assert_equal 1, delivery_jobs.size
    assert_equal one, recipient_of(delivery_jobs.first)
    assert_equal [one], TrackedWaitNotifier::TRACKED_RECIPIENTS
  ensure
    TrackedWaitNotifier::TRACKED_RECIPIENTS.clear
  end

  test "selections can be scoped to a delivery method" do
    freeze_time
    one, two = users(:one), users(:two)

    MultiChannelReviewNotifier.deliver([one, two], wait: {test_extra: {one => nil}})
    perform_enqueued_jobs

    test_jobs = delivery_jobs.select { |job| job[:job] == Noticed::DeliveryMethods::Test }
    extra_jobs = delivery_jobs.select { |job| job[:job] == Noticed::DeliveryMethods::TestExtra }

    # The :test channel follows its configured rule for everyone
    assert_equal 2, test_jobs.size
    test_jobs.each { |job| assert_in_delta 60.seconds.from_now.to_f, job[:at], 1 }

    # The :test_extra channel delivers immediately for the selected recipient,
    # without the configured wait_until getting in the way
    one_extra = extra_jobs.find { |job| recipient_of(job) == one }
    two_extra = extra_jobs.find { |job| recipient_of(job) == two }
    assert_nil one_extra[:at]
    assert_in_delta 1.hour.from_now.to_f, two_extra[:at], 1
  end

  test "selections for recipients outside the plan do not leak to other members" do
    freeze_time
    one, two = users(:one), users(:two)
    outsider = User.create!(email: "outsider@example.org")

    LocalizedReviewNotifier.deliver([one, two], wait: {outsider => nil})

    # The selection travels with this event's job, naming the plan it applies to
    payload = enqueued_jobs.find { |job| job[:job] == Noticed::EventJob }
    assert_equal({outsider.to_gid_param => nil}, payload["arguments"].last["wait"].except("_aj_symbol_keys"))

    perform_enqueued_jobs

    # Nobody in the plan matches the selection, so everyone keeps their configured wait
    assert_in_delta 60.seconds.from_now.to_f, delivery_jobs.find { |job| recipient_of(job) == one }[:at], 1
    assert_in_delta 120.seconds.from_now.to_f, delivery_jobs.find { |job| recipient_of(job) == two }[:at], 1
  end

  test "a failed change leaves the previously enqueued arrangements intact" do
    freeze_time
    one, two = users(:one), users(:two)

    LocalizedReviewNotifier.deliver([one, two], wait: {one => nil})
    perform_enqueued_jobs

    queued_before = enqueued_jobs.dup

    # SimpleNotifier requires a :message param, so this change fails before enqueueing anything
    assert_raises(Noticed::ValidationError) { SimpleNotifier.deliver(one) }

    assert_equal queued_before, enqueued_jobs
    assert_nil delivery_jobs.find { |job| recipient_of(job) == one }[:at]
    assert_in_delta 120.seconds.from_now.to_f, delivery_jobs.find { |job| recipient_of(job) == two }[:at], 1
  end

  test "ephemeral notifiers resolve per-recipient selections at deliver time" do
    freeze_time
    one, two = users(:one), users(:two)

    EphemeralReviewNotifier.deliver([one, two], wait: {one => nil})

    assert_equal 2, delivery_jobs.size
    one_job = delivery_jobs.find { |job| ephemeral_recipient_of(job) == one }
    two_job = delivery_jobs.find { |job| ephemeral_recipient_of(job) == two }
    assert_nil one_job[:at]
    assert_in_delta 60.seconds.from_now.to_f, two_job[:at], 1
  end

  test "event-level wait option still delays the event job" do
    freeze_time
    assert_enqueued_with job: Noticed::EventJob, at: 5.minutes.from_now do
      LocalizedReviewNotifier.deliver(users(:one), wait: 5.minutes)
    end
  end
end

require "test_helper"

class Noticed::DeliveryTest < ActiveSupport::TestCase
  class ArchiveDelivery < Noticed::DeliveryMethod
    def deliver
    end
  end

  class StageNotifier < Noticed::Event
    deliver_by :archive, class: "Noticed::DeliveryTest::ArchiveDelivery"
    deliver_by :receipt
  end

  setup do
    @event = StageNotifier.deliver(users(:one), enqueue_job: false)
    @notification = @event.notifications.first
  end

  test "provisions a unique stage per event, notification and channel" do
    @event.provision_deliveries!

    assert_equal %w[archive receipt], @event.deliveries.order(:delivery_method).pluck(:delivery_method)
    assert_no_difference -> { Noticed::Delivery.count } do
      @event.provision_deliveries!
    end
  end

  test "marks a stage delivered only after the delivery job runs" do
    @event.provision_deliveries!
    stage = @event.deliveries.find_by!(delivery_method: "archive")

    assert stage.enqueued?
    assert_nil stage.delivered_at

    ArchiveDelivery.new.perform(:archive, @notification)

    assert stage.reload.delivered?
    assert_not_nil stage.delivered_at
  end

  test "retry_delivery on the event re-enqueues one business channel without a new stage" do
    @event.provision_deliveries!
    stage = @event.deliveries.find_by!(delivery_method: "archive")
    stage.update!(status: :delivered, delivered_at: Time.current)

    assert_difference -> { ActiveJob::Base.queue_adapter.enqueued_jobs.count }, 1 do
      jobs = @event.retry_delivery(:archive, status: :delivered)
      assert_equal 1, jobs.size
    end

    assert_equal 1, @event.deliveries.where(delivery_method: "archive").count
    assert stage.reload.enqueued?
    assert_nil stage.delivered_at
  end

  test "retry_delivery on the notification targets the original notification record" do
    @event.provision_deliveries!

    assert_difference -> { ActiveJob::Base.queue_adapter.enqueued_jobs.count }, 2 do
      @notification.retry_delivery
    end

    assert_equal @notification.id, @event.deliveries.pluck(:notification_id).uniq.first
  end

  test "retry_delivery raises for an unknown channel" do
    @event.provision_deliveries!

    error = assert_raises ArgumentError do
      @event.retry_delivery(:unknown)
    end
    assert_match(/Unknown delivery method/, error.message)
  end

  test "direct enqueue still reconciles against the same stage" do
    @event.provision_deliveries!
    deliver_by = @event.delivery_methods[:archive]

    assert_no_difference -> { Noticed::Delivery.count } do
      deliver_by.job(@notification).enqueue
    end

    ArchiveDelivery.new.perform(:archive, @notification)

    assert @event.deliveries.find_by!(delivery_method: "archive").delivered?
  end

  test "mark_delivered! is a no-op for ephemeral notifications" do
    ephemeral = EphemeralNotifier.with(message: "test")

    assert_nothing_raised do
      Noticed::Delivery.mark_delivered!(ephemeral.class::Notification.new(event: ephemeral), :test)
    end
    assert_equal 0, Noticed::Delivery.count
  end
end

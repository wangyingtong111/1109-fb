require "test_helper"

class EventJobTest < ActiveJob::TestCase
  setup do
    ActiveJob::Base.queue_adapter.enqueued_jobs.clear
  end

  module ::Noticed
    class DeliveryMethods::Test1 < DeliveryMethod; end

    class DeliveryMethods::Test2 < DeliveryMethod; end

    class BulkDeliveryMethods::Test1 < BulkDeliveryMethod; end

    class BulkDeliveryMethods::Test2 < BulkDeliveryMethod; end
  end

  class ::Noticed::DeliveryMethods::Archive < Noticed::DeliveryMethod
    def deliver
    end
  end

  class ::Noticed::DeliveryMethods::Receipt < Noticed::DeliveryMethod
    def deliver
    end
  end

  class ::Noticed::BulkDeliveryMethods::Announce < Noticed::BulkDeliveryMethod
    def deliver
    end
  end

  class TwoChannelEvent < Noticed::Event
    deliver_by :archive
    deliver_by :receipt
    bulk_deliver_by :announce
  end

  test "enqueues jobs for each notification and delivery method" do
    Noticed::EventJob.perform_now(noticed_notifications(:one).event)
    assert_enqueued_jobs 3
  end

  test "skips enqueueing jobs if before_enqueue raises an error" do
    notification = noticed_notifications(:one)
    event = notification.event
    event.class.deliver_by :test1 do |config|
      config.before_enqueue = -> { false }
    end
    event.class.deliver_by :test2 do |config|
      config.before_enqueue = -> { throw :abort }
    end

    Noticed::EventJob.perform_now(event)
    assert_enqueued_jobs 4

    event.class.delivery_methods.delete(:test1)
    event.class.delivery_methods.delete(:test2)
  end

  test "skips enqueueing bulk delivery job if before_enqueue raises an error" do
    notification = noticed_notifications(:one)
    event = notification.event
    event.class.bulk_deliver_by :test1 do |config|
      config.before_enqueue = -> { false }
    end
    event.class.bulk_deliver_by :test2 do |config|
      config.before_enqueue = -> { throw :abort }
    end

    Noticed::EventJob.perform_now(event)
    assert_enqueued_jobs 4

    event.class.bulk_delivery_methods.delete(:test1)
    event.class.bulk_delivery_methods.delete(:test2)
  end

  test "provisions one delivery stage per notification and delivery method" do
    event = TwoChannelEvent.deliver(users(:one), enqueue_job: false)
    assert_difference -> { Noticed::Delivery.count }, 3 do
      Noticed::EventJob.perform_now(event)
    end

    stages = event.deliveries.reload
    assert_equal %w[archive receipt], stages.individual.order(:delivery_method).pluck(:delivery_method)
    assert_equal ["announce"], stages.bulk.pluck(:delivery_method)
    assert(stages.all?(&:enqueued?))
    assert_enqueued_jobs 3
  end

  test "reprocessing an event only fills missing stages and keeps finished history" do
    event = TwoChannelEvent.deliver(users(:one), enqueue_job: false)
    Noticed::EventJob.perform_now(event)

    event.deliveries.individual.find_by!(delivery_method: "archive").update!(status: :delivered, delivered_at: Time.current)
    ActiveJob::Base.queue_adapter.enqueued_jobs.clear

    assert_no_difference -> { Noticed::Delivery.count } do
      Noticed::EventJob.perform_now(event)
    end

    assert event.deliveries.individual.find_by!(delivery_method: "archive").delivered?
    assert_enqueued_jobs 2
  end

  test "enqueued stages stay distinguishable from delivered ones regardless of array size" do
    event = TwoChannelEvent.deliver(users(:one), enqueue_job: false)
    Noticed::EventJob.perform_now(event)

    delivered = event.deliveries.individual.find_by!(delivery_method: "archive")
    delivered.update!(status: :delivered, delivered_at: Time.current)

    assert_equal ["archive"], event.deliveries.delivered.pluck(:delivery_method)
    assert_equal %w[announce receipt], event.deliveries.enqueued.order(:delivery_method).pluck(:delivery_method)
    assert_not_nil delivered.reload.delivered_at
    assert_nil event.deliveries.individual.find_by!(delivery_method: "receipt").delivered_at
  end

  test "bulk pre-check is independent of dispatch order" do
    event = TwoChannelEvent.deliver(users(:one), enqueue_job: false)

    event.provision_deliveries!
    event.deliveries.bulk.find_by!(delivery_method: "announce").update!(status: :delivered, delivered_at: Time.current)

    Noticed::EventJob.perform_now(event)

    assert event.deliveries.bulk.find_by!(delivery_method: "announce").delivered?
    assert_enqueued_jobs 2
  end
end

require "test_helper"

class DeliverableInheritanceTest < ActiveSupport::TestCase
  class MemoryDelivery < Noticed::DeliveryMethod
    class_attribute :deliveries, default: []

    def deliver
      deliveries << config
    end
  end

  class BaseNotice < Noticed::Event
    deliver_by :memory,
      class: "DeliverableInheritanceTest::MemoryDelivery",
      queue: :base_queue,
      wait: 10,
      policy: "P",
      format: {revision: "A"}

    deliver_by :receipt,
      class: "DeliverableInheritanceTest::MemoryDelivery",
      queue: :receipt
  end

  class RegionalNotice < BaseNotice
    deliver_by :memory, format: {revision: "B"}
  end

  class OtherRegionalNotice < BaseNotice
  end

  class ClearedNotice < RegionalNotice
    deliver_by :memory, wait: nil, format: {revision: nil}
  end

  class LeafNotice < ClearedNotice
  end

  setup do
    MemoryDelivery.deliveries = []
  end

  test "a subclass can override part of an inherited channel without changing the parent or siblings" do
    assert_equal "B", RegionalNotice.delivery_methods[:memory].config[:format][:revision]
    assert_equal "A", BaseNotice.delivery_methods[:memory].config[:format][:revision]
    assert_equal "A", OtherRegionalNotice.delivery_methods[:memory].config[:format][:revision]

    assert_equal RegionalNotice, RegionalNotice.delivery_methods[:memory].source(:format, :revision)
    assert_equal :local, RegionalNotice.delivery_methods[:memory].source_type(:format, :revision)
    assert_includes RegionalNotice.delivery_methods[:memory].overridden_paths, [:format, :revision]

    assert_equal :receipt, RegionalNotice.delivery_methods[:receipt].config[:queue]
    assert_equal :receipt, BaseNotice.delivery_methods[:receipt].config[:queue]
  end

  test "entries added to the parent later are inherited until locally overridden" do
    BaseNotice.delivery_methods[:memory].config[:format][:translation] = "later"
    BaseNotice.delivery_methods[:memory].config[:wait] = 20

    assert_equal "later", RegionalNotice.delivery_methods[:memory].config[:format][:translation]
    assert_equal "later", OtherRegionalNotice.delivery_methods[:memory].config[:format][:translation]
    assert_equal 20, RegionalNotice.delivery_methods[:memory].config[:wait]
    assert_equal "B", RegionalNotice.delivery_methods[:memory].config[:format][:revision]

    assert_equal :inherited, RegionalNotice.delivery_methods[:memory].source_type(:wait)
  ensure
    BaseNotice.delivery_methods[:memory].config[:format].delete(:translation)
    BaseNotice.delivery_methods[:memory].config[:wait] = 10
  end

  test "an explicit clear is retained through deeper subclasses and can report its source" do
    assert_nil LeafNotice.delivery_methods[:memory].config[:format][:revision]
    assert_nil LeafNotice.delivery_methods[:memory].config[:wait]

    assert LeafNotice.delivery_methods[:memory].cleared?(:format, :revision)
    assert LeafNotice.delivery_methods[:memory].cleared?(:wait)
    assert_equal :cleared, LeafNotice.delivery_methods[:memory].source_type(:format, :revision)
    assert_equal ClearedNotice, LeafNotice.delivery_methods[:memory].source(:format, :revision)

    assert_equal "A", BaseNotice.delivery_methods[:memory].config[:format][:revision]
    assert_equal "A", OtherRegionalNotice.delivery_methods[:memory].config[:format][:revision]
  end

  test "removing a local override restores the inherited value" do
    child = Class.new(RegionalNotice)
    child.delivery_methods[:memory].config[:format][:revision] = "C"

    assert_equal "C", child.delivery_methods[:memory].config[:format][:revision]
    assert_equal "A", BaseNotice.delivery_methods[:memory].config[:format][:revision]

    child.delivery_methods[:memory].config.remove_override(:format)

    assert_equal "A", child.delivery_methods[:memory].config[:format][:revision]
    assert_equal :inherited, child.delivery_methods[:memory].source_type(:format, :revision)
  end

  test "a prepared job keeps its schedule and effective configuration after the parent changes" do
    notification = Struct.new(:event, :recipient).new(RegionalNotice.new, users(:one))
    job = RegionalNotice.delivery_methods[:memory].job(notification)
    scheduled_at = job.scheduled_at

    assert_equal "base_queue", job.queue_name
    assert_equal "P", job.noticed_config_snapshot["values"]["policy"]

    BaseNotice.delivery_methods[:memory].config[:policy] = "Q"
    BaseNotice.delivery_methods[:memory].config[:wait] = 30
    BaseNotice.delivery_methods[:memory].config[:format][:translation] = "later"

    assert_equal scheduled_at, job.scheduled_at
    job.perform_now

    delivered = MemoryDelivery.deliveries.last
    assert_equal "P", delivered[:policy]
    assert_nil delivered[:format][:translation]

    new_job = RegionalNotice.delivery_methods[:memory].job(notification)
    assert_equal "Q", new_job.noticed_config_snapshot["values"]["policy"]
    assert_equal 30, (new_job.scheduled_at - Time.now).round
  ensure
    BaseNotice.delivery_methods[:memory].config[:policy] = "P"
    BaseNotice.delivery_methods[:memory].config[:wait] = 10
    BaseNotice.delivery_methods[:memory].config[:format].delete(:translation)
  end
end

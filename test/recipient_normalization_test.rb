require "test_helper"

class RecipientNormalizationTest < ActiveSupport::TestCase
  class SourceNotifier < Noticed::Event
    deliver_by :archive, class: "Noticed::DeliveryMethods::Test"
    deliver_by :receipt, class: "Noticed::DeliveryMethods::Test"
  end

  setup do
    @member = User.create!(id: 7, email: "member-seven@example.org")
    @desk = Account.create!(id: 7, name: "desk-seven")
  end

  test "deduplicates by polymorphic identity and preserves sources" do
    sources = {
      staff: Noticed::RecipientSource.new(:staff, [@member], channels: [:archive]),
      desk: Noticed::RecipientSource.new(:desk, [@member, @desk], channels: [:receipt])
    }

    event = SourceNotifier.with(message: "announcement").deliver(sources,
      normalize_recipients: true, enqueue_job: false)

    assert_equal 2, event.notifications.count
    assert_equal 2, event.notifications_count
    assert_equal ["User", "Account"], event.notifications.order(:id).pluck(:recipient_type)

    member = event.notifications.find_by(recipient_type: "User")
    desk = event.notifications.find_by(recipient_type: "Account")

    assert_equal ["staff", "desk"], member.recipient_sources
    assert_equal ["desk"], desk.recipient_sources
    assert_equal [:archive, :receipt], member.delivery_channels
    assert_equal [:receipt], desk.delivery_channels
  end

  test "plain recipient lists keep the legacy contract" do
    event = SourceNotifier.with(message: "legacy").deliver([@member, @member, @desk], enqueue_job: false)

    assert_equal 3, event.notifications.count
  end

  test "an explicit list can opt into normalization" do
    event = SourceNotifier.with(message: "deduplicated").deliver([@member, @member, @desk],
      normalize_recipients: true, enqueue_job: false)

    assert_equal 2, event.notifications.count
    assert_equal ["User", "Account"], event.notifications.order(:id).pluck(:recipient_type)
  end

  test "preview remains stable while publish recomputes membership" do
    member_list = [@member]
    desk_list = [@member, @desk]
    sources = {
      staff: Noticed::RecipientSource.new(:staff, member_list, channels: [:archive]),
      desk: Noticed::RecipientSource.new(:desk, desk_list, channels: [:receipt])
    }

    plan = SourceNotifier.new.recipient_plan_for(sources)
    preview = plan.preview.map(&:to_h)

    member_list.delete(@member)
    plan.publish

    assert_equal [["desk"], [:receipt]],
      plan.final.select { |entry| entry.recipient_type == "User" }.map { |entry| [entry.sources, entry.channels] }
    assert_equal 1, plan.explain(:staff).length
    assert_equal 1, preview.count { |entry| entry["sources"].include?("staff") }
  end

  test "channel exclusions belong to their source" do
    sources = [
      Noticed::RecipientSource.new(:a, [@member], channels: [:archive, :receipt], except: [:receipt]),
      Noticed::RecipientSource.new(:b, [@member], channels: [:receipt])
    ]

    plan = Noticed::RecipientPlan.new(sources, notifier: SourceNotifier.new)
    plan.publish

    assert_equal ["a", "b"], plan.final.first.sources
    assert_equal [:archive, :receipt], plan.final.first.channels
  end

  test "event jobs use the channels selected in the plan" do
    sources = {
      staff: Noticed::RecipientSource.new(:staff, [@member], channels: [:archive]),
      desk: Noticed::RecipientSource.new(:desk, [@member, @desk], channels: [:receipt])
    }
    event = SourceNotifier.with(message: "jobs").deliver(sources,
      normalize_recipients: true, enqueue_job: false)

    jobs = event.notifications.flat_map do |notification|
      Noticed::EventJob.new.send(:delivery_jobs_for, event, notification)
    end

    assert_equal [:archive, :receipt, :receipt], jobs.map { |job| job.arguments.first }
  end

  test "retrying with another source does not recreate notification associations" do
    event = SourceNotifier.with(message: "retry").deliver({
      staff: Noticed::RecipientSource.new(:staff, [@member], channels: [:archive])
    }, normalize_recipients: true, enqueue_job: false)

    assert_no_difference "Noticed::Notification.count" do
      event.deliver({
        desk: Noticed::RecipientSource.new(:desk, [@member], channels: [:receipt])
      }, normalize_recipients: true, enqueue_job: false)
    end

    assert_equal ["desk"], event.notifications.find_by(recipient_type: "User").recipient_sources
  end

  test "recipient attributes deduplicate identity, not just integer id" do
    attributes = SourceNotifier.new.recipient_attributes_for([@member, @member, @desk])

    assert_equal ["User", "Account"], attributes.map { |attribute| attribute[:recipient_type] }
  end
end

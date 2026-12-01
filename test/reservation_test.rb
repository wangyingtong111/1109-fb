require "helper"

class ReservationTest < TestCaseClass
  include FriendlyId::Test

  class Manual < ActiveRecord::Base
    extend FriendlyId
    friendly_id :name, use: [:slugged, :reservation]
  end

  class DraftOnly < ActiveRecord::Base
    self.table_name = "cities"
    extend FriendlyId
    friendly_id :name, use: [:slugged, :draft]
  end

  def model_class
    Manual
  end

  test "explicit reservation holds the slug against other records" do
    transaction do
      holder = model_class.new(name: "desk")
      reserved = holder.reserve_friendly_id!

      assert_equal "desk", reserved
      assert_equal 1, FriendlyId::SlugReservation.count

      rival = model_class.create!(name: "desk")
      assert_match(/\Adesk-.+/, rival.slug)
    end
  end

  test "the holder can still claim its own reserved slug on publish" do
    transaction do
      holder = model_class.new(name: "desk")
      holder.reserve_friendly_id!
      holder.save!

      assert_equal "desk", holder.slug
    end
  end

  test "releasing a reservation makes the slug available again" do
    transaction do
      holder = model_class.new(name: "desk")
      holder.reserve_friendly_id!
      holder.release_friendly_id!("desk")

      assert_equal 0, FriendlyId::SlugReservation.count
      assert_equal "desk", model_class.create!(name: "desk").slug
    end
  end

  test "reserving the same slug twice is idempotent" do
    transaction do
      holder = model_class.new(name: "desk")
      holder.reserve_friendly_id!
      holder.reserve_friendly_id!

      assert_equal 1, FriendlyId::SlugReservation.count
      assert_equal ["desk"], holder.slug_reservations.map(&:slug)
    end
  end

  test "reservations never create slug history rows" do
    transaction do
      holder = model_class.new(name: "desk")
      holder.reserve_friendly_id!

      assert_equal 0, FriendlyId::Slug.count
      assert_equal 1, FriendlyId::SlugReservation.count
    end
  end

  test "ordinary slug generation is unchanged when no reservation exists" do
    with_instance_of(model_class) do |record|
      assert_equal "a-b-c", record.slug
      assert_equal 0, FriendlyId::SlugReservation.count
    end
  end

  test "draft proposals alone do not confer reservation rights" do
    transaction do
      draft = DraftOnly.new(name: "desk")
      draft.save_draft

      assert_equal "desk", DraftOnly.create!(name: "desk").slug
      assert_equal 0, FriendlyId::SlugReservation.count
    end
  end

  private

  def transaction
    ActiveRecord::Base.transaction do
      yield
      raise ActiveRecord::Rollback
    end
  end
end

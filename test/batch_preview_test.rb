require "helper"

class BatchPreviewTest < TestCaseClass
  include FriendlyId::Test

  class HistoryPage < ActiveRecord::Base
    self.table_name = "manuals"

    extend FriendlyId
    friendly_id :slug_candidates, use: [:slugged, :history]

    attr_writer :slug_candidates

    def slug_candidates
      @slug_candidates || [name]
    end
  end

  class PlainPage < ActiveRecord::Base
    self.table_name = "cities"

    extend FriendlyId
    friendly_id :slug_candidates, use: :slugged

    def slug_candidates
      [name, code]
    end
  end

  class ReservedPage < ActiveRecord::Base
    self.table_name = "cities"

    extend FriendlyId
    friendly_id :slug_candidates, use: [:slugged, :reserved], reserved_words: %w[desk case]

    def slug_candidates
      [name, code]
    end
  end

  class NumericPage < ActiveRecord::Base
    self.table_name = "cities"

    extend FriendlyId
    friendly_id :slug_candidates, use: :slugged
    friendly_id_config.treat_numeric_as_conflict = true

    def slug_candidates
      [name, code]
    end
  end

  class ScopedCity < ActiveRecord::Base
    self.table_name = "cities"
  end

  class ScopedRestaurant < ActiveRecord::Base
    self.table_name = "restaurants"

    extend FriendlyId
    belongs_to :city, class_name: "ScopedCity", foreign_key: :city_id
    friendly_id :name, use: [:scoped, :history], scope: :city
  end

  def model_class
    HistoryPage
  end

  test "respects each page's own candidate priority regardless of input order" do
    transaction do
      page_a = model_class.new(name: "page a")
      page_a.slug_candidates = %w[desk case]
      page_b = model_class.new(name: "page b")
      page_b.slug_candidates = %w[desk]

      preview = FriendlyId::BatchPreview.new([page_b, page_a])

      assert_equal %w[desk case], preview.allocation_for(page_a).candidates.map(&:slug)
      assert_equal %w[desk], preview.allocation_for(page_b).candidates.map(&:slug)
      assert_equal "case", preview.allocation_for(page_a).slug
      assert_equal "desk", preview.allocation_for(page_b).slug
      assert preview.ok?
    end
  end

  test "produces the same allocation when the input order is reversed" do
    transaction do
      page_a = model_class.new(name: "page a")
      page_a.slug_candidates = %w[desk case]
      page_b = model_class.new(name: "page b")
      page_b.slug_candidates = %w[desk]

      reversed = FriendlyId::BatchPreview.new([page_a, page_b])

      assert_equal "case", reversed.allocation_for(page_a).slug
      assert_equal "desk", reversed.allocation_for(page_b).slug
    end
  end

  test "keeps an earlier public slug for the more constrained record" do
    transaction do
      flexible = model_class.new(name: "flexible")
      flexible.slug_candidates = %w[desk case]
      constrained = model_class.new(name: "constrained")
      constrained.slug_candidates = %w[desk]

      preview = FriendlyId::BatchPreview.new([flexible, constrained])

      assert_equal "desk", preview.allocation_for(constrained).slug
      assert_equal "case", preview.allocation_for(flexible).slug
    end
  end

  test "does not write records or slug history while previewing" do
    transaction do
      page_a = model_class.new(name: "page a")
      page_a.slug_candidates = %w[desk case]
      page_b = model_class.new(name: "page b")
      page_b.slug_candidates = %w[desk]

      FriendlyId::BatchPreview.new([page_a, page_b])

      assert page_a.new_record?
      assert page_b.new_record?
      assert_equal 0, model_class.count
      assert_equal 0, FriendlyId::Slug.count
    end
  end

  test "commits every allocation atomically and keeps older slugs findable" do
    transaction do
      existing = model_class.create!(name: "legacy")
      existing.slug_candidates = ["renamed"]
      existing.slug = nil
      existing.save!
      assert model_class.friendly.find("legacy")

      page_a = model_class.new(name: "page a")
      page_a.slug_candidates = %w[desk case]
      page_b = model_class.new(name: "page b")
      page_b.slug_candidates = %w[desk]

      preview = FriendlyId::BatchPreview.new([page_a, page_b])
      preview.commit!

      assert_equal "case", page_a.reload.slug
      assert_equal "desk", page_b.reload.slug
      assert model_class.friendly.find("legacy")
      assert model_class.friendly.find("renamed")
      assert model_class.friendly.find("case")
      assert model_class.friendly.find("desk")
    end
  end

  test "only committed slugs enter the history table" do
    transaction do
      page_a = model_class.new(name: "page a")
      page_a.slug_candidates = %w[desk case]
      page_b = model_class.new(name: "page b")
      page_b.slug_candidates = %w[desk]

      FriendlyId::BatchPreview.new([page_a, page_b])
      assert_equal 0, FriendlyId::Slug.count

      FriendlyId::BatchPreview.new([page_a, page_b]).commit!

      assert_equal %w[case desk], FriendlyId::Slug.pluck(:slug).sort
    end
  end

  test "rejects the whole batch and saves nothing when a slug is taken in the meantime" do
    transaction do
      page_a = model_class.new(name: "page a")
      page_a.slug_candidates = %w[desk case]
      page_b = model_class.new(name: "page b")
      page_b.slug_candidates = %w[desk]

      preview = FriendlyId::BatchPreview.new([page_a, page_b])
      model_class.create!(name: "case")

      error = assert_raises(FriendlyId::BatchPreview::CommitError) { preview.commit! }
      assert_equal [page_a], error.allocations.map(&:record)
      assert page_a.new_record?
      assert page_b.new_record?
      assert_equal 1, model_class.count
      assert_equal %w[case], FriendlyId::Slug.pluck(:slug)
    end
  end

  test "reports which allocation is affected by a slug frozen in history" do
    transaction do
      model_class.create!(name: "case")
      page_a = model_class.new(name: "page a")
      page_a.slug_candidates = %w[desk case]
      page_b = model_class.new(name: "page b")
      page_b.slug_candidates = %w[desk]

      preview = FriendlyId::BatchPreview.new([page_a, page_b])

      refute preview.ok?
      assert_equal [page_a], preview.conflicts.map(&:record)
      allocation = preview.allocation_for(page_a)
      desk_candidate = allocation.candidates.find { |candidate| candidate.slug == "desk" }
      case_candidate = allocation.candidates.find { |candidate| candidate.slug == "case" }
      assert_equal :batch, desk_candidate.blocker.reason
      assert_equal :history, case_candidate.blocker.reason
      assert_equal "case", case_candidate.blocker.slug
      assert_equal "desk", preview.allocation_for(page_b).slug
    end
  end

  test "explains the shared restriction when no legal choice remains" do
    transaction do
      model_class.create!(name: "desk")
      another = model_class.new(name: "another")
      another.slug_candidates = %w[desk]

      preview = FriendlyId::BatchPreview.new([another])

      assert_equal [another], preview.conflicts.map(&:record)
      blockers = preview.allocation_for(another).blockers
      assert_equal [:history], blockers.map(&:reason)
      assert_equal "desk", blockers.first.slug
      assert blockers.first.message.include?("frozen in the history")
    end
  end

  test "attributes a batch collision to the allocation that claimed the slug" do
    transaction do
      first = model_class.new(name: "first")
      first.slug_candidates = %w[desk]
      second = model_class.new(name: "second")
      second.slug_candidates = %w[desk]

      preview = FriendlyId::BatchPreview.new([first, second])

      assert_equal "desk", preview.allocation_for(first).slug
      refute preview.allocation_for(second).ok?
      blocker = preview.allocation_for(second).blockers.first
      assert_equal :batch, blocker.reason
      assert_equal first, blocker.owner.record
    end
  end

  test "marks reserved candidates without renaming to an arbitrary slug" do
    transaction do
      page = ReservedPage.new(name: "desk", code: "case")

      preview = FriendlyId::BatchPreview.new([page])

      refute preview.ok?
      assert_equal [:reserved, :reserved], preview.allocation_for(page).blockers.map(&:reason)
      assert_nil preview.allocation_for(page).slug
    end
  end

  test "reports a current slug holder for models without history" do
    transaction do
      PlainPage.create!(name: "taken", code: "alpha")
      clash = PlainPage.new(name: "taken", code: "beta")

      preview = FriendlyId::BatchPreview.new([clash])

      assert_equal "beta", preview.allocation_for(clash).slug
      blocker = preview.allocation_for(clash).candidates.first.blocker
      assert_equal :current, blocker.reason
      assert_equal "taken", blocker.slug
    end
  end

  test "leaves the ordinary single-record save behavior unchanged" do
    transaction do
      first = PlainPage.create!(name: "shared", code: "one")
      second = PlainPage.create!(name: "shared", code: "two")

      assert_equal "shared", first.slug
      assert_equal "two", second.slug
    end
  end

  test "reports purely numeric candidates as conflicts when configured" do
    transaction do
      page = NumericPage.new(name: "123", code: "real")

      preview = FriendlyId::BatchPreview.new([page])

      assert_equal "real", preview.allocation_for(page).slug
      numeric = preview.allocation_for(page).candidates.first
      assert_equal :numeric, numeric.blocker.reason
    end
  end

  test "can be previewed repeatedly without mutating candidate availability" do
    transaction do
      page_a = model_class.new(name: "page a")
      page_a.slug_candidates = %w[desk case]
      page_b = model_class.new(name: "page b")
      page_b.slug_candidates = %w[desk]

      2.times do
        preview = FriendlyId::BatchPreview.new([page_a, page_b])
        assert_equal "case", preview.allocation_for(page_a).slug
        assert_equal "desk", preview.allocation_for(page_b).slug
      end
      assert_equal 0, FriendlyId::Slug.count
    end
  end

  test "allows equal slugs across scopes but reports collisions within one scope" do
    transaction do
      city_one = ScopedCity.create!(name: "one")
      city_two = ScopedCity.create!(name: "two")

      first = ScopedRestaurant.new(name: "desk", city_id: city_one.id)
      second = ScopedRestaurant.new(name: "desk", city_id: city_one.id)
      elsewhere = ScopedRestaurant.new(name: "desk", city_id: city_two.id)

      preview = FriendlyId::BatchPreview.new([first, second, elsewhere])

      assert_equal "desk", preview.allocation_for(first).slug
      assert_equal "desk", preview.allocation_for(elsewhere).slug
      refute preview.allocation_for(second).ok?
      assert_equal :batch, preview.allocation_for(second).blockers.first.reason
    end
  end
end

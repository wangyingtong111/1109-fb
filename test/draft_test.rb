require "helper"

class DraftTest < TestCaseClass
  include FriendlyId::Test

  class Manual < ActiveRecord::Base
    extend FriendlyId
    friendly_id :slug_candidates, use: [:slugged, :history, :draft]

    def slug_candidates
      [name, [name, code.to_s]]
    end
  end

  class BlockedManual < Manual
    validate -> { errors.add(:name, "blocked") if name == "blocked" }
  end

  class StrictManual < Manual
    validates :name, presence: true
  end

  def model_class
    Manual
  end

  test "saving a draft proposes candidates without assigning a slug" do
    transaction do
      record = model_class.new(name: "desk", code: "A1")

      assert record.save_draft
      assert_nil record.slug
      assert_equal ["desk", "desk-a1"], record.slug_proposals.map(&:slug)
      assert_equal 0, FriendlyId::Slug.count
    end
  end

  test "draft saves do not write slug history" do
    transaction do
      record = model_class.create_draft!(name: "desk", code: "A1")
      record.name = "desk two"
      record.code = "A2"
      record.save_draft!

      assert_nil record.slug
      assert_equal 0, FriendlyId::Slug.count
      assert_equal ["desk-two", "desk-two-a2"], record.slug_proposals.map(&:slug)
    end
  end

  test "regular saves keep generating slugs as before" do
    with_instance_of(model_class) do |record|
      refute_nil record.slug
      assert_equal 1, record.slugs.count
      assert_equal 0, record.slug_proposals.count
    end
  end

  test "publishing decides the slug against the rules effective at publish time" do
    transaction do
      draft = model_class.new(name: "desk", code: "A1")
      draft.save_draft

      # A formally published record claims the first candidate in the meantime.
      formal = model_class.create!(name: "desk", code: "B9")
      assert_equal "desk", formal.slug

      receipt = draft.publish!

      assert_equal "desk-a1", draft.slug
      assert_equal "desk-a1", receipt.current_slug
      assert formal.reload.slug == "desk"
    end
  end

  test "only real publications appear in history" do
    transaction do
      draft = model_class.new(name: "desk", code: "A1")
      draft.save_draft

      assert_equal [], FriendlyId::Slug.where(sluggable_id: draft.id).map(&:slug)

      draft.publish!

      assert_equal [draft.slug], FriendlyId::Slug.where(sluggable_id: draft.id).map(&:slug)
    end
  end

  test "the receipt separates candidates from the current formal slug" do
    transaction do
      formal = model_class.create!(name: "desk", code: "B9")
      draft = model_class.new(name: "desk", code: "A1")
      receipt = draft.save_draft && draft.draft_receipt

      assert_equal ["desk", "desk-a1"], receipt.candidate_slugs
      assert_nil receipt.current_slug
      refute receipt.published?

      desk = receipt.candidates.find { |candidate| candidate.slug == "desk" }
      alternative = receipt.candidates.find { |candidate| candidate.slug == "desk-a1" }
      refute desk.available?
      assert alternative.available?
      assert_equal "desk-a1", receipt.available_candidate.slug
      assert_equal formal.slug, "desk"
    end
  end

  test "a published receipt still exposes the earlier proposal and formal slug" do
    transaction do
      draft = model_class.new(name: "desk", code: "A1")
      draft.save_draft
      model_class.create!(name: "desk", code: "B9")

      receipt = draft.publish!

      assert receipt.published?
      assert_equal "desk-a1", receipt.current_slug
      assert_equal ["desk", "desk-a1"], receipt.candidate_slugs
      assert_equal ["desk", "desk-a1"], draft.slug_proposals.map(&:slug)
    end
  end

  test "withdrawing a draft removes proposals but never public history" do
    transaction do
      draft = model_class.new(name: "desk", code: "A1")
      draft.save_draft
      draft.publish!
      history_before = FriendlyId::Slug.where(sluggable_id: draft.id).count

      draft.withdraw_draft

      assert_equal 0, draft.slug_proposals.count
      assert_equal history_before, FriendlyId::Slug.where(sluggable_id: draft.id).count
    end
  end

  test "a failed publication leaves no trace in slug history" do
    transaction do
      draft = BlockedManual.new(name: "thing", code: "A1")
      draft.save_draft
      before = FriendlyId::Slug.count

      draft.name = "blocked"
      assert_raises(ActiveRecord::RecordInvalid) { draft.publish! }

      assert_equal before, FriendlyId::Slug.count
      assert draft.slug_proposals.any?
    end
  end

  test "a failed draft save stores neither slug nor proposals" do
    transaction do
      draft = StrictManual.new(name: nil, code: "A1")

      refute draft.save_draft
      assert_nil draft.slug
      assert_equal 0, FriendlyId::SlugProposal.count
      assert_equal 0, FriendlyId::Slug.count
    end
  end

  test "history and active candidates are stored in disjoint tables" do
    transaction do
      draft = model_class.new(name: "desk", code: "A1")
      draft.save_draft
      draft.publish!

      assert_equal "friendly_id_slug_proposals", FriendlyId::SlugProposal.table_name
      assert_equal "friendly_id_slugs", FriendlyId::Slug.table_name

      proposal_rows = FriendlyId::SlugProposal.where(sluggable_id: draft.id)
      history_rows = FriendlyId::Slug.where(sluggable_id: draft.id)

      assert_equal ["desk", "desk-a1"], proposal_rows.map(&:slug)
      assert_equal [draft.slug], history_rows.map(&:slug)

      # Proposals must never be reachable through the history lookup space.
      refute model_class.friendly.exists?("desk") unless draft.slug == "desk"
      assert model_class.friendly.exists?(draft.slug)
    end
  end

  test "draft proposals do not reserve slugs for other records" do
    transaction do
      draft = model_class.new(name: "desk", code: "A1")
      draft.save_draft

      rival = model_class.create!(name: "desk", code: "B9")

      assert_equal "desk", rival.slug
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

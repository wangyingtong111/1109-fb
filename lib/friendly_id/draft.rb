require "friendly_id/slug_proposal"
require "friendly_id/draft_receipt"

module FriendlyId
  # @guide begin
  #
  # ## Drafts: Proposing Slugs Before Publication
  #
  # The {FriendlyId::Draft Draft} module separates *proposing* a slug from
  # *publishing* one. It is meant for workflows where a record may be prepared
  # over several days and reviewed before it gets a public URL.
  #
  # Saving a draft stores the record's normalized slug candidates in a separate
  # table ({FriendlyId::SlugProposal}) but leaves the record's own slug column
  # untouched and never writes to the {FriendlyId::History history} table.
  # Candidate proposals do not reserve slugs and do not conflict with anything;
  # they are a planning artifact only.
  #
  # The actual slug is decided later, at publication time, by running the
  # candidates through the rules that are effective then.
  #
  # ### Example
  #
  #     class Document < ActiveRecord::Base
  #       extend FriendlyId
  #       friendly_id :slug_candidates, use: [:slugged, :history, :draft]
  #
  #       def slug_candidates
  #         [:name, [:name, :code]]
  #       end
  #     end
  #
  #     document = Document.new(name: "Desk", code: "A1")
  #     receipt = document.save_draft
  #     document.slug              # => nil  (no public address yet)
  #     receipt.candidate_slugs    # => ["desk", "desk-a1"]
  #     receipt.published?         # => false
  #
  #     # Later, once the document is approved:
  #     receipt = document.publish!
  #     document.slug              # => "desk" (decided against current rules)
  #     receipt.current_slug       # => "desk"
  #
  # @guide end
  module Draft
    # Class-level helpers added when the Draft add-on is in use.
    module ClassMethods
      # Build and persist a new record as a draft. See {Draft#save_draft}.
      def create_draft(attributes = {}, &block)
        record = new(attributes, &block)
        record.save_draft
        record
      end

      # Bang version of {#create_draft}; raises on validation failure.
      def create_draft!(attributes = {}, &block)
        record = new(attributes, &block)
        record.save_draft!
        record
      end
    end

    # Configures the model instance to use the Draft add-on.
    def self.setup(model_class)
      model_class.friendly_id_config.use :slugged
    end

    def self.included(model_class)
      model_class.class_eval do
        extend ClassMethods
        has_many :slug_proposals, -> { order(position: :asc) }, **{
          as: :sluggable,
          dependent: :destroy,
          class_name: SlugProposal.to_s
        }
      end
    end

    # The normalized candidate slugs for this record, evaluated right now from
    # the configured base method. This performs no database writes.
    def draft_candidate_slugs
      candidates = FriendlyId::Candidates.new(self, send(friendly_id_config.base))
      candidates.to_a
    end

    # Persist the record as a draft.
    #
    # The record's business attributes are saved normally so work can continue
    # later, but no slug is generated and no history is written. The current
    # candidate slugs are stored as proposals for review.
    #
    # Returns a boolean, like Active Record's +save+.
    def save_draft(**options)
      draft_save(:save, **options)
    end

    # Bang version of {#save_draft}; raises on validation failure.
    def save_draft!(**options)
      draft_save(:save!, **options)
    end

    # Withdraw the draft by discarding its proposed candidates.
    #
    # This only removes {FriendlyId::SlugProposal proposal} rows. It never
    # touches published slugs or history, so no public deletion is recorded.
    def withdraw_draft
      slug_proposals.delete_all
      true
    end

    # Publish the record, deciding its slug against the currently effective
    # rules.
    #
    # The whole operation runs in a transaction: if publication fails, neither
    # the slug column nor the history table is changed, so the failed attempt
    # is invisible to the public history.
    #
    # Returns a {FriendlyId::DraftReceipt} describing the candidates and the
    # now-effective slug.
    def publish!
      transaction do
        send "#{friendly_id_config.slug_column}=", nil
        save!
        draft_receipt
      end
    end

    # Build a {FriendlyId::DraftReceipt} without changing any state.
    #
    # Candidate availability is evaluated live against the published slug
    # space, while the stored proposals remain a separate, historical planning
    # record.
    def draft_receipt
      stored = slug_proposals.order(position: :asc).map(&:slug)
      candidate_slugs = stored.any? ? stored : draft_candidate_slugs
      FriendlyId::DraftReceipt.new(self, candidate_slugs, slug_generator)
    end

    # While saving a draft, suppress the usual automatic slug generation so
    # that saving the record does not create a public address.
    def should_generate_new_friendly_id?
      return false if draft_mode?
      super
    end

    private

    def draft_save(save_method, **options)
      @friendly_id_draft_mode = true
      transaction do
        success = public_send(save_method, **options)
        replace_slug_proposals(draft_candidate_slugs) if success
        success
      end
    ensure
      @friendly_id_draft_mode = false
    end

    def replace_slug_proposals(slugs)
      slug_proposals.delete_all
      slugs.each_with_index do |slug, position|
        attributes = {
          slug: slug,
          position: position,
          sluggable_id: id,
          sluggable_type: self.class.base_class.to_s
        }
        attributes[:scope] = serialized_scope if friendly_id_config.uses?(:scoped)
        SlugProposal.create!(attributes)
      end
      slug_proposals.reload
    end

    def draft_mode?
      defined?(@friendly_id_draft_mode) && @friendly_id_draft_mode
    end
  end
end

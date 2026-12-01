module FriendlyId
  # A slug candidate proposed for a record that has not been published yet.
  #
  # Slug proposals are never consulted when resolving slug conflicts and they
  # never participate in {FriendlyId::History history} lookups. They exist only
  # to let staff review candidate URLs while a record is still a draft.
  #
  # @see FriendlyId::Draft
  class SlugProposal < ActiveRecord::Base
    belongs_to :sluggable, polymorphic: true

    def sluggable
      sluggable_type.constantize.unscoped { super }
    end

    def to_param
      slug
    end
  end
end

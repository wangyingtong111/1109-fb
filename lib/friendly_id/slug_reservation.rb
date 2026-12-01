module FriendlyId
  # A slug that has been explicitly reserved for a record before publication.
  #
  # Unlike {FriendlyId::SlugProposal proposals}, reservations are honored by the
  # slug generator: a reserved slug is treated as unavailable for every other
  # record. A reservation is only created through an explicit opt-in
  # ({FriendlyId::Reservation#reserve_friendly_id!}), so ordinary draft
  # proposals never gain reservation powers on their own.
  #
  # @see FriendlyId::Reservation
  class SlugReservation < ActiveRecord::Base
    belongs_to :sluggable, polymorphic: true

    def sluggable
      sluggable_type.constantize.unscoped { super }
    end

    def to_param
      slug
    end
  end
end

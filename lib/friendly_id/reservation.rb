require "friendly_id/slug_reservation"
require "friendly_id/slug_generator"

module FriendlyId
  # A slug generator that treats explicitly reserved slugs as conflicts.
  class ReservationGenerator < SlugGenerator
    def initialize(scope, config, reservation_relation)
      super(scope, config)
      @reservation_relation = reservation_relation
    end

    def available?(slug)
      super && !@reservation_relation.exists?(slug: slug)
    end
  end

  # @guide begin
  #
  # ## Reservations: Explicitly Holding a Slug Before Publication
  #
  # Ordinary draft proposals ({FriendlyId::Draft}) never reserve a slug; any
  # other record can still claim it. Some businesses nevertheless need to hold
  # a name in advance. The {FriendlyId::Reservation Reservation} module provides
  # that as an explicit, separate action.
  #
  # Reserved slugs are stored in their own table
  # ({FriendlyId::SlugReservation}) and are treated as conflicts by the slug
  # generator for every other record. A reservation only comes into existence
  # by calling {#reserve_friendly_id!}, so merely proposing candidates can
  # never reserve anything.
  #
  # ### Example
  #
  #     class Document < ActiveRecord::Base
  #       extend FriendlyId
  #       friendly_id :name, use: [:slugged, :reservation]
  #     end
  #
  #     document = Document.new(name: "Desk")
  #     document.reserve_friendly_id!   # => "desk"
  #     Document.create!(name: "Desk").slug  # => "desk-<uuid>"
  #
  # @guide end
  module Reservation
    def self.setup(model_class)
      model_class.friendly_id_config.use :slugged
    end

    def self.included(model_class)
      model_class.class_eval do
        has_many :slug_reservations, **{
          as: :sluggable,
          dependent: :destroy,
          class_name: SlugReservation.to_s
        }
      end
    end

    # Explicitly reserve a slug for this record.
    #
    # When no argument is given the record's configured base is used. The
    # first available candidate is held in {FriendlyId::SlugReservation} and
    # becomes a conflict for other records. Returns the reserved slug.
    def reserve_friendly_id!(candidate = nil)
      persist_without_slug! if new_record?
      candidates = FriendlyId::Candidates.new(self, candidate || send(friendly_id_config.base))
      slug = slug_generator.generate(candidates) || resolve_friendly_id_conflict(candidates)
      existing = slug_reservations.where(slug: slug)
      existing = existing.where(scope: serialized_scope) if friendly_id_config.uses?(:scoped)
      return slug if existing.exists?
      attributes = {
        slug: slug,
        sluggable_id: id,
        sluggable_type: self.class.base_class.to_s
      }
      attributes[:scope] = serialized_scope if friendly_id_config.uses?(:scoped)
      SlugReservation.create!(attributes)
      slug
    end

    # Persist the record so it has an identity for the reservation, without
    # generating a public slug as a side effect.
    def persist_without_slug!
      @friendly_id_suppress_slug = true
      save!
    ensure
      @friendly_id_suppress_slug = false
    end

    def should_generate_new_friendly_id?
      return false if defined?(@friendly_id_suppress_slug) && @friendly_id_suppress_slug
      super
    end
    private :persist_without_slug!, :should_generate_new_friendly_id?

    # Release a previously reserved slug. Only this record's reservation is
    # removed; published slugs and history are unaffected.
    def release_friendly_id!(slug)
      relation = slug_reservations.where(slug: slug)
      relation = relation.where(scope: serialized_scope) if friendly_id_config.uses?(:scoped)
      relation.destroy_all
      true
    end

    private

    # Wrap the standard generator so explicit reservations count as conflicts
    # for every record except the one holding them.
    def slug_generator
      relation = SlugReservation.where(sluggable_type: self.class.base_class.to_s)
      relation = relation.where.not(sluggable_id: id) unless new_record?
      if friendly_id_config.uses?(:scoped)
        relation = relation.where(scope: serialized_scope)
      end
      ReservationGenerator.new(scope_for_slug_generator, friendly_id_config, relation)
    end
  end
end

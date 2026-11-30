# frozen_string_literal: true

module FastJsonapi
  # Holds the state that belongs to a single serialized JSON:API document.
  #
  # A document keeps track of:
  #
  #   * the document-local identifiers (`lid`) declared for records that have
  #     not been persisted yet, so primary data, relationship linkage and
  #     `included` resources all resolve to the same identity;
  #   * the resources already added to `included`, so a record is only rendered
  #     once per document.
  #
  # Every serializer instantiation builds its own document. The state is never
  # shared between serializer instances, therefore local identifiers and the
  # included-resource cache are always scoped to a single rendered document.
  class Document
    # @param local_ids [Hash{Object => #to_s}] mapping of a record to the
    #   document-local identifier it declares
    def initialize(local_ids = nil)
      @local_ids = local_ids || {}
      @lid_claims = {}
      @included_objects = {}
    end

    # Returns the document-local identifier declared for a record, if any.
    #
    # @param record [Object]
    # @return [String, nil]
    def local_id_for(record)
      lid = @local_ids[record]
      lid && lid.to_s
    end

    # Registers a record as the owner of a `(type, lid)` pair.
    #
    # The same record may claim the pair as many times as it is referenced
    # (primary data, relationship linkage, included). A different record
    # claiming an already owned pair raises {JSONAPI::Serializer::LidConflictError}
    # instead of silently re-pointing a relationship.
    #
    # @param record [Object]
    # @param record_type [Symbol, String]
    # @param lid [String]
    def register_local_id!(record, record_type, lid)
      key = [record_type.to_sym, lid]
      owner = @lid_claims[key]
      if owner && !equal_record?(owner, record)
        raise JSONAPI::Serializer::LidConflictError.new(lid, record_type)
      end

      @lid_claims[key] = record
    end

    # Marks a record as rendered in `included` and reports whether it was
    # already present.
    #
    # Persisted records are deduplicated through their `(type, id)` identity,
    # while records carrying a local identifier are deduplicated through
    # `(type, lid)`.
    #
    # @param record [Object]
    # @param record_type [Symbol, String]
    # @param id [String, nil]
    # @param lid [String, nil]
    # @return [Boolean] true when the record was already included
    def included?(record, record_type, id, lid)
      key = if lid
              [:lid, record_type.to_sym, lid]
            else
              [:id, record_type.to_sym, id]
            end

      existing = @included_objects[key]
      if existing.nil?
        @included_objects[key] = record
        false
      else
        true
      end
    end

    private

    def equal_record?(record, other)
      # Identity comparison on purpose: value-style `==` (for example
      # ActiveRecord considers two unsaved records of the same class equal)
      # would otherwise hide a genuine collision between distinct objects.
      record.equal?(other)
    end
  end
end

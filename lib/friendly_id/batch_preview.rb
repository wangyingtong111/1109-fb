require "friendly_id/candidates"

module FriendlyId
  # Previews slug assignments for a whole batch of records without writing
  # anything to the database.
  #
  # A batch preview evaluates each record's slug candidates in the exact order
  # declared by the record's own `slug_candidates` method, checks them against
  # the live uniqueness scope (current slugs and, when using {FriendlyId::History},
  # frozen slug history) and resolves conflicts *within* the batch as well.
  #
  # Because no record is saved during a preview, no temporary slug history is
  # ever created. The ordinary single-record save path in {FriendlyId::Slugged}
  # is left completely untouched.
  #
  # @example
  #   preview = FriendlyId::BatchPreview.new([page_a, page_b])
  #   preview.allocations.each do |allocation|
  #     puts allocation.slug if allocation.ok?
  #   end
  #
  #   if preview.ok?
  #     preview.commit! # one transaction, all-or-nothing
  #   end
  class BatchPreview
    # Raised by {BatchPreview#commit!} when a slug that was free at preview
    # time has been taken by another action before the batch was committed.
    class CommitError < StandardError
      # @return [Array<FriendlyId::BatchPreview::Allocation>] the allocations
      #   whose slug is no longer available.
      attr_reader :allocations

      def initialize(allocations)
        @allocations = allocations
        super(build_message(allocations))
      end

      private

      def build_message(allocations)
        details = allocations.map do |allocation|
          slug = allocation.slug || allocation.candidates.map(&:slug).last
          "#{allocation.record_label} can no longer use #{slug.inspect}"
        end
        "batch commit aborted, conflicting allocation(s): #{details.join("; ")}"
      end
    end

    # Explains why a single candidate cannot be used.
    class Blocker
      # @return [:reserved, :numeric, :history, :current, :batch] the kind of
      #   restriction that rules the candidate out.
      attr_reader :reason
      # @return [Object, nil] the record (or batch allocation) that currently
      #   owns the slug, when known.
      attr_reader :owner
      # @return [String] the slug that is blocked.
      attr_reader :slug

      def initialize(reason, slug, owner = nil)
        @reason = reason
        @slug = slug
        @owner = owner
      end

      # @return [String] a human readable explanation of the restriction.
      def message
        case reason
        when :reserved
          "slug #{slug.inspect} is reserved"
        when :numeric
          "slug #{slug.inspect} is purely numeric and configured as a conflict"
        when :history
          "slug #{slug.inspect} is frozen in the history of #{label(owner)}"
        when :current
          "slug #{slug.inspect} is currently used by #{label(owner)}"
        when :batch
          "slug #{slug.inspect} is already assigned within this batch to #{label(owner)}"
        else
          "slug #{slug.inspect} is unavailable"
        end
      end

      private

      def label(owner)
        return "another record" if owner.nil?
        return owner.record_label if owner.respond_to?(:record_label)
        "#{owner.class}##{owner.id || "new"}"
      end
    end

    # One candidate together with the evaluation result for its record.
    class Candidate
      # @return [String] the normalized candidate slug.
      attr_reader :slug
      # @return [FriendlyId::BatchPreview::Blocker, nil] why the candidate is
      #   not usable, or nil when it is free.
      attr_accessor :blocker

      def initialize(slug, blocker = nil)
        @slug = slug
        @blocker = blocker
      end

      # @return [Boolean] whether the candidate can currently be used.
      def available?
        blocker.nil?
      end
    end

    # The preview outcome for a single record.
    class Allocation
      # @return [ActiveRecord::Base] the record the allocation belongs to.
      attr_reader :record
      # @return [Array<FriendlyId::BatchPreview::Candidate>] the record's
      #   candidates in their declared priority order, with availability
      #   annotations.
      attr_reader :candidates

      def initialize(record, candidates)
        @record = record
        @candidates = candidates
      end

      # @return [String, nil] the slug that would be assigned, or nil when no
      #   candidate is usable.
      def slug
        chosen&.slug
      end

      # @return [FriendlyId::BatchPreview::Candidate, nil] the chosen candidate.
      def chosen
        candidates.find(&:available?)
      end

      # @return [Boolean] whether at least one candidate is usable.
      def ok?
        !slug.nil?
      end

      # @return [Array<FriendlyId::BatchPreview::Blocker>] the restrictions that
      #   rule out every candidate, in candidate order. Empty when the
      #   allocation has a usable slug.
      def blockers
        candidates.map(&:blocker).compact
      end

      # @return [String] a stable label useful in error messages.
      def record_label
        "#{record.class}##{record.id || "new"}"
      end
    end

    # @param records [Array<ActiveRecord::Base>] records that use the
    #   {FriendlyId::Slugged} module. The order of this array never changes the
    #   outcome; each record's own candidate priority is always respected.
    def initialize(records)
      @records = Array(records)
      @allocations = build_allocations
      plan
    end

    # @return [Array<FriendlyId::BatchPreview::Allocation>] the evaluated
    #   allocation for every record, in the order the records were given.
    attr_reader :allocations

    # @return [Boolean] whether every record has at least one usable candidate.
    def ok?
      allocations.all?(&:ok?)
    end

    # @return [Array<FriendlyId::BatchPreview::Allocation>] the allocations that
    #   could not be satisfied.
    def conflicts
      allocations.reject(&:ok?)
    end

    # @param record [ActiveRecord::Base] one of the previewed records.
    # @return [FriendlyId::BatchPreview::Allocation, nil] its allocation.
    def allocation_for(record)
      allocations.find { |allocation| allocation.record.equal?(record) }
    end

    # Writes every previewed slug in a single database transaction.
    #
    # Availability is re-checked against the database and against the rest of
    # the batch right before writing, so a slug taken by another action after
    # the preview causes the whole batch to be rejected and nothing is saved.
    #
    # @raise [FriendlyId::BatchPreview::CommitError] if any previewed slug is no
    #   longer available or if any record had no usable candidate.
    # @return [Array<ActiveRecord::Base>] the saved records.
    def commit!
      raise CommitError, conflicts unless conflicts.empty?

      stale = recheck
      raise CommitError, stale unless stale.empty?

      ActiveRecord::Base.transaction do
        allocations.each do |allocation|
          freeze(allocation)
        end
      end
      allocations.map(&:record)
    end

    private

    def build_allocations
      @records.map do |record|
        base = record.public_send(record.friendly_id_config.base)
        candidates = FriendlyId::Candidates.new(record, base)
        evaluated = candidates.map { |slug| Candidate.new(slug, database_blocker(record, slug)) }
        Allocation.new(record, evaluated)
      end
    end

    # Most-constrained-first allocation: the record that declared the fewest
    # fallback candidates goes first, so a slug that is someone's only option is
    # never taken by a record that still has another candidate to fall back to.
    # The input order of the batch never changes the outcome.
    def plan
      claims = {}
      order = allocations.sort_by { |allocation| [allocation.candidates.size, stable_key(allocation.record)] }
      order.each do |allocation|
        allocation.candidates.each do |candidate|
          next unless candidate.available?

          key = claim_key(allocation.record, candidate.slug)
          holder = claims[key]
          if holder
            candidate.blocker = Blocker.new(:batch, candidate.slug, holder)
          else
            claims[key] = allocation
            break
          end
        end
      end
    end

    def recheck
      claims = {}
      allocations.select(&:ok?).each_with_object([]) do |allocation, stale|
        chosen = allocation.chosen
        chosen.blocker = database_blocker(allocation.record, chosen.slug)

        key = claim_key(allocation.record, chosen.slug)
        if !chosen.available?
          stale << allocation
        elsif claims.key?(key)
          chosen.blocker = Blocker.new(:batch, chosen.slug, claims[key])
          stale << allocation
        else
          claims[key] = allocation
        end
      end
    end

    def freeze(allocation)
      record = allocation.record
      slug_column = record.friendly_id_config.slug_column
      record.public_send("#{slug_column}=", allocation.slug)
      record.save!
    end

    def database_blocker(record, slug)
      config = record.friendly_id_config
      if reserved?(config, slug)
        return Blocker.new(:reserved, slug)
      end
      if config.treat_numeric_as_conflict && purely_numeric?(slug)
        return Blocker.new(:numeric, slug)
      end

      generator = record.send(:slug_generator)
      return nil if generator.available?(slug)

      identify_blocker(record, slug)
    end

    def identify_blocker(record, slug)
      config = record.friendly_id_config
      if config.uses?(::FriendlyId::History)
        relation = FriendlyId::Slug.where(sluggable_type: record.class.base_class.to_s, slug: slug)
        if config.uses?(:scoped)
          relation = relation.where(scope: record.serialized_scope)
        end
        history = relation.order(id: :desc).first
        if history
          owner = record.class.base_class.unscoped.find_by(record.class.primary_key => history.sluggable_id)
          return Blocker.new(:history, slug, owner)
        end
      end

      scope = record.class.base_class.unscoped
      if config.uses?(:scoped)
        config.scope_columns.each do |column|
          scope = scope.where(column => record.public_send(column))
        end
      end
      owner = scope.find_by(config.slug_column => slug)
      Blocker.new(:current, slug, owner)
    end

    def reserved?(config, slug)
      return false unless config.uses?(::FriendlyId::Reserved)
      return false unless config.reserved_words
      config.reserved_words.include?(slug)
    end

    def purely_numeric?(slug)
      slug.to_s.match?(/\A[0-9]+\z/)
    end

    def claim_key(record, slug)
      if record.friendly_id_config.uses?(:scoped)
        [record.class.base_class.to_s, record.serialized_scope, slug]
      else
        [record.class.base_class.to_s, slug]
      end
    end

    def stable_key(record)
      [record.class.to_s, record.id.to_s, record.object_id]
    end
  end
end

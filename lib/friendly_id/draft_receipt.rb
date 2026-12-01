module FriendlyId
  # A single slug candidate as presented in a {FriendlyId::DraftReceipt}.
  #
  # The availability is evaluated lazily against the rules that are effective
  # at the time the receipt is built, never stored. This keeps proposals and
  # the live slug space from being mixed together.
  class DraftCandidate
    attr_reader :slug

    def initialize(slug, generator)
      @slug = slug
      @generator = generator
    end

    # Whether this slug can currently be assigned, according to the live
    # generator scope (published slugs, history and explicit reservations).
    def available?
      @generator.available?(@slug)
    end

    def to_s
      slug
    end

    def ==(other)
      case other
      when DraftCandidate
        slug == other.slug
      when String
        slug == other
      else
        super
      end
    end
    alias_method :eql?, :==

    def hash
      slug.hash
    end
  end

  # The receipt returned by draft and publish operations.
  #
  # A receipt carries two clearly separated pieces of information:
  #
  # * {#candidates} - the proposed candidate slugs, a planning artifact only.
  # * {#current_slug} - the record's currently effective, public friendly id
  #   (nil while the record has never been published).
  #
  # It is enumerable over the candidates for convenience.
  class DraftReceipt
    include Enumerable

    attr_reader :record, :candidates, :current_slug

    def initialize(record, candidate_slugs, generator)
      @record = record
      @candidates = candidate_slugs.map { |slug| DraftCandidate.new(slug, generator) }
      @current_slug = record.friendly_id
    end

    def each(&block)
      return candidates.each unless block
      candidates.each { |candidate| yield candidate }
    end

    # The first candidate that is still available under the current rules.
    def available_candidate
      candidates.find(&:available?)
    end

    def candidate_slugs
      candidates.map(&:slug)
    end

    # Whether the record currently has an effective public friendly id.
    def published?
      current_slug.present?
    end
  end
end

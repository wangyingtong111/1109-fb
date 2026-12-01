module FriendlyId
  # A single slug candidate together with the callables that produce its raw
  # material and the state of every step used to turn it into a slug.
  #
  # An entry is lazy on purpose: none of its providers are invoked until the
  # entry is evaluated. The evaluated pieces are memoized so that sharing one
  # {FriendlyId::Candidates} collection across several scopes never re-invokes a
  # provider or re-normalizes the same value, while availability is always
  # re-checked against the scope that is asking.
  class Candidate
    # States an entry can end up in while a decision is being made.
    #
    # * +:unevaluated+ - no provider has been invoked yet.
    # * +:blank+ - the raw material normalized to an empty slug.
    # * +:reserved+ - the slug is a reserved word and not treated as a conflict.
    # * +:conflict+ - the slug was evaluated but is unavailable in the scope.
    # * +:available+ - the slug was evaluated and is free to use in the scope.
    STATES = [:unevaluated, :blank, :reserved, :conflict, :available].freeze

    attr_reader :providers, :source
    attr_accessor :slug, :error

    def initialize(object, providers, source: nil)
      @object = object
      @providers = providers
      @source = source || providers
      @parts = nil
    end

    # Invoke each provider once and join the returned pieces. A failing provider
    # raises immediately; whatever it returned before raising is discarded so a
    # second scope can never treat a partial result as a usable name.
    def parts
      @parts ||= providers.map(&:call)
    end

    # Invoke the providers and normalize their joined output. Provider results
    # are memoized, normalization is memoized through the shared slug cache, and
    # a failure clears any partial material so it can never be reused.
    def materialize!(normalized_slugs)
      return slug unless slug.nil?

      normalized = @object.normalize_friendly_id(parts.join(" "))
      @slug = normalized_slugs.fetch(normalized) { normalized_slugs[normalized] = normalized }
    rescue StandardError
      @parts = nil
      raise
    end

    def to_s
      slug || parts.join(" ")
    end
  end
end

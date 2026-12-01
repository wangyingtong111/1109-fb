module FriendlyId
  # The default slug generator offers functionality to check slug candidates for
  # availability.
  class SlugGenerator
    def initialize(scope, config)
      @scope = scope
      @config = config
    end

    def available?(slug)
      if @config.uses?(::FriendlyId::Reserved) && @config.reserved_words.present? && @config.treat_reserved_as_conflict
        return false if @config.reserved_words.include?(slug)
      end

      if @config.treat_numeric_as_conflict && purely_numeric_slug?(slug)
        return false
      end

      !@scope.exists_by_friendly_id?(slug)
    end

    def generate(candidates)
      decision = decision_for(candidates)
      decision.slug
    end

    # Generate a slug and return it together with the decision that produced
    # it. Repeated calls reuse the same decision, so inspecting the report never
    # triggers extra provider calls or availability queries.
    def generate_with_report(candidates)
      decision = decision_for(candidates)
      [decision.slug, decision.report]
    end

    # Walk the candidates lazily against this generator's scope.
    def decide(candidates)
      candidates.decide(method(:available?))
    end

    # Evaluate every candidate against this scope without stopping at the first
    # usable one, so callers can preview the full decision process.
    def preview(candidates)
      candidates.preview(method(:available?))
    end

    private

    def decision_for(candidates)
      check = method(:available?)
      if candidates.respond_to?(:last_decision) &&
          candidates.last_decision&.for_check?(check)
        return candidates.last_decision
      end

      candidates.decide(check).tap do |decision|
        candidates.last_decision = decision if candidates.respond_to?(:last_decision=)
      end
    end

    def purely_numeric_slug?(slug)
      return false unless slug

      slug.to_s.match?(/\A[0-9]+\z/)
    end
  end
end

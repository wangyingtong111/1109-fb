# frozen_string_literal: true

module ISO3166
  # Raised when an override explicitly withdraws a field instead of leaving it
  # to fall back to the underlying country directory.
  class MissingFieldError < StandardError
    attr_reader :alpha2, :field

    def initialize(alpha2, field)
      @alpha2 = alpha2
      @field = field.to_s
      super("field '#{@field}' was explicitly withdrawn for country '#{@alpha2}'")
    end
  end
end

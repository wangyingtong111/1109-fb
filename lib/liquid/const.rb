# frozen_string_literal: true

module Liquid
  # Sentinel used to represent a property that is absent from a hash-like
  # object. It is distinct from a property that is present with a nil value.
  class Missing
    def inspect
      "Liquid::MISSING"
    end

    def to_liquid
      self
    end

    def to_liquid_value
      nil
    end

    def to_s
      ""
    end
  end

  MISSING = Missing.new.freeze

  module Const
    EMPTY_HASH = {}.freeze
    EMPTY_ARRAY = [].freeze
  end
end

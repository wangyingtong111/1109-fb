# frozen_string_literal: true

module ActiveInteraction
  class AbstractDateTimeFilter < Filter
    # Describes a single date/time fragment (year, month, day, ...) together
    # with the value it resolved to and where that value came from.
    #
    # @private
    class Fragment
      # @return [Symbol] the fragment name (for example `:day`).
      attr_reader :name

      # @return [Object] the resolved fragment value.
      attr_reader :value

      # @return [Symbol] `:input`, `:base`, or `:missing`.
      attr_reader :source

      def initialize(name, value, source)
        @name = name
        @value = value
        @source = source
      end

      # Renders a compact, human readable description used in error messages.
      def to_s
        case source
        when :missing
          "#{name} (missing)"
        when :base
          "#{name}=#{value} (from base)"
        else
          "#{name}=#{value}"
        end
      end

      alias inspect to_s

      def ==(other)
        other.is_a?(self.class) &&
          name == other.name &&
          value == other.value &&
          source == other.source
        end

      alias eql? ==

      def hash
        [name, value, source].hash
      end

      # Keeps programmatic access (`fragment[:name]`, `fragment[:source]`)
      # working without forcing callers to reach for the readers.
      def [](key)
        public_send(key)
      end
    end
  end
end

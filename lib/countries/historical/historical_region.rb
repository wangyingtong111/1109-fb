# frozen_string_literal: true

module ISO3166
  module Historical
    # The real jurisdiction identity that an external literal code resolved to
    # inside one protocol. Identity is immutable: a later protocol reusing the
    # same literal code never rewrites an already confirmed region.
    class HistoricalRegion
      attr_reader :canonical_code, :name, :directory, :active, :comments

      # @param canonical_code [String, Symbol] normalized code inside the protocol namespace
      # @param name [String] the region name at confirmation time
      # @param active [Boolean] whether the region still exists in the current view
      # @param directory [Hash, nil] catalog/directory details recorded for the region
      # @param comments [Array<String>] free-form notes
      def initialize(canonical_code:, name:, active: true, directory: nil, comments: [])
        @canonical_code = canonical_code.to_s.dup.freeze
        @name = name.to_s.dup.freeze
        @active = active
        @directory = directory.nil? ? nil : deep_stringify_keys(directory.dup).freeze
        @comments = comments.dup.freeze
      end

      # Removes the region from the current view. Its confirmed identity and
      # historical mappings stay intact; only current on-site use is disabled.
      def retire!
        @active = false
        self
      end

      def activate!
        @active = true
        self
      end

      # @return [Boolean] whether any catalog/directory information was captured
      def directory?
        !directory.nil? && !directory.empty?
      end

      # @return [Boolean] whether the region may still be used in current on-site operations
      def current?
        active
      end

      # Raises when an already confirmed region has left the current view. The
      # historical read stays available, but the region can no longer be edited
      # through current capabilities.
      #
      # @raise [RetiredRegionError]
      def assert_editable!
        return if current?

        raise RetiredRegionError,
              "region #{canonical_code.inspect} (#{name}) can no longer be used " \
              'with current on-site capabilities; historical access remains read-only'
      end

      # @return [Hash] a serializable snapshot of the confirmed identity
      def to_h
        {
          canonical_code: canonical_code,
          name: name,
          active: active,
          directory: directory,
          comments: comments
        }
      end

      def ==(other)
        other.is_a?(self.class) &&
          canonical_code == other.canonical_code &&
          name == other.name
      end
      alias eql? ==

      def hash
        [self.class, canonical_code, name].hash
      end

      def to_s
        "#{name} (#{canonical_code})"
      end

      private

      def deep_stringify_keys(hash)
        hash.transform_keys(&:to_s).transform_values do |value|
          value.is_a?(Hash) ? deep_stringify_keys(value) : value
        end
      end
    end

    # Raised when an operation requires a region that has left the current view.
    class RetiredRegionError < StandardError; end
  end
end

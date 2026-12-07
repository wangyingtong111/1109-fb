# frozen_string_literal: true

module Dry
  class Container
    # Provenance for a key registered in a container.
    #
    # The flat registry only stores the final string key, which is not enough
    # to migrate services between containers that use different namespace
    # separators: a key built from a hierarchical declaration must be re-projected
    # from its declared segments, while a complete name that merely happens to
    # contain the separator character must be moved verbatim.
    #
    # @api public
    class Declaration
      # @return [String] the address of the entry in the container that owns
      #   this declaration record
      attr_reader :key

      # @return [String] the exact key as declared at the source, before any
      #   separator projection
      attr_reader :original_key

      # @return [Array<String>, nil] the explicit namespace/key segments for a
      #   hierarchical declaration; `nil` for an opaque full key
      attr_reader :segments

      # @return [String, nil] the separator in effect when the declaration was
      #   made
      attr_reader :separator

      # @return [Symbol] `:hierarchical` or `:literal`
      attr_reader :kind

      # @return [String, nil] label of the plugin/source that made the
      #   declaration
      attr_reader :source

      def initialize(key:, original_key: nil, segments: nil, separator: nil,
                     kind: :literal, source: nil)
        @key = key.to_s
        @original_key = (original_key || key).to_s
        @segments = segments
        @separator = separator
        @kind = kind
        @source = source
      end

      # Build a declaration for a key declared through `Container#namespace`.
      #
      # @param [String] key the fully joined key as stored in the source
      # @param [Array<String>] segments the explicit hierarchical segments
      # @param [String] separator the source namespace separator
      # @param [String, nil] source the originating plugin/source label
      #
      # @return [Dry::Container::Declaration]
      def self.hierarchical(key, segments, separator, source: nil)
        new(
          key: key,
          original_key: key,
          segments: segments.dup.freeze,
          separator: separator,
          kind: :hierarchical,
          source: source
        )
      end

      # Build a declaration for a complete key registered directly. Such a key
      # is an opaque name and must never be split on the separator.
      #
      # @param [String] key the complete registered name
      # @param [String, nil] separator the container namespace separator
      # @param [String, nil] source the originating plugin/source label
      #
      # @return [Dry::Container::Declaration]
      def self.literal(key, separator = nil, source: nil)
        new(key: key, original_key: key, segments: nil, separator: separator,
            kind: :literal, source: source)
      end

      # @return [Bool] whether the declaration was made through a namespace
      def hierarchical?
        @kind == :hierarchical
      end

      # The address the declaration should have under `separator`.
      #
      # Hierarchical declarations are rejoined from their explicit segments;
      # literal full names are returned unchanged so separator characters that
      # are part of the name survive migration.
      #
      # @param [String] separator the target namespace separator
      #
      # @return [String]
      def address(separator)
        if hierarchical? && @segments&.any?
          @segments.join(separator)
        else
          @original_key
        end
      end

      # Return a copy projected onto a new imported address. The original
      # declaration string and segment chain are preserved for diagnostics.
      #
      # @param [String] key the imported address in the receiving container
      # @param [String, nil] separator the target separator
      # @param [String, nil] source the source label to attribute the record to
      #
      # @return [Dry::Container::Declaration]
      def reproject(key:, separator: nil, source: nil)
        self.class.new(
          key: key,
          original_key: @original_key,
          segments: @segments,
          separator: separator || @separator,
          kind: @kind,
          source: source || @source
        )
      end

      # @return [Hash] a plain-data representation useful for diagnostics
      def to_h
        {
          key: @key,
          original_key: @original_key,
          segments: @segments,
          separator: @separator,
          kind: @kind,
          source: @source
        }
      end

      # @return [String]
      def inspect
        "#<#{self.class.name} #{to_h.inspect}>"
      end
    end
  end
end

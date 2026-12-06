# frozen_string_literal: true

module HTTP
  module FormData
    # Common behaviour for objects defined by an IO object.
    module Readable
      # Returns IO content as a String
      #
      # @example
      #   readable.to_s # => "content"
      #
      # @api public
      # @return [String]
      def to_s
        rewind
        content = read # : String
        begin
          rewind
        rescue RewindError
          # The body wraps a one-shot stream that can not be rewound after
          # it has been consumed. The full content has still been read above;
          # an explicit `#rewind` (e.g. for a replay) keeps raising.
        end
        content
      end

      # Reads and returns part of IO content
      #
      # @example
      #   readable.read      # => "full content"
      #   readable.read(5)   # => "full "
      #
      # @api public
      # @param [Integer] length Number of bytes to retrieve
      # @param [String] outbuf String to be replaced with retrieved data
      # @return [String, nil]
      def read(length = nil, outbuf = nil)
        @io.read(length, outbuf)
      end

      # Returns IO size in bytes.
      #
      # Returns `nil` when the size can not be determined up front (for
      # example a one-shot stream of unknown length). An empty body still
      # reports `0`, so callers can distinguish "unknown length" from
      # "empty body". The IO content is never read to compute the size.
      #
      # @example
      #   readable.size # => 42
      #
      # @api public
      # @return [Integer, nil]
      def size
        @io.size if @io.respond_to?(:size)
      end

      # Tells whether the underlying IO can be rewound and thus replayed.
      #
      # Returns `false` for a one-shot stream without `#rewind`, including when
      # such a stream is hidden behind another {Readable} or
      # {HTTP::FormData::CompositeIO} wrapper.
      #
      # @api public
      # @return [Boolean]
      def rewindable?
        return @io.rewindable? if @io.respond_to?(:rewindable?)

        @io.respond_to?(:rewind)
      end

      # Rewinds the IO to the beginning
      #
      # @example
      #   readable.rewind
      #
      # @api public
      # @raise [RewindError] when a consumed IO can not be rewound
      # @return [void]
      def rewind
        @io.rewind
      end
    end
  end
end

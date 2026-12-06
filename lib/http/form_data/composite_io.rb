# frozen_string_literal: true

require "stringio"

module HTTP
  module FormData
    # Provides IO interface across multiple IO objects.
    class CompositeIO
      # Creates a new CompositeIO from an array of IOs
      #
      # @example
      #   CompositeIO.new([StringIO.new("hello"), StringIO.new(" world")])
      #
      # @api public
      # @param [Array<IO>] ios Array of IO objects
      def initialize(ios)
        @index = 0
        @consumed = []
        @ios   = ios.map do |io|
          if io.is_a?(String)
            StringIO.new(io)
          elsif io.respond_to?(:read)
            io
          else
            raise ArgumentError,
                  "#{io.inspect} is neither a String nor an IO object"
          end
        end
      end

      # Reads and returns content across multiple IO objects
      #
      # @example
      #   composite_io.read     # => "hello world"
      #   composite_io.read(5)  # => "hello"
      #
      # @api public
      # @param [Integer] length Number of bytes to retrieve
      # @param [String] outbuf String to be replaced with retrieved data
      # @return [String, nil]
      def read(length = nil, outbuf = nil)
        data   = outbuf.clear.force_encoding(Encoding::BINARY) if outbuf
        data ||= "".b

        read_chunks(length) { |chunk| data << chunk }

        data unless length && data.empty?
      end

      # Returns the full content as a String, rewinding first when possible.
      #
      # A body backed by a one-shot stream can only be serialized once; the
      # trailing rewind error is swallowed here because the content has already
      # been read, while an explicit {#rewind} for a replay still raises.
      #
      # @api public
      # @return [String]
      def to_s
        rewind
        content = read
        begin
          rewind
        rescue RewindError
          nil
        end
        content
      end

      # Returns sum of all IO sizes
      #
      # Returns `nil` when any of the wrapped IOs does not expose a size (for
      # example a one-shot stream of unknown length), without reading any of
      # the IO content to measure it.
      #
      # @api public
      # @return [Integer, nil]
      def size
        return @size if defined?(@size)

        sizes = @ios.map { |io| io.size if io.respond_to?(:size) }
        @size = sizes.include?(nil) ? nil : sizes.sum
      end

      # Tells whether every wrapped IO can be rewound and thus replayed.
      #
      # A one-shot stream that has no `#rewind` makes the whole composite
      # non-rewindable, even when it is wrapped in another {CompositeIO} or a
      # {Readable} object.
      #
      # @api public
      # @return [Boolean]
      def rewindable?
        @ios.all? { |io| rewindable_io?(io) }
      end

      # Rewinds all IO objects and resets cursor.
      #
      # IOs that do not respond to `#rewind` are skipped as long as they have
      # not been consumed yet, which allows streaming an unknown-length body a
      # first time. Once such an IO has been read, rewinding can not be
      # replayed and raises a {RewindError} *before* any new body is written.
      #
      # @example
      #   composite_io.rewind
      #
      # @api public
      # @raise [RewindError] when a consumed IO can not be rewound
      # @return [void]
      def rewind
        @ios.each { |io| rewind_io(io) }
        @index = 0
      end

      private

      # Rewinds a single wrapped IO.
      #
      # Non-rewindable IOs are skipped until they have been consumed; asking
      # to replay a consumed one raises before any new body is produced.
      #
      # @api private
      # @raise [RewindError]
      # @return [void]
      def rewind_io(io)
        return io.rewind if rewindable_io?(io)

        ensure_rewindable!(io)
      end

      # @api private
      # @return [Boolean]
      def rewindable_io?(io)
        return io.rewindable? if io.respond_to?(:rewindable?)

        io.respond_to?(:rewind)
      end

      # Verifies that a non-rewindable IO can still be replayed.
      #
      # @api private
      # @raise [RewindError]
      # @return [void]
      def ensure_rewindable!(io)
        return unless @consumed.include?(io)

        raise RewindError, "#{io.inspect} is a non-rewindable IO that has already been consumed"
      end

      # Yields chunks with total length up to `length`
      #
      # @api private
      # @return [void]
      def read_chunks(length)
        while (chunk = readpartial(length))
          yield chunk.force_encoding(Encoding::BINARY)

          next if length.nil?

          remaining = length - chunk.bytesize
          break if remaining.zero?

          length = remaining
        end
      end

      # Reads chunk from current IO with length up to `max_length`
      #
      # @api private
      # @return [String, nil]
      def readpartial(max_length)
        while (io = @ios.at(@index))
          chunk = io.read(max_length)

          if chunk && !chunk.empty?
            @consumed << io unless @consumed.include?(io)
            return chunk
          end

          @index += 1
        end
      end
    end
  end
end

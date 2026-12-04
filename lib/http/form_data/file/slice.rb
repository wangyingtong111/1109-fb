# frozen_string_literal: true

require "http/form_data/error"
require "http/form_data/part"

module HTTP
  module FormData
    class File < Part
      # A bounded, independently positioned view of a source IO.
      #
      # The source is never rewound or otherwise repositioned when possible.
      # Instead this view reads through `IO#pread`, so several attachments
      # can borrow the same read-only handle without sharing a cursor.
      class Slice
        # A global lock keeps the seek/restore fallback coherent for IO-like
        # objects that do not implement `pread`.
        FALLBACK_LOCK = Mutex.new
        private_constant :FALLBACK_LOCK

        # @return [Integer] byte offset in the source IO
        attr_reader :offset

        # @return [Integer, nil] declared byte length of this view
        attr_reader :length

        # @param [IO] source
        # @param [Integer] offset
        # @param [Integer, nil] length
        # @param [String, nil] filename
        def initialize(source, offset:, length:, filename:)
          @source   = source
          @offset   = Integer(offset)
          @length   = length ? Integer(length) : available_length
          @filename = filename
          @position = 0

          raise ArgumentError, "offset must be non-negative" if @offset.negative?
          raise ArgumentError, "length must be non-negative" if @length&.negative?
        end

        # Reads up to `length` bytes from the current position of this view.
        #
        # @param [Integer, nil] length
        # @param [String, nil] outbuf
        # @return [String, nil]
        def read(length = nil, outbuf = nil)
          ensure_open
          outbuf&.clear
          return outbuf || "" if length&.zero?
          return eof(length, outbuf) if @position >= size

          read_from(length, outbuf)
        end

        # Returns the declared length of this view.
        #
        # @return [Integer]
        def size
          @length || 0
        end

        # Resets the view's own position without moving the source IO.
        #
        # @return [void]
        def rewind
          @position = 0
        end

        private

        # Raises when the source was closed after this view was created.
        #
        # @return [void]
        def ensure_open
          raise IOError, "closed stream" if @source.respond_to?(:closed?) && @source.closed?
        end

        # Returns the value for a read at or after the view's end.
        #
        # @param [Integer, nil] length
        # @param [String, nil] outbuf
        # @return [String, nil]
        def eof(length, outbuf)
          length ? nil : outbuf || ""
        end

        # Reads bytes from the current position and advances the view.
        #
        # @param [Integer, nil] length
        # @param [String, nil] outbuf
        # @return [String]
        def read_from(length, outbuf)
          remaining = size - @position
          wanted = length ? [length, remaining].min : remaining
          chunk = pread(wanted)
          check_length!(chunk, wanted)
          @position += chunk.bytesize
          outbuf ? outbuf.replace(chunk) : chunk
        end

        # Raises a located error if the source is shorter than the declaration.
        #
        # @param [String] chunk
        # @param [Integer] wanted
        # @return [void]
        def check_length!(chunk, wanted)
          return unless @length && chunk.bytesize < wanted

          available = available_length
          error = AttachmentError.new(short_error_message(available),
                                      filename: @filename,
                                      offset:   @offset,
                                      length:   @length)
          raise error
        end

        # Builds an error message that identifies the attachment and range.
        #
        # @param [Integer, nil] available
        # @return [String]
        def short_error_message(available)
          available_text = if available
                             "#{available} byte#{available == 1 ? ' is' : 's are'}"
                           else
                             "an unknown number of bytes are"
                           end
          "attachment #{@filename.inspect} at offset #{@offset} declares #{@length} bytes, " \
            "but only #{available_text} available"
        end

        # Reads exactly from the requested source byte position.
        #
        # @param [Integer] length
        # @return [String]
        def pread(length)
          chunk = @source.respond_to?(:pread) ? pread_source(length) : restore_and_read(length)

          chunk.force_encoding(@source.string.encoding) if chunk && @source.respond_to?(:string)
          chunk
        end

        # Reads directly from the source without moving its cursor.
        #
        # @param [Integer] length
        # @return [String]
        def pread_source(length)
          @source.pread(length, @offset + @position)
        end

        # Reads through seek and restores the borrower's cursor afterwards.
        #
        # @param [Integer] length
        # @return [String]
        def restore_and_read(length)
          FALLBACK_LOCK.synchronize do
            original = @source.pos
            begin
              @source.seek(@offset + @position)
              @source.read(length)
            ensure
              @source.seek(original)
            end
          end
        end

        # Returns the number of bytes available from the requested offset.
        #
        # @return [Integer, nil]
        def available_length
          source_size = @source.size
          [source_size - @offset, 0].max
        rescue NoMethodError
          nil
        end
      end
    end
  end
end

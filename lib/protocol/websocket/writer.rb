# frozen_string_literal: true

# Released under the MIT License.
# Copyright, 2026, by Samuel Williams.

require_relative "error"

module Protocol
	module WebSocket
		# Adapts an underlying stream so that frame headers and payloads are written in bounded chunks and short writes are resumed transparently.
		#
		# The underlying stream only needs to respond to `write(buffer)` by returning the number of bytes it accepted (which may be smaller than the buffer), and to `flush` and `close`. Bytes already accepted by the stream are never sent again, so a partially written frame is never replayed on a fresh connection.
		class Writer
			# The default maximum number of bytes handed to the stream in a single write.
			DEFAULT_WRITE_SIZE = 4096

			# Initialize a new writer wrapping the given stream.
			# @parameter stream [IO] The underlying stream which receives the serialized bytes.
			# @parameter write_size [Integer] The maximum number of bytes written in a single call to the stream.
			def initialize(stream, write_size: DEFAULT_WRITE_SIZE)
				raise ArgumentError, "write_size must be positive!" unless write_size.positive?

				@stream = stream
				@write_size = write_size

				# The queue of `[phase, buffer]` pairs which have not been fully accepted by the stream:
				@pending = []

				# The byte offset within the first pending buffer which has already been accepted:
				@offset = 0

				# The total number of bytes the stream has confirmed across the lifetime of this writer:
				@bytes_written = 0

				# A permanent failure raised by the stream, if any:
				@error = nil
			end

			# @attribute [IO] The underlying stream.
			attr :stream

			# @attribute [Integer] The maximum number of bytes written in a single call to the stream.
			attr :write_size

			# @attribute [Integer] The total number of bytes confirmed by the underlying stream.
			attr :bytes_written

			# @attribute [WriteError | Nil] The permanent failure which ended this writer, if any.
			attr :error

			# @returns [Boolean] Whether the stream has permanently failed while writing a frame.
			def failed?
				!@error.nil?
			end

			# Raise the recorded failure if the writer is dead, otherwise return without effect.
			# Call this before serializing a new frame so a dead connection never accepts or replays further frames.
			def ensure_writable!
				raise @error if @error
			end

			# Queue a buffer belonging to a frame for writing. The bytes are handed to the stream in bounded chunks, resuming from any short write without re-sending accepted bytes.
			# @parameter buffer [String] The bytes to write.
			# @parameter phase [Symbol] The frame write phase (`:header` or `:payload`) used for error attribution.
			# @raises [WriteError] If the stream has failed permanently, or fails while accepting the buffer.
			# @returns [Integer] The total number of bytes confirmed by the stream after this call.
			def write(buffer, phase: :payload)
				fail_if_failed!

				return @bytes_written if buffer.nil? || buffer.bytesize.zero?

				@pending << [phase, buffer]

				drain

				return @bytes_written
			end

			# Push all queued bytes through to the underlying stream, resuming from the last confirmed offset.
			# @raises [WriteError] If the stream fails while accepting the remaining bytes.
			# @returns [Integer] The total number of bytes confirmed by the stream after this call.
			def drain
				fail_if_failed!

				while (phase, buffer = @pending.first)
					while @offset < buffer.bytesize
						chunk = buffer.byteslice(@offset, @write_size)

						written = write_chunk(chunk, phase)

						@offset += written
						@bytes_written += written
					end

					@pending.shift
					@offset = 0
				end

				return @bytes_written
			end

			# @returns [Symbol | Nil] The phase of the frame currently being written, or `nil` if nothing is pending.
			def write_phase
				@pending.first&.first
			end

			# Flush the underlying stream.
			# @raises [WriteError] If the stream has already failed, or fails while flushing.
			def flush
				fail_if_failed!

				begin
					@stream.flush
				rescue => error
					fail(error)
				end
			end

			# Close the underlying stream.
			def close
				@stream.close
			end

			private

			# Hand a single chunk to the stream and validate the reported progress.
			private def write_chunk(chunk, phase)
				begin
					written = @stream.write(chunk)
				rescue => error
					fail(error, phase)
				end

				unless written.is_a?(Integer) && written >= 0 && written <= chunk.bytesize
					error = WriteError.new(
						"Stream reported an invalid write length: #{written.inspect}!",
						phase: phase,
						bytes_written: @bytes_written
					)
					fail(error)
				end

				if written.zero?
					error = WriteError.new(
						"Stream made no progress while writing frame #{phase}!",
						phase: phase,
						bytes_written: @bytes_written
					)
					fail(error)
				end

				return written
			end

			# Record a permanent failure and stop all further sends.
			private def fail(error, phase = write_phase)
				unless error.is_a?(WriteError)
					error = WriteError.new(
						"Unable to write frame: #{error.message}",
						phase: phase,
						bytes_written: @bytes_written
					)
				end

				@error = error

				raise @error
			end

			# Refuse any new work once the writer has permanently failed, so a new connection never replays accepted bytes.
			private def fail_if_failed!
				ensure_writable!
			end
		end
	end
end

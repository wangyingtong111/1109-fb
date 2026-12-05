# frozen_string_literal: true

# Released under the MIT License.
# Copyright, 2026, by Samuel Williams.

# An in-memory stream which only accepts a bounded number of bytes per write, and can fail permanently after accepting a given number of bytes. It records every accepted chunk so short-write progress and ordering can be observed.
class LimitedStream
	def initialize(write_size: 3, fail_after: nil, error: nil)
		@write_size = write_size
		@fail_after = fail_after
		@error = error || RuntimeError.new("stream permanently broken")

		@buffer = String.new(encoding: Encoding::BINARY)
		@writes = []
		@closed = false
	end

	# @attribute [String] Every byte accepted by the stream, in write order.
	attr :buffer

	# @attribute [Array(Integer)] The length reported by every individual write.
	attr :writes

	def write(chunk)
		raise @error if @failed

		limit = @write_size

		if @fail_after
			remaining = @fail_after - @buffer.bytesize
			limit = remaining if remaining < limit
		end

		written = limit <= 0 ? 0 : [chunk.bytesize, limit].min

		@buffer << chunk.byteslice(0, written)
		@writes << written

		if @fail_after && @buffer.bytesize >= @fail_after
			@failed = true
		end

		return written
	end

	def flush
		raise @error if @failed
	end

	def close
		@closed = true
	end

	def closed?
		@closed
	end
end

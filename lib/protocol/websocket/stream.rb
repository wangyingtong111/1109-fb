# frozen_string_literal: true

# Released under the MIT License.
# Copyright, 2026, by Samuel Williams.

require_relative "frame"
require_relative "text_frame"
require_relative "error"

module Protocol
	module WebSocket
		# Reads a single message from a connection as a sequence of fragments, as they arrive over the wire. Unlike {Connection#read}, which buffers frames until a complete message is received, a stream delivers each fragment as soon as enough data is available, which is useful when processing large messages incrementally.
		#
		# Text fragments are guaranteed to consist of complete characters: if a frame boundary falls in the middle of a multi-byte UTF-8 sequence, the partial bytes are held back and prepended to the next fragment. Note that WebSocket continuation frame boundaries do not necessarily align with application-level text boundaries.
		class Stream
			# @parameter connection [Connection] The connection to read frames from. The first frame of the message must already have been read and buffered by the connection.
			def initialize(connection)
				@connection = connection
				
				# The first frame of the message has already been read by the connection. It remains in the connection's frame buffer as a marker, so that protocol errors (e.g. receiving a new text frame while expecting a continuation) are still detected:
				@current = connection.frames.first
				@frame_count = 1
				
				@type = @current.is_a?(TextFrame) ? :text : :binary
				
				# Incomplete trailing bytes of a multi-byte UTF-8 sequence, carried over to the next fragment:
				@pending = nil
				
				@finished = false
			end
			
			# @attribute [Symbol] The type of the message, either `:text` or `:binary`, determined by the first frame of the message.
			attr :type
			
			# @attribute [Integer] The number of physical frames read from the connection so far, including control frames.
			attr :frame_count
			
			# @returns [Boolean] if the message is a text message.
			def text?
				@type == :text
			end
			
			# @returns [Boolean] if the message is a binary message.
			def binary?
				@type == :binary
			end
			
			# @returns [Boolean] if the final frame of the message has been received.
			def finished?
				@finished
			end
			
			# Read the next fragment of the message. Text fragments are valid UTF-8 strings consisting of complete characters; binary fragments are binary strings.
			#
			# @returns [String | Nil] the next fragment, or nil if the message is complete.
			def read
				loop do
					frame = fetch_frame or return nil
					
					finished = frame.finished?
					fragment = unpack(frame)
					
					finish! if finished
					
					unless fragment.empty?
						return fragment
					end
					
					return nil if finished
				end
			rescue ProtocolError => error
				@connection.close(error.code, error.message)
				raise
			end
			
			# Yield each fragment of the message as it arrives.
			def each
				return enum_for(:each) unless block_given?
				
				while fragment = read
					yield fragment
				end
			end
			
			# Discard the remaining frames of the current message. After calling this method, the connection is positioned at a frame boundary and ready to read the next message.
			def skip!
				@current = nil
				@pending = nil
				
				until @finished
					frame = @connection.read_frame or break
					
					@frame_count += 1
					
					if frame.data? and frame.finished?
						finish!
					end
				end
				
				return self
			end
			
			private
			
			# Fetch the next data frame of the message. Control frames are handled by the connection as usual (e.g. pings are replied to with pongs) and skipped over.
			def fetch_frame
				if frame = @current
					@current = nil
					return frame
				end
				
				return nil if @finished
				
				while frame = @connection.read_frame
					@frame_count += 1
					
					if frame.data?
						# Remove the frame from the connection's buffer, leaving the first frame as a marker:
						@connection.frames.pop
						
						return frame
					end
				end
				
				return nil
			end
			
			# Unpack a data frame into a fragment, holding back any incomplete trailing multi-byte UTF-8 sequence for text messages.
			def unpack(frame)
				data = frame.unpack.b
				
				if @type == :binary
					return data
				end
				
				if @pending
					data = @pending + data
					@pending = nil
				end
				
				text = data.dup.force_encoding(Encoding::UTF_8)
				
				unless text.valid_encoding?
					length = incomplete_suffix_length(data)
					
					if length > 0
						@pending = data.byteslice(-length, length)
						text = data.byteslice(0, data.bytesize - length).force_encoding(Encoding::UTF_8)
					end
					
					unless text.valid_encoding?
						raise ProtocolError, "invalid UTF-8 in text frame!"
					end
				end
				
				return text
			end
			
			# The message is complete: release the connection's frame buffer and validate any remaining buffered bytes.
			def finish!
				@finished = true
				@connection.frames.clear
				
				if @pending and !@pending.empty?
					@pending = nil
					
					raise ProtocolError, "invalid UTF-8 in text frame!"
				end
			end
			
			# Compute the length in bytes of an incomplete UTF-8 sequence at the end of the given binary string, if any.
			#
			# @parameter data [String] The binary string to inspect.
			# @returns [Integer] The number of trailing bytes which form an incomplete (but otherwise well-formed) multi-byte UTF-8 sequence.
			def incomplete_suffix_length(data)
				bytesize = data.bytesize
				offset = bytesize - 1
				
				# A UTF-8 sequence is at most 4 bytes long:
				limit = bytesize - 4
				limit = 0 if limit < 0
				
				while offset >= limit
					byte = data.getbyte(offset)
					
					if byte < 0x80
						# ASCII character, no incomplete sequence:
						return 0
					elsif byte < 0xC0
						# Continuation byte, keep scanning backwards:
						offset -= 1
					else
						# Leading byte:
						length =
							if byte < 0xE0 then 2
							elsif byte < 0xF0 then 3
							elsif byte < 0xF8 then 4
							else
								# Invalid leading byte, not an incomplete sequence:
								return 0
							end
						
						available = bytesize - offset
						
						if available < length
							return available
						else
							return 0
						end
					end
				end
				
				return 0
			end
		end
	end
end

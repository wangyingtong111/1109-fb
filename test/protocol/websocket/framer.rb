# frozen_string_literal: true

# Released under the MIT License.
# Copyright, 2023-2026, by Samuel Williams.
# Copyright, 2026, by William T. Nelson.

require "protocol/websocket/framer"
require_relative "../../support/limited_stream"

describe Protocol::WebSocket::Framer do
	let(:stream) {StringIO.new}
	let(:framer) {subject.new(stream)}
	
	with "#write_frame" do
		it "fails with invalid mask size" do
			frame = Protocol::WebSocket::Frame.new(true, "12345")
			frame.mask = "bad"
			
			expect do
				framer.write_frame(frame)
			end.to raise_exception(Protocol::WebSocket::ProtocolError, message: be =~ /Invalid mask length/)
		end
		
		it "writes a text frame and reads it back" do
			output = StringIO.new
			writer = Protocol::WebSocket::Framer.new(output)
			
			frame = Protocol::WebSocket::TextFrame.new(true, "Hello")
			writer.write_frame(frame)
			
			reader = Protocol::WebSocket::Framer.new(StringIO.new(output.string))
			received = reader.read_frame
			expect(received).to be_a(Protocol::WebSocket::TextFrame)
			expect(received.payload).to be == "Hello"
		end

		it "sends a frame through several bounded writes without repeating prefixes" do
			output = LimitedStream.new(write_size: 3)
			framer = subject.new(output, write_size: 2)

			framer.write_frame(Protocol::WebSocket::TextFrame.new(true, "Hello World"))

			# Two-byte writes cover the two-byte header and the eleven-byte payload:
			expect(output.writes).to be == [2, 2, 2, 2, 2, 2, 1]

			reader = subject.new(StringIO.new(output.buffer))
			frame = reader.read_frame

			expect(frame).to be_a(Protocol::WebSocket::TextFrame)
			expect(frame.payload).to be == "Hello World"
		end

		it "keeps a control frame behind an unfinished text frame" do
			output = LimitedStream.new(write_size: 2, fail_after: 4)
			framer = subject.new(output, write_size: 2)

			expect do
				framer.write_frame(Protocol::WebSocket::TextFrame.new(true, "Hello World"))
			end.to raise_exception(Protocol::WebSocket::WriteError)

			# The control frame is never written because the text frame did not finish:
			framer.write_frame(Protocol::WebSocket::PingFrame.new(true).tap {|frame| frame.pack("ping")}) rescue nil

			expect(output.buffer.bytesize).to be == 4
			expect(output.buffer).to be == "\x81\vHe".b
		end

		it "restores a text frame and a following control frame from one byte stream" do
			output = LimitedStream.new(write_size: 2)
			framer = subject.new(output, write_size: 2)

			framer.write_frame(Protocol::WebSocket::TextFrame.new(true, "Hello"))
			framer.write_frame(Protocol::WebSocket::PingFrame.new(true).tap {|frame| frame.pack("pong")})

			reader = subject.new(StringIO.new(output.buffer))

			text = reader.read_frame
			expect(text).to be_a(Protocol::WebSocket::TextFrame)
			expect(text.payload).to be == "Hello"

			ping = reader.read_frame
			expect(ping).to be_a(Protocol::WebSocket::PingFrame)
			expect(ping.unpack).to be == "pong"
		end

		it "attributes a permanent failure to the frame and ends further sends" do
			output = LimitedStream.new(write_size: 3, fail_after: 5)
			framer = subject.new(output, write_size: 2)

			error = nil

			begin
				framer.write_frame(Protocol::WebSocket::TextFrame.new(true, "Hello World"))
			rescue Protocol::WebSocket::WriteError => exception
				error = exception
			end

			# The two-byte header was fully accepted, so the failure is inside the payload phase:
			expect(error).to be_a(Protocol::WebSocket::WriteError)
			expect(error.phase).to be == :payload
			expect(error.bytes_written).to be == 5
			expect(framer.writer).to be(:failed?)

			accepted = output.buffer.dup

			# A fresh connection must not replay bytes the dead connection already accepted:
			expect do
				framer.write_frame(Protocol::WebSocket::PingFrame.new(true))
			end.to raise_exception(Protocol::WebSocket::WriteError)

			expect(output.buffer).to be == accepted
		end

		it "locates a failure while writing the header phase" do
			output = LimitedStream.new(write_size: 2, fail_after: 1)
			framer = subject.new(output, write_size: 2)

			expect do
				framer.write_frame(Protocol::WebSocket::TextFrame.new(true, "Hello"))
			end.to raise_exception(Protocol::WebSocket::WriteError) do |error|
				expect(error.phase).to be == :header
				expect(error.bytes_written).to be == 1
			end

			expect(output.buffer).to be == "\x81".b
		end
	end
	
	with "#read_frame" do
		it "fails if it can't read the frame header" do
			expect do
				framer.read_frame
			end.to raise_exception(EOFError, message: be =~ /Could not read frame header/)
		end
		
		it "rejects reserved non-control opcodes" do
			stream.string = "\x83\x00"
			stream.rewind
			
			expect do
				framer.read_frame
			end.to raise_exception(Protocol::WebSocket::ProtocolError, message: be =~ /Non-control opcode.*reserved/)
		end
		
		it "rejects reserved control opcodes" do
			stream.string = "\x8B\x00"
			stream.rewind
			
			expect do
				framer.read_frame
			end.to raise_exception(Protocol::WebSocket::ProtocolError, message: be =~ /Control opcode.*reserved/)
		end
		
		it "rejects invalid control frame payload length" do
			# FIN=1, opcode=0x8 (close), MASK=1, length=127 → violates max 125 for control frames
			stream.string = "\x88\xFF"
			stream.rewind
			
			expect do
				framer.read_frame
			end.to raise_exception(Protocol::WebSocket::ProtocolError, message: be =~ /Invalid control frame payload length/)
		end
		
		it "rejects fragmented control frames" do
			# FIN=0, opcode=0x8 (close), MASK=0, length=15
			stream.string = "\x08\x0F"
			stream.rewind
			
			expect do
				framer.read_frame
			end.to raise_exception(Protocol::WebSocket::ProtocolError, message: be =~ /Fragmented control frame/)
		end
		
		it "rejects frames bigger than the maximum frame size" do
			# FIN=1, opcode=0x2 (binary), MASK=0, length=125
			stream.string = "\x82\x7D"
			stream.rewind
			
			expect do
				framer.read_frame(124)
			end.to raise_exception(Protocol::WebSocket::ProtocolError, message: be =~ /Invalid payload length: \d+ > \d+!/)
		end
		
		it "rejects frames with truncated payload" do
			# FIN=1, opcode=0x2 (binary), MASK=0, length=5, only 4 bytes of payload
			stream.string = "\x82\x051234"
			stream.rewind
			
			expect do
				framer.read_frame
			end.to raise_exception(EOFError, message: be =~ /Incorrect payload length: \d+ != \d+!/)
		end
		
		it "reads a text frame" do
			# FIN=1, opcode=0x1 (text), MASK=0, length=5, payload="Hello"
			stream.string = "\x81\x05Hello"
			stream.rewind
			
			frame = framer.read_frame
			expect(frame).to be_a(Protocol::WebSocket::TextFrame)
			expect(frame.payload).to be == "Hello"
			expect(frame.mask).to be == false
		end
	end
end

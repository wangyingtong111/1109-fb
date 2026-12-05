# frozen_string_literal: true

# Released under the MIT License.
# Copyright, 2026, by Samuel Williams.

require "protocol/websocket/writer"
require_relative "../../support/limited_stream"

describe Protocol::WebSocket::Writer do
	let(:stream) {LimitedStream.new(write_size: 3)}
	let(:writer) {subject.new(stream, write_size: 3)}

	with "#write" do
		it "accepts a buffer across several bounded writes" do
			writer.write("Hello World")

			expect(stream.writes).to be == [3, 3, 3, 2]
			expect(stream.buffer).to be == "Hello World"
			expect(writer.bytes_written).to be == 11
			expect(writer.write_phase).to be == nil
		end

		it "uses the configured write size" do
			small = subject.new(LimitedStream.new(write_size: 2), write_size: 2)
			small.write("abcdef")

			expect(small.stream.writes).to be == [2, 2, 2]
		end

		it "rejects a non-positive write size" do
			expect do
				subject.new(stream, write_size: 0)
			end.to raise_exception(ArgumentError, message: be =~ /write_size must be positive/)
		end

		it "retains write order across separate phases" do
			writer.write("abc", phase: :header)
			writer.write("defgh", phase: :payload)

			expect(stream.buffer).to be == "abcdefgh"
			expect(writer.bytes_written).to be == 8
		end

		it "reports progress as the bytes the stream actually confirmed" do
			slow = subject.new(LimitedStream.new(write_size: 1), write_size: 4)

			slow.write("abcde")

			expect(slow.bytes_written).to be == 5
			expect(slow.stream.writes).to be == [1, 1, 1, 1, 1]
		end
	end

	with "a permanent stream failure" do
		let(:stream) {LimitedStream.new(write_size: 3, fail_after: 4)}

		it "attributes the failure to the frame and records confirmed bytes" do
			error = nil

			begin
				writer.write("Hello World", phase: :payload)
			rescue Protocol::WebSocket::WriteError => exception
				error = exception
			end

			expect(error).to be_a(Protocol::WebSocket::WriteError)
			expect(error.phase).to be == :payload
			expect(error.bytes_written).to be == 4
			expect(writer).to be(:failed?)
			expect(writer.error).to be == error
			expect(writer.bytes_written).to be == 4
		end

		it "ends subsequent sends without replaying accepted bytes" do
			expect do
				writer.write("Hello World", phase: :payload)
			end.to raise_exception(Protocol::WebSocket::WriteError)

			accepted = stream.buffer.dup

			expect do
				writer.write("control", phase: :header)
			end.to raise_exception(Protocol::WebSocket::WriteError)

			expect(stream.buffer).to be == accepted
			expect(stream.buffer.bytesize).to be == 4

			expect do
				writer.drain
			end.to raise_exception(Protocol::WebSocket::WriteError)

			expect(stream.buffer).to be == accepted
		end

		it "wraps an error raised mid-header with the header phase" do
			expect do
				writer.write("abcdef", phase: :header)
			end.to raise_exception(Protocol::WebSocket::WriteError) do |error|
				expect(error.phase).to be == :header
				expect(error.bytes_written).to be == 4
				expect(error.cause).to be_a(RuntimeError)
			end
		end

		it "does not accept a flush after failure" do
			expect do
				writer.write("Hello World")
			end.to raise_exception(Protocol::WebSocket::WriteError)

			expect do
				writer.flush
			end.to raise_exception(Protocol::WebSocket::WriteError)
		end
	end

	with "an invalid stream write length" do
		it "raises a write error and stops writing" do
			stream = Object.new
			buffer = String.new(encoding: Encoding::BINARY)

			stream.define_singleton_method(:write) do |chunk|
				buffer << chunk
				chunk.bytesize + 10
			end

			writer = subject.new(stream)

			expect do
				writer.write("abc")
			end.to raise_exception(Protocol::WebSocket::WriteError, message: be =~ /invalid write length/)

			expect(writer).to be(:failed?)
		end
	end
end

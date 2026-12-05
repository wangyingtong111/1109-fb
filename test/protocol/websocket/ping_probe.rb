# frozen_string_literal: true

# Released under the MIT License.
# Copyright, 2026, by Samuel Williams.

require "socket"
require "protocol/websocket/connection"

describe Protocol::WebSocket::Connection do
	# A controllable monotonic clock so probe timing never depends on the wall clock.
	class TestClock
		def initialize(time = 100.0)
			@time = time
		end
		
		attr_accessor :time
		
		def now
			@time
		end
		
		def advance(seconds)
			@time += seconds
		end
	end
	
	let(:sockets) {Socket.pair(Socket::PF_UNIX, Socket::SOCK_STREAM)}
	
	let(:client) {Protocol::WebSocket::Framer.new(sockets.first)}
	let(:server) {Protocol::WebSocket::Framer.new(sockets.last)}
	
	let(:clock) {TestClock.new}
	let(:connection) {subject.new(server, clock: clock, timeout: 10)}
	
	with "#register_ping" do
		it "sends a ping and returns a pending probe carrying the caller label" do
			probe = connection.register_ping(:health)
			
			expect(probe).to be_a(Protocol::WebSocket::PingProbe)
			expect(probe.label).to be == :health
			expect(probe).to be(:pending?)
			expect(probe.observed_at).to be == nil
			expect(connection.pings).to have_keys(probe.data)
			
			frame = client.read_frame
			expect(frame).to be_a(Protocol::WebSocket::PingFrame)
			expect(frame.unpack).to be == probe.data
		end
		
		it "generates distinct payloads for every registered probe" do
			first = connection.register_ping("same")
			second = connection.register_ping("same")
			
			expect(first.data).not.to be == second.data
		end
		
		it "raises when the connection is closed" do
			connection.close!
			
			expect do
				connection.register_ping("A")
			end.to raise_exception(Protocol::WebSocket::ProtocolError, message: be =~ /Cannot send ping/)
		end
	end
	
	with "explicit ping receipts" do
		# Register both probes and read their ping frames once, before any assertions.
		def registered_probes
			@registered_probes ||= begin
				probe_a = connection.register_ping("A")
				probe_b = connection.register_ping("B")
				ping_a = client.read_frame
				ping_b = client.read_frame
				
				[probe_a, probe_b, ping_a, ping_b]
			end
		end
		
		let(:probe_a) {registered_probes[0]}
		let(:probe_b) {registered_probes[1]}
		let(:ping_a) {registered_probes[2]}
		let(:ping_b) {registered_probes[3]}
		
		it "acknowledges only the probe whose matching pong arrived" do
			probe_a; probe_b
			
			client.write_frame(ping_b.reply)
			connection.read_frame
			
			expect(probe_b).to be(:acknowledged?)
			expect(probe_b.observed_at).to be == clock.now
			expect(probe_a).to be(:pending?)
		end
		
		it "does not treat unrelated pong traffic as a receipt" do
			probe_a; probe_b; ping_a; ping_b
			
			unsolicited = Protocol::WebSocket::PongFrame.new
			unsolicited.pack("something else")
			client.write_frame(unsolicited)
			
			connection.read_frame
			
			expect(probe_a).to be(:pending?)
			expect(probe_b).to be(:pending?)
		end
		
		it "keeps the outcomes of B, an expired A and a re-registered A independent" do
			probe_a; probe_b; ping_a; ping_b
			
			# The peer answers B first:
			client.write_frame(ping_b.reply)
			connection.read_frame
			
			# A reaches its deadline:
			clock.advance(11)
			timed_out = connection.reap_pings!
			
			expect(timed_out.map(&:label)).to be == ["A"]
			expect(probe_a).to be(:timed_out?)
			expect(probe_a.observed_at).to be == nil
			expect(probe_b).to be(:acknowledged?)
			
			# A is registered again using the same business label:
			clock.advance(1)
			probe_a_new = connection.register_ping("A")
			ping_a_new = client.read_frame
			
			expect(probe_a_new).to be(:pending?)
			expect(ping_a_new.unpack).not.to be == ping_a.unpack
			
			# A stale, duplicate pong for the old probe arrives first:
			observed = []
			connection.singleton_class.define_method(:on_pong) do |frame|
				observed << frame.unpack
			end
			
			client.write_frame(ping_a.reply)
			connection.read_frame
			
			expect(probe_a).to be(:timed_out?)
			expect(probe_a_new).to be(:pending?)
			expect(observed).to be == [ping_a.unpack]
			
			# The new probe's own response arrives last:
			clock.advance(3)
			client.write_frame(ping_a_new.reply)
			connection.read_frame
			
			expect(probe_a_new).to be(:acknowledged?)
			expect(probe_a_new.observed_at).to be == clock.now
			expect(probe_a).to be(:timed_out?)
			expect(probe_b).to be(:acknowledged?)
		end
		
		it "marks a pong arriving after the deadline as a timeout, not an acknowledgement" do
			probe_a; probe_b; ping_a; ping_b
			
			clock.advance(11)
			
			client.write_frame(ping_a.reply)
			connection.read_frame
			
			expect(probe_a).to be(:timed_out?)
			expect(probe_a.observed_at).to be == nil
			expect(connection.pings).not.to have_keys(probe_a.data)
		end
		
		it "respects a probe specific timeout override" do
			probe = connection.register_ping("fast", timeout: 1)
			client.read_frame
			
			clock.advance(2)
			connection.reap_pings!
			
			expect(probe).to be(:timed_out?)
		end
		
		it "waits indefinitely when timeout is nil" do
			probe = connection.register_ping("patient", timeout: nil)
			client.read_frame
			
			clock.advance(10_000)
			connection.reap_pings!
			
			expect(probe).to be(:pending?)
		end
	end
	
	with "#receive_pong" do
		it "forwards unregistered pongs to the application observer" do
			observed = []
			connection.singleton_class.define_method(:on_pong) do |frame|
				observed << frame
			end
			
			pong_frame = Protocol::WebSocket::PongFrame.new
			pong_frame.pack("ordinary")
			
			connection.receive_pong(pong_frame)
			
			expect(observed).to be == [pong_frame]
		end
	end
	
	with "#close!" do
		it "resolves every pending probe with the connection ended status" do
			probe = connection.register_ping("A")
			client.read_frame
			
			connection.close!
			
			expect(probe).to be(:closed?)
			expect(probe.observed_at).to be == nil
			expect(connection.pings).to be(:empty?)
		end
		
		it "does not change probes that already reached a terminal state" do
			probe = connection.register_ping("A")
			ping = client.read_frame
			
			client.write_frame(ping.reply)
			connection.read_frame
			
			connection.close!
			
			expect(probe).to be(:acknowledged?)
		end
	end
	
	with "ordinary control frames" do
		it "still replies to an incoming ping without a registration" do
			ping_frame = Protocol::WebSocket::PingFrame.new
			ping_frame.pack("yo")
			client.write_frame(ping_frame)
			
			incoming = connection.read_frame
			reply = client.read_frame
			
			expect(incoming).to be_a(Protocol::WebSocket::PingFrame)
			expect(reply).to be_a(Protocol::WebSocket::PongFrame)
			expect(reply.unpack).to be == "yo"
			expect(connection.pings).to be(:empty?)
		end
		
		it "keeps send_ping working without creating a probe" do
			connection.send_ping("direct")
			
			frame = client.read_frame
			expect(frame).to be_a(Protocol::WebSocket::PingFrame)
			expect(frame.unpack).to be == "direct"
			expect(connection.pings).to be(:empty?)
		end
	end
end

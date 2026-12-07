# frozen_string_literal: true

# Released under the MIT License.
# Copyright, 2022-2026, by Samuel Williams.

require "protocol/websocket/extensions"

describe Protocol::WebSocket::Extensions do
	# A minimal connection that records the extensions applied to it without touching a socket.
	class TestConnection
		def initialize
			@applied = []
		end
		
		attr :applied
		
		def apply(klass, mode)
			@applied << [klass::NAME, mode]
		end
	end
	
	# A test extension that always echoes back the negotiated `mode` parameter.
	module FirstExtension
		NAME = "x-test-first"
		
		def self.offer(mode: "old", **)
			[NAME, "mode=#{mode}"]
		end
		
		def self.accept(arguments, **options)
			arguments.each do |key, value|
				raise ArgumentError, "Unknown option: #{key}!" unless key == "mode"
				options[:mode] = value
			end
			
			return options
		end
		
		def self.negotiate(arguments, **options)
			arguments.each do |key, value|
				raise ArgumentError, "Unknown option: #{key}!" unless key == "mode"
				options[:mode] = value
			end
			
			return [NAME, "mode=#{options[:mode]}"], options
		end
		
		def self.client(connection, mode:, **)
			connection.apply(self, mode)
		end
		
		def self.server(connection, mode:, **)
			connection.apply(self, mode)
		end
	end
	
	# A test extension which can be made to fail while opening a new parameter set.
	# When `fail_new_parameters!` is active, accepting/negotiating `mode=new` raises.
	module SecondExtension
		NAME = "x-test-second"
		
		@fail_new_parameters = false
		
		class << self
			attr_accessor :fail_new_parameters
		end
		
		def self.offer(mode: "old", **)
			[NAME, "mode=#{mode}"]
		end
		
		def self.accept(arguments, **options)
			arguments.each do |key, value|
				raise ArgumentError, "Unknown option: #{key}!" unless key == "mode"
				options[:mode] = value
			end
			
			if @fail_new_parameters and options[:mode] == "new"
				raise ArgumentError, "Unable to open new parameters!"
			end
			
			return options
		end
		
		def self.negotiate(arguments, **options)
			arguments.each do |key, value|
				raise ArgumentError, "Unknown option: #{key}!" unless key == "mode"
				options[:mode] = value
			end
			
			if @fail_new_parameters and options[:mode] == "new"
				raise ArgumentError, "Unable to open new parameters!"
			end
			
			return [NAME, "mode=#{options[:mode]}"], options
		end
		
		def self.client(connection, mode:, **)
			connection.apply(self, mode)
		end
		
		def self.server(connection, mode:, **)
			connection.apply(self, mode)
		end
	end
	
	it "can parse headers" do
		extensions = subject.parse([
			"permessage-deflate; client_max_window_bits=10",
		]).to_a
		
		expect(extensions).to be == [
			["permessage-deflate", [["client_max_window_bits", "10"]]]
		]
	end
	
	with "Manifest" do
		let(:manifest) do
			subject::Manifest.new([
				[FirstExtension, {mode: "old"}],
				[SecondExtension, {mode: "old"}]
			])
		end
		
		it "exposes accepted extension names and effective options in stable order" do
			expect(manifest.names).to be == ["x-test-first", "x-test-second"]
			expect(manifest.options("x-test-first")).to be == {mode: "old"}
			expect(manifest.options("x-test-second")).to be == {mode: "old"}
			expect(manifest.options("x-missing")).to be == nil
		end
		
		it "is enumerable and compares against plain arrays" do
			expect(manifest.to_a).to be == [
				[FirstExtension, {mode: "old"}],
				[SecondExtension, {mode: "old"}]
			]
			expect(manifest.map { |klass, options| klass::NAME }).to be == ["x-test-first", "x-test-second"]
			expect(manifest.size).to be == 2
			expect(manifest).not.to be(:empty?)
			expect(subject::Manifest.new).to be(:empty?)
		end
		
		it "applies every accepted entry to a connection" do
			connection = TestConnection.new
			manifest.apply_client(connection)
			
			expect(connection.applied).to be == [
				["x-test-first", "old"],
				["x-test-second", "old"]
			]
		end
	end
	
	with "atomic re-negotiation" do
		let(:extensions) do
			[
				[FirstExtension, {mode: "old"}],
				[SecondExtension, {mode: "old"}]
			]
		end
		
		let(:client) {subject::Client.new(extensions)}
		
		after do
			# Ensure the failure switch never leaks into other tests:
			SecondExtension.fail_new_parameters = false
		end
		
		it "keeps a confirmed plan intact when a later round fails midway" do
			# The first round succeeds and leaves a fully "old" plan:
			old_plan = client.accept([
				"x-test-first; mode=old",
				"x-test-second; mode=old"
			])
			
			expect(old_plan.names).to be == ["x-test-first", "x-test-second"]
			expect(old_plan.options("x-test-first")).to be == {mode: "old"}
			expect(old_plan.options("x-test-second")).to be == {mode: "old"}
			
			# The next round agrees "new" for the first extension, but the second
			# extension fails while opening its new parameters:
			SecondExtension.fail_new_parameters = true
			
			expect do
				client.accept([
					"x-test-first; mode=new",
					"x-test-second; mode=new"
				])
			end.to raise_exception(ArgumentError, message: be =~ /Unable to open new parameters/)
			
			# The failed round must not publish a half-old / half-new plan:
			expect(client.accepted).to be == old_plan
			expect(client.manifest).to be == old_plan
			
			# The previously confirmed plan is still readable and reusable on a new connection:
			connection = TestConnection.new
			old_plan.apply_client(connection)
			
			expect(connection.applied).to be == [
				["x-test-first", "old"],
				["x-test-second", "old"]
			]
			
			# Repair the second extension and retry; a new connection gets the full "new" plan:
			SecondExtension.fail_new_parameters = false
			
			new_plan = client.accept([
				"x-test-first; mode=new",
				"x-test-second; mode=new"
			])
			
			expect(new_plan.names).to be == ["x-test-first", "x-test-second"]
			expect(new_plan.options("x-test-first")).to be == {mode: "new"}
			expect(new_plan.options("x-test-second")).to be == {mode: "new"}
			
			new_connection = TestConnection.new
			new_plan.apply_client(new_connection)
			
			expect(new_connection.applied).to be == [
				["x-test-first", "new"],
				["x-test-second", "new"]
			]
			
			# The manager itself now applies the latest successful plan, while the
			# old plan remains untouched and never treated the failed item as accepted:
			manager_connection = TestConnection.new
			client.apply(manager_connection)
			expect(manager_connection.applied).to be == [
				["x-test-first", "new"],
				["x-test-second", "new"]
			]
			
			expect(old_plan.options("x-test-second")).to be == {mode: "old"}
		end
		
		it "keeps the stable extension order regardless of response order" do
			plan = client.accept([
				"x-test-second; mode=old",
				"x-test-first; mode=old"
			])
			
			expect(plan.names).to be == ["x-test-first", "x-test-second"]
			
			connection = TestConnection.new
			plan.apply_client(connection)
			expect(connection.applied).to be == [
				["x-test-first", "old"],
				["x-test-second", "old"]
			]
		end
		
		it "does not treat an unmentioned extension as accepted" do
			plan = client.accept([
				"x-test-first; mode=old"
			])
			
			expect(plan.names).to be == ["x-test-first"]
			expect(plan.options("x-test-second")).to be == nil
			
			connection = TestConnection.new
			plan.apply_client(connection)
			expect(connection.applied).to be == [["x-test-first", "old"]]
		end
	end
	
	with "server negotiation" do
		let(:server) do
			subject::Server.new([
				[FirstExtension, {mode: "old"}],
				[SecondExtension, {mode: "old"}]
			])
		end
		
		after do
			SecondExtension.fail_new_parameters = false
		end
		
		it "keeps the confirmed plan when a round fails midway" do
			old_plan = server.accept([
				"x-test-first; mode=old",
				"x-test-second; mode=old"
			])
			
			expect(old_plan.names).to be == ["x-test-first", "x-test-second"]
			
			SecondExtension.fail_new_parameters = true
			
			expect do
				server.accept([
					"x-test-first; mode=new",
					"x-test-second; mode=new"
				])
			end.to raise_exception(ArgumentError, message: be =~ /Unable to open new parameters/)
			
			expect(server.accepted).to be == old_plan
			
			connection = TestConnection.new
			old_plan.apply_server(connection)
			expect(connection.applied).to be == [
				["x-test-second", "old"],
				["x-test-first", "old"]
			]
		end
		
		it "yields response headers only for a fully successful round" do
			SecondExtension.fail_new_parameters = true
			
			headers = []
			expect do
				server.accept([
					"x-test-first; mode=new",
					"x-test-second; mode=new"
				]) do |header|
					headers << header
				end
			end.to raise_exception(ArgumentError)
			
			expect(headers).to be == []
		end
	end
end

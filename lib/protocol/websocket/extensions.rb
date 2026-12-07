# frozen_string_literal: true

# Released under the MIT License.
# Copyright, 2022-2026, by Samuel Williams.
# Copyright, 2026, by William T. Nelson.

require_relative "extension/compression"
require_relative "headers"

module Protocol
	module WebSocket
		# Manages WebSocket extensions negotiated during the handshake.
		module Extensions
			# An immutable, successfully negotiated plan of extensions.
			#
			# A manifest captures the extensions that were agreed in a single negotiation round together with the effective parameters for each. Because a manifest is never mutated after it is created, a failed re-negotiation can never corrupt a manifest that was previously handed out to an existing connection.
			#
			# Each entry is stored as a `[klass, options]` pair in the stable order of the extensions that produced the offer, regardless of the order in which responses were received.
			class Manifest
				include Enumerable
				
				# Create a new manifest from negotiated `[klass, options]` pairs.
				# @parameter entries [Array] The accepted extensions in stable extension order.
				def initialize(entries = [])
					@entries = entries
				end
				
				# @attribute [Array] The accepted `[klass, options]` pairs in stable extension order.
				attr :entries
				
				# @returns [Integer] The number of accepted extensions.
				def size
					@entries.size
				end
				
				# @returns [Boolean] Whether no extensions were negotiated.
				def empty?
					@entries.empty?
				end
				
				# Yield each accepted `[klass, options]` pair in stable extension order.
				def each(&block)
					@entries.each(&block)
				end
				
				# @returns [Array] The names of the accepted extensions in stable extension order.
				def names
					@entries.map do |(klass, options)|
						klass::NAME
					end
				end
				
				# Look up the effective options accepted for the named extension.
				# @parameter name [String] The extension name to look up.
				# @returns [Hash | Nil] The accepted options, or `nil` if the extension was not negotiated.
				def options(name)
					if entry = @entries.find { |(klass, options)| klass::NAME == name }
						return entry.last
					end
				end
				
				# @returns [Array] A native array of the accepted `[klass, options]` pairs.
				def to_a
					@entries.dup
				end
				
				# Apply the negotiated extensions to a connection in client order.
				# @parameter connection [Connection] The WebSocket connection to configure.
				def apply_client(connection)
					@entries.each do |(klass, options)|
						klass.client(connection, **options)
					end
					
					return connection
				end
				
				# Apply the negotiated extensions to a connection in server order.
				# @parameter connection [Connection] The WebSocket connection to configure.
				def apply_server(connection)
					@entries.reverse_each do |(klass, options)|
						klass.server(connection, **options)
					end
					
					return connection
				end
				
				def ==(other)
					case other
					when Manifest
						@entries == other.entries
					when Array
						@entries == other
					else
						super
					end
				end
				
				alias eql? ==
				
				def hash
					@entries.hash
				end
			end
			
			# Parse a list of extension header values into name and argument pairs.
			# @parameter headers [Array(String)] The raw extension header values.
			# @yields {|name, arguments| ...} Each parsed extension.
			# 	@parameter name [String] The name of the extension.
			# 	@parameter arguments [Array] The key-value argument pairs.
			def self.parse(headers)
				return to_enum(:parse, headers) unless block_given?
				
				headers.each do |header|
					name, *arguments = header.split(/\s*;\s*/)
					
					arguments = arguments.map do |argument|
						argument.split("=", 2)
					end
					
					yield name, arguments
				end
			end
			
			# Manages extensions on the client side, offering and accepting server responses.
			class Client
				# Create a default client with permessage-deflate compression enabled.
				# @returns [Client] A new client with the default compression extension.
				def self.default
					self.new([
						[Extension::Compression, {}]
					])
				end
				
				# Initialize a new client extension manager.
				# @parameter extensions [Array] The list of extensions to offer, each as `[klass, options]`.
				def initialize(extensions = [])
					@extensions = extensions
					@manifest = Manifest.new
				end
				
				# @attribute [Array] The list of extensions to offer.
				attr :extensions
				
				# @attribute [Manifest] The most recently negotiated plan, or an empty manifest before any successful negotiation.
				attr :manifest
				
				# @returns [Manifest] The extensions accepted after the last successful negotiation.
				def accepted
					@manifest
				end
				
				# Build a lookup table of extensions keyed by their name.
				# @returns [Hash] A hash mapping extension names to their `[klass, options]` pairs.
				def named
					@extensions.map do |extension|
						[extension.first::NAME, extension]
					end.to_h
				end
				
				# Build a lookup table of the position of every offered extension.
				# @returns [Hash] A hash mapping extension names to their stable ordering index.
				def order
					@extensions.each_with_index.to_h do |(klass, options), index|
						[klass::NAME, index]
					end
				end
				
				# Yield extension offer headers for each registered extension.
				# @yields {|header| ...} Each offer header string.
				# 	@parameter header [Array(String)] The extension offer header tokens.
				def offer
					@extensions.each do |extension, options|
						if header = extension.offer(**options)
							yield header
						end
					end
				end
				
				# Accept server extension responses and record the negotiated extensions.
				#
				# Negotiation happens on a temporary manifest so that a failure while accepting any extension leaves the previously confirmed plan untouched. Only when the whole round succeeds is the new manifest published atomically. The returned manifest is also handed back to the caller so it can be retained and applied to later connections independently of this manager.
				#
				# @parameter headers [Array(String)] The `Sec-WebSocket-Extensions` response header values.
				# @returns [Manifest] The plan agreed in this negotiation round.
				def accept(headers)
					named = self.named
					order = self.order
					negotiated = {}
					
					# Each response header should map to at least one extension.
					Extensions.parse(headers) do |name, arguments|
						if extension = named.delete(name)
							klass, options = extension
							
							options = klass.accept(arguments, **options)
							
							negotiated[order.fetch(name)] = [klass, options]
						end
					end
					
					# Publish the plan only after the entire round succeeded:
					entries = negotiated.sort.map(&:last)
					
					@manifest = Manifest.new(entries)
					
					return @manifest
				end
				
				# Apply all accepted extensions to the given connection as a client.
				# @parameter connection [Connection] The WebSocket connection to configure.
				def apply(connection)
					@manifest.apply_client(connection)
					
					return connection
				end
			end
			
			# Manages extensions on the server side, negotiating client offers and applying the agreed extensions.
			class Server
				# Create a default server with permessage-deflate compression enabled.
				# @returns [Server] A new server with the default compression extension.
				def self.default
					self.new([
						[Extension::Compression, {}]
					])
				end
				
				# Initialize a new server extension manager.
				# @parameter extensions [Array] The list of supported extensions, each as `[klass, options]`.
				def initialize(extensions)
					@extensions = extensions
					@manifest = Manifest.new
				end
				
				# @attribute [Array] The list of supported extensions.
				attr :extensions
				
				# @attribute [Manifest] The most recently negotiated plan, or an empty manifest before any successful negotiation.
				attr :manifest
				
				# @returns [Manifest] The extensions accepted after the last successful negotiation.
				def accepted
					@manifest
				end
				
				# Build a lookup table of extensions keyed by their name.
				# @returns [Hash] A hash mapping extension names to their `[klass, options]` pairs.
				def named
					@extensions.map do |extension|
						[extension.first::NAME, extension]
					end.to_h
				end
				
				# Build a lookup table of the position of every supported extension.
				# @returns [Hash] A hash mapping extension names to their stable ordering index.
				def order
					@extensions.each_with_index.to_h do |(klass, options), index|
						[klass::NAME, index]
					end
				end
				
				# Negotiate client extension offers and yield accepted response headers.
				#
				# Negotiation happens on a temporary manifest so that a failure while negotiating any extension leaves the previously confirmed plan untouched. Only when the whole round succeeds is the new manifest published atomically. The returned manifest is also handed back to the caller so it can be retained and applied to later connections independently of this manager.
				#
				# @parameter headers [Array(String)] The `Sec-WebSocket-Extensions` request header values.
				# @yields {|header| ...} Each accepted extension header to include in the response.
				# 	@parameter header [Array(String)] The negotiated extension header tokens.
				# @returns [Manifest] The plan agreed in this negotiation round.
				def accept(headers)
					named = self.named
					order = self.order
					negotiated = {}
					response_headers = []
					
					# Each response header should map to at least one extension.
					Extensions.parse(headers) do |name, arguments|
						if extension = named[name]
							klass, options = extension
							
							if result = klass.negotiate(arguments, **options)
								header, options = result
								
								# The extension is accepted and no further offers will be considered:
								named.delete(name)
								
								response_headers << header
								
								negotiated[order.fetch(name)] = [klass, options]
							end
						end
					end
					
					# Publish the plan only after the entire round succeeded:
					entries = negotiated.sort.map(&:last)
					
					@manifest = Manifest.new(entries)
					
					if block_given?
						response_headers.each do |header|
							yield header
						end
					end
					
					return @manifest
				end
				
				# Apply all accepted extensions to the given connection as a server.
				# @parameter connection [Connection] The WebSocket connection to configure.
				def apply(connection)
					@manifest.apply_server(connection)
					
					return connection
				end
			end
		end
	end
end

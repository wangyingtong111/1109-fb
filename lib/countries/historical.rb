# frozen_string_literal: true

require 'date'

require 'countries/historical/interval'
require 'countries/historical/historical_region'
require 'countries/historical/mapping'
require 'countries/historical/resolution'
require 'countries/historical/protocol'
require 'countries/historical/replay_record'
require 'countries/historical/replay'
require 'countries/historical/registry'
require 'countries/historical/import'

module ISO3166
  # Versioned historical mappings between the literal jurisdiction codes used
  # by an external submission protocol and the real region identities those
  # literals resolved to.
  #
  # The subsystem is deliberately independent of {ISO3166::Data}: the entry
  # points that list current regions keep using the existing cache, while a
  # historical read explicitly chooses the protocol/version here. Without a
  # declared version nothing is guessed from the newest release.
  module Historical
    @mutex = Mutex.new

    class << self
      # @return [Registry] the process-wide historical registry
      def registry
        @mutex.synchronize { @registry ||= Registry.new }
      end

      # Replaces the process-wide registry with an empty one.
      def reset!
        @mutex.synchronize { @registry = Registry.new }
      end

      # @!method register_protocol(identifier, adopted_on: nil)
      # @!method protocol(identifier)
      # @!method resolve(literal, protocol: nil, date: nil)
      # @!method replay(protocol:, adopted_year: nil)
      # @!method reverse_lookup(canonical_code, protocol: nil)
      # @!method import(rows = [])
      def register_protocol(...) = registry.register_protocol(...)
      def protocol(...) = registry.protocol(...)
      def protocols = registry.protocols
      def protocol_identifiers = registry.protocol_identifiers
      def resolve(...) = registry.resolve(...)
      def replay(...) = registry.replay(...)
      def reverse_lookup(...) = registry.reverse_lookup(...)
      def import(...) = registry.import(...)
      def ambiguities = registry.ambiguities
    end
  end

  # Convenience alias for applications that talk to the gem through a
  # +Countries::*+ namespace.
  CountriesHistorical = Historical
end

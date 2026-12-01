# frozen_string_literal: true

require "json"
require_relative "errors"

module ActiveRecord
  module Acts
    module List
      module Pagination
        # Opaque, position-free continuation token.
        #
        # A cursor never carries the integer position of the last item on a
        # page. Integer positions are rewritten every time the list is shuffled
        # and therefore cannot act as a long lived anchor. Instead the cursor
        # pins a concrete {SortVersion} (the immutable ordering the page was
        # read from) together with the id of the last snapshot entry that was
        # returned. The next page keeps reading that same frozen version.
        #
        # The token also embeds the list and filter fingerprints so a cursor
        # can never silently be borrowed against another queue or another range.
        class Cursor
          ENVELOPE = "aal1"

          attr_reader :list_key, :filter_digest, :version_id, :last_entry_id

          def initialize(list_key:, filter_digest:, version_id:, last_entry_id:)
            @list_key = list_key
            @filter_digest = filter_digest
            @version_id = version_id
            @last_entry_id = last_entry_id
          end

          # Build the cursor for the page that follows +page+. +entry_id+ is the
          # id of the final snapshot entry returned, used as the stable anchor.
          def self.for_page(list_key:, filter_digest:, version_id:, last_entry_id:)
            new(
              list_key: list_key,
              filter_digest: filter_digest,
              version_id: version_id,
              last_entry_id: last_entry_id
            )
          end

          # Encode to an opaque, URL-safe string that can be handed to clients.
          def encode
            payload = {
              "e" => ENVELOPE,
              "l" => list_key,
              "f" => filter_digest,
              "v" => version_id,
              "a" => last_entry_id
            }
            Base64.urlsafe_encode64(JSON.generate(payload), padding: false)
          end

          # Reverse {#encode}. Raises {InvalidCursorError} for anything that is
          # not a cursor produced by this subsystem.
          def self.decode(token)
            raise InvalidCursorError if token.nil? || !token.is_a?(String) || token.empty?

            payload = JSON.parse(Base64.urlsafe_decode64(token))
            raise InvalidCursorError unless payload.is_a?(Hash) && payload["e"] == ENVELOPE

            %w[l f v a].each { |key| raise InvalidCursorError unless payload.key?(key) }

            new(
              list_key: payload["l"],
              filter_digest: payload["f"],
              version_id: Integer(payload["v"]),
              last_entry_id: payload["a"] ? Integer(payload["a"]) : nil
            )
          rescue ArgumentError, JSON::ParserError
            raise InvalidCursorError
          end

          # Guard against reusing a cursor that was minted for another list or
          # another filter. Fingerprints are compared rather than the raw
          # values so the token stays opaque and self-describing.
          def match?(list_key:, filter_digest:)
            @list_key == list_key && @filter_digest == filter_digest
          end
        end
      end
    end
  end
end

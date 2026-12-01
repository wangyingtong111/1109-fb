# frozen_string_literal: true

module Mobility
  module LocaleGroups
    # An immutable, version-pinned view of one record's translated data.
    #
    # Whole-group selection always reads through a snapshot so that every field
    # and every group in a single issuance are judged against the same data
    # version. A concurrent write that lands after the snapshot is taken does
    # not change the snapshot, which is what keeps a later group from silently
    # switching to a locale that was incomplete when the read began.
    class Snapshot
      # @return [Object] record the snapshot was taken from
      attr_reader :record

      # @return [Object] opaque data version the snapshot is pinned to
      attr_reader :version

      # @param [Object] record
      # @param [Object] version
      # @param [Hash] values nested hash of +field => locale => value+
      def initialize(record, version, values)
        @record = record
        @version = version
        @values = deep_dup(values)
        freeze
      end

      # Read a single field/locale pair exactly as it was at the snapshot
      # version, with no fallback.
      #
      # @param [Symbol, String] field
      # @param [Symbol, String] locale
      # @return [Object]
      def read(field, locale)
        @values.fetch(field.to_sym, {})[locale.to_sym]
      end

      # @return [Array<Symbol>] locales that have any stored data
      def locales
        @values.values.flat_map { |by_locale| by_locale.keys }.uniq
      end

      private

      def deep_dup(hash)
        hash.each_with_object({}) do |(field, by_locale), result|
          result[field.to_sym] = by_locale.each_with_object({}) do |(locale, value), inner|
            inner[locale.to_sym] = value
          end
        end
      end
    end

    # Minimal protocol a data source must satisfy to feed whole-group
    # selection.
    #
    # A source wraps one record and answers three questions:
    #
    # - {#record_version}: the current, monotonically changing data version
    # - {#read_field}: the raw value of one field/locale with no fallback
    # - {#take_snapshot}: an immutable {Snapshot} at a given version
    #
    # {VersionedStore} provides an in-memory implementation; an adapter around
    # a Mobility model can implement the same three methods.
    module Source
      # @return [Object] current data version
      def record_version
        raise NotImplementedError
      end

      # @param [Symbol] field
      # @param [Symbol] locale
      # @return [Object] raw stored value without fallback
      def read_field(field, locale)
        raise NotImplementedError
      end

      # @param [Object, nil] version version to pin; defaults to current
      # @return [Snapshot]
      def take_snapshot(version: record_version)
        raise NotImplementedError
      end
    end
  end
end

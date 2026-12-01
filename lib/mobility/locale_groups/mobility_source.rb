# frozen_string_literal: true

module Mobility
  module LocaleGroups
    # Adapts a Mobility-translated model to the {Source} protocol.
    #
    # Reads go through the model's normal per-locale attribute readers with
    # fallbacks disabled, so the raw stored value for each field/locale is used
    # and existing editor accessors are left untouched.
    #
    # Versioning is pluggable because Mobility itself does not impose one. Pass
    # a +version+ proc (for example reading an +updated_at+ or a lock column)
    # to enable the version-aware cache. Without it the source reports a
    # constant version and caching must be opted out of explicitly.
    #
    # @example
    #   source = Mobility::LocaleGroups::MobilitySource.new(
    #     post,
    #     fields: %i[title abstract footer],
    #     locales: %i[fr en],
    #     version: ->(record) { record.lock_version })
    class MobilitySource
      include Source

      # @param [Object] record Mobility-translated instance
      # @param [Array<Symbol>] fields translated attribute names to snapshot
      # @param [Array<Symbol>] locales locales to include in snapshots
      # @param [#call, nil] version callable returning the current data version
      def initialize(record, fields:, locales:, version: nil)
        @record = record
        @fields = fields.map(&:to_sym)
        @locales = locales.map(&:to_sym)
        @version_proc = version
      end

      # @return [Object]
      attr_reader :record

      # @return [Object]
      def record_version
        @version_proc ? @version_proc.call(@record) : 0
      end

      # Raw per-locale read with Mobility fallbacks disabled.
      #
      # @param [Symbol] field
      # @param [Symbol] locale
      # @return [Object]
      def read_field(field, locale)
        @record.public_send(field, locale: locale, fallback: false)
      end

      # @return [Snapshot]
      def take_snapshot(version: record_version)
        values = @fields.each_with_object({}) do |field, result|
          result[field] = @locales.each_with_object({}) do |locale, inner|
            inner[locale] = read_field(field, locale)
          end
        end
        Snapshot.new(@record, version, values)
      end
    end
  end
end

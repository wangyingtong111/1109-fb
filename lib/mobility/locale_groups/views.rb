# frozen_string_literal: true

module Mobility
  module LocaleGroups
    # Shared behaviour for the two ways a resolved group is presented.
    #
    # Both views wrap the same immutable {GroupSelection}, so they never
    # re-read data and never disagree about the adopted locale or version. They
    # differ only in how they expose the data and in the +adoption+ label they
    # carry, which records the real method used to build them.
    module View
      # @return [GroupSelection]
      attr_reader :selection

      # @return [Symbol] which kind of view this is
      def kind
        raise NotImplementedError
      end

      # Human/machine-readable description of how the view was produced.
      #
      # @return [Hash]
      def adoption
        {
          view: kind,
          selected_locale: selection.selected_locale,
          issuable: selection.issuable?,
          version: selection.version,
          cache_hit: selection.cache_hit?
        }
      end

      def group
        selection.group
      end

      def version
        selection.version
      end

      def selected_locale
        selection.selected_locale
      end

      def issuable?
        selection.issuable?
      end

      # @return [Hash]
      def to_h
        selection.to_h.merge(adoption: adoption)
      end
    end

    # Official/public view. It only exposes values from the adopted whole
    # language version (plus optional fields resolved under their contract).
    # Per-locale raw fields are intentionally not surfaced here.
    class FormalView
      include View

      def initialize(selection)
        @selection = selection
      end

      def kind
        :formal
      end

      # Field name => value, suitable for rendering the issued material.
      #
      # @return [Hash{Symbol => Object}]
      def values
        selection.fields.transform_values(&:value)
      end

      # Field name => {FieldValue} with full provenance.
      #
      # @return [Hash{Symbol => FieldValue}]
      def field_sources
        selection.fields
      end
    end

    # Editor view. In addition to the adopted group result it keeps direct,
    # per-locale access to each field, so the legacy editor can continue reading
    # each language's own values through its ordinary calls.
    class EditView
      include View

      # @param [GroupSelection] selection
      # @param [Snapshot] snapshot the snapshot the selection was built from
      def initialize(selection, snapshot)
        @selection = selection
        @snapshot = snapshot
      end

      def kind
        :edit
      end

      # Read one field in one specific locale, exactly as stored (no group
      # fallback). This preserves the legacy per-language access pattern.
      #
      # @param [Symbol] field
      # @param [Symbol] locale
      # @return [Object]
      def locale_field(field, locale)
        @snapshot.read(field, locale)
      end

      # All stored values for a field keyed by locale.
      #
      # @param [Symbol] field
      # @return [Hash{Symbol => Object}]
      def field_by_locale(field)
        @snapshot.locales.each_with_object({}) do |locale, result|
          result[locale] = @snapshot.read(field, locale)
        end
      end

      # The adopted group's resolved fields with provenance.
      #
      # @return [Hash{Symbol => FieldValue}]
      def field_sources
        selection.fields
      end

      # @return [Hash]
      def to_h
        super.merge(per_locale: per_locale_values)
      end

      private

      def per_locale_values
        selection.fields.keys.each_with_object({}) do |field, result|
          result[field] = field_by_locale(field)
        end
      end
    end
  end
end

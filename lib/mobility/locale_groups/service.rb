# frozen_string_literal: true

module Mobility
  module LocaleGroups
    # Application-facing entry point for whole-group language selection.
    #
    # The service owns the read boundary: it takes exactly one snapshot per
    # issuance and runs every group through that same snapshot. This is what
    # guarantees that two related groups issued together judge completeness
    # against the same data version, and that a write landing mid-issuance
    # cannot flip a later group to a different locale.
    #
    # It produces both views from one selection:
    #
    # - {#edit_view} — adopted group plus unchanged per-locale field access
    # - {#formal_view} — only the adopted whole-language values
    #
    # Both views carry an +adoption+ descriptor recording the real method used.
    class Service
      # @param [Source] source object implementing the source protocol
      # @param [Resolver] resolver
      def initialize(source:, resolver: Resolver.new)
        @source = source
        @resolver = resolver
      end

      # @return [Resolver]
      attr_reader :resolver

      # Build the official view for one group.
      #
      # @param [GroupContract] contract
      # @param [Boolean] use_cache
      # @return [FormalView]
      def formal_view(contract, use_cache: true)
        snapshot = @source.take_snapshot
        FormalView.new(select(snapshot, contract, use_cache: use_cache))
      end

      # Build the editor view for one group. The snapshot is kept so per-locale
      # field reads remain available through the legacy access pattern.
      #
      # @param [GroupContract] contract
      # @param [Boolean] use_cache
      # @return [EditView]
      def edit_view(contract, use_cache: true)
        snapshot = @source.take_snapshot
        EditView.new(select(snapshot, contract, use_cache: use_cache), snapshot)
      end

      # Issue several related groups together. All groups are resolved from a
      # single shared snapshot, hence a single data version.
      #
      # @param [Array<GroupContract>] contracts
      # @param [Boolean] use_cache
      # @return [Issuance]
      def issue(*contracts, use_cache: true)
        contracts = contracts.flatten
        snapshot = @source.take_snapshot
        selections = contracts.map { |contract| select(snapshot, contract, use_cache: use_cache) }
        Issuance.new(snapshot: snapshot, selections: selections)
      end

      # Run one selection against a caller-supplied snapshot. Useful when the
      # caller already holds a pinned version.
      #
      # @param [Snapshot] snapshot
      # @param [GroupContract] contract
      # @param [Boolean] use_cache
      # @return [GroupSelection]
      def select(snapshot, contract, use_cache: true)
        @resolver.resolve(snapshot, contract, use_cache: use_cache)
      end

      # Take a snapshot through the underlying source.
      #
      # @return [Snapshot]
      def take_snapshot(version: @source.record_version)
        @source.take_snapshot(version: version)
      end
    end

    # Result of issuing several groups together from one shared snapshot.
    class Issuance
      # @return [Snapshot]
      attr_reader :snapshot

      # @return [Array<GroupSelection>]
      attr_reader :selections

      def initialize(snapshot:, selections:)
        @snapshot = snapshot
        @selections = selections
      end

      # Every group in the issuance was judged at this same version.
      #
      # @return [Object]
      def version
        snapshot.version
      end

      # @return [Boolean]
      def consistent_versions?
        selections.map(&:version).uniq.length == 1 &&
          selections.first.version == snapshot.version
      end

      # @return [Boolean] all groups are issuable
      def issuable?
        selections.all?(&:issuable?)
      end

      # @param [Symbol, String] group_name
      # @return [GroupSelection]
      def [](group_name)
        selections.find { |selection| selection.group == group_name.to_sym } ||
          raise(KeyError, "no group #{group_name.inspect} in issuance")
      end

      # Build matching views for every selection.
      #
      # @return [Hash{Symbol => FormalView}]
      def formal_views
        views(FormalView)
      end

      # @return [Hash{Symbol => EditView}]
      def edit_views
        views(EditView)
      end

      # @return [Array<Hash>] adoption descriptor for every group
      def adoption
        selections.map do |selection|
          {
            group: selection.group,
            selected_locale: selection.selected_locale,
            issuable: selection.issuable?,
            version: selection.version,
            cache_hit: selection.cache_hit?
          }
        end
      end

      private

      def views(klass)
        selections.each_with_object({}) do |selection, result|
          result[selection.group] =
            if klass == EditView
              klass.new(selection, snapshot)
            else
              klass.new(selection)
            end
        end
      end
    end
  end
end

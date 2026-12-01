# frozen_string_literal: true

module Mobility
  module LocaleGroups
    # Version-aware cache of group selections.
    #
    # A selection is only reusable while the record is still at the exact
    # version the selection was computed from. Because the cache key embeds the
    # version, a real update (which bumps the version) simply produces a new key
    # and never reuses stale reasoning; old keys are also pruned so the cache
    # does not grow across updates.
    class SelectionCache
      def initialize
        @entries = {}
      end

      # @param [Object] record_key identity of the record
      # @param [Object] group_key group/contract cache key
      # @param [Object] version current data version
      # @return [GroupSelection, nil]
      def read(record_key, group_key, version)
        bucket = @entries[[record_key, group_key]]
        return nil unless bucket
        bucket[:version] == version ? bucket[:selection] : nil
      end

      # @param [Object] record_key identity of the record
      # @param [Object] group_key group/contract cache key
      # @param [Object] version version the selection is based on
      # @param [GroupSelection] selection
      # @return [GroupSelection]
      def write(record_key, group_key, version, selection)
        # Replace rather than accumulate: only the newest version is relevant,
        # so an update drops the previous entry instead of keeping stale data.
        @entries[[record_key, group_key]] = {
          version: version,
          selection: selection
        }
        selection
      end

      # Drop all cached selections.
      def clear
        @entries.clear
      end

      # Drop cached selections for one record.
      #
      # @param [Object] record_key
      def clear_record(record_key)
        @entries.delete_if { |(key, _group), _| key == record_key }
      end
    end
  end
end

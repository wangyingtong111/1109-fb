# frozen_string_literal: true

module Mobility
  module LocaleGroups
    # In-memory, versioned data source used by the data layer and useful in
    # tests.
    #
    # Every write bumps an integer version for the affected record. Taking a
    # snapshot pins a copy of the data at that version, so a write happening
    # after the snapshot is taken never mutates an in-flight read. The version
    # also drives the resolver cache: a cached selection is only reusable while
    # the record is still at the version the selection was computed from.
    #
    # The store keeps prior versions on purpose. Reading an older pinned
    # version returns the older data, while a fresh read sees the newest
    # version, demonstrating that a retained result keeps its original basis
    # even after a real update.
    class VersionedStore
      include Source

      Record = Struct.new(:id, :type, :versions, keyword_init: true) do
        def current_version
          versions.length - 1
        end
      end

      def initialize
        @records = {}
        @mutex = Mutex.new
      end

      # Create a record at version 0 with an optional type and initial values.
      #
      # @param [Object] id
      # @param [Symbol, String] type record type used for dynamic contracts
      # @param [Hash] values nested +field => locale => value+ hash
      # @return [Symbol] record id
      def create(id, type: :default, values: {})
        @mutex.synchronize do
          raise ArgumentError, "record #{id.inspect} already exists" if @records.key?(id)
          @records[id] = Record.new(id: id, type: type.to_sym,
                                    versions: [normalize(values)])
          id
        end
      end

      # Write one field/locale pair and bump the version.
      #
      # @return [Integer] new version
      def write(id, field, locale, value)
        @mutex.synchronize do
          record = fetch(id)
          updated = deep_dup(record.versions.last)
          (updated[field.to_sym] ||= {})[locale.to_sym] = value
          record.versions << updated
          record.current_version
        end
      end

      # Replace the whole value set and bump the version.
      #
      # @return [Integer] new version
      def replace(id, values)
        @mutex.synchronize do
          record = fetch(id)
          record.versions << normalize(values)
          record.current_version
        end
      end

      # @return [Symbol] record type
      def record_type(id)
        fetch(id).type
      end

      # @return [Integer] current version for the record
      def record_version(id = nil)
        id ? fetch(id).current_version : @current_id&.then { |rid| fetch(rid).current_version }
      end

      # Raw read at the current version (no fallback).
      def read_field(field, locale)
        raise ArgumentError, "no current record; pass an id" unless @current_id
        values_at(@current_id, fetch(@current_id).current_version)
          .fetch(field.to_sym, {})[locale.to_sym]
      end

      # @return [Snapshot]
      def take_snapshot(version: record_version)
        raise ArgumentError, "no current record; use snapshot_for" unless @current_id
        snapshot_for(@current_id, version)
      end

      # Bind a source-like object to a single record id, implementing the
      # minimal {Source} protocol the resolver expects.
      #
      # @return [VersionedStore]
      def for_record(id)
        fetch(id)
        dup.tap { |copy| copy.instance_variable_set(:@current_id, id) }
      end

      # Build a snapshot for any record at a specific (or current) version.
      #
      # @return [Snapshot]
      def snapshot_for(id, version = nil)
        record = fetch(id)
        version ||= record.current_version
        unless version.between?(0, record.current_version)
          raise RangeError, "unknown version #{version} for record #{id.inspect}"
        end
        record_view = RecordView.new(id, record.type, self)
        Snapshot.new(record_view, version, values_at(id, version))
      end

      # Read raw values for an id/version directly.
      #
      # @return [Hash]
      def values_at(id, version)
        deep_dup(fetch(id).versions.fetch(version))
      end

      private

      def fetch(id)
        @records.fetch(id) { raise KeyError, "unknown record #{id.inspect}" }
      end

      def normalize(values)
        values.each_with_object({}) do |(field, by_locale), result|
          result[field.to_sym] = by_locale.to_h.transform_keys(&:to_sym)
        end
      end

      def deep_dup(hash)
        hash.each_with_object({}) do |(field, by_locale), result|
          result[field] = by_locale.transform_values { |value| value }
        end
      end

      # Lightweight record handle exposed through snapshots. It carries the id
      # and type but reads back through the store so dynamic contracts can use
      # +record.type+ at selection time.
      class RecordView
        attr_reader :id, :type

        def initialize(id, type, store)
          @id = id
          @type = type
          @store = store
        end

        def record_version
          @store.record_version(@id)
        end
      end
    end
  end
end

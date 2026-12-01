# frozen_string_literal: true

require 'set'

module ISO3166
  # Groups custom, hierarchical entries (regions, communities, ...) and only
  # publishes them to the live query surface once a whole batch has passed
  # validation. Every successful publish is stored as an immutable snapshot,
  # so objects already handed out for an old receipt keep interpreting against
  # the directory version they came from.
  class CustomDirectory
    # A single immutable entry of a directory snapshot.
    class Entry
      attr_reader :code, :country, :name, :type, :level, :parent_code,
                  :source_file, :line_number, :data

      def initialize(attrs)
        attrs = attrs.transform_keys(&:to_s)
        @code = attrs.fetch('code').to_s
        @country = attrs.fetch('country').to_s.upcase
        @name = attrs['name']
        @type = attrs['type']
        @level = attrs['level']
        @parent_code = attrs['parent_code']&.to_s
        @source_file = attrs['source_file']
        @line_number = attrs['line_number']
        @data = attrs.except(*ENTRY_KEYS).freeze
      end

      # The frozen identity of an entry. The same local code in another country
      # is always a different identity.
      def identity
        [country, code]
      end

      def parent_identity
        [country, parent_code] if parent_code
      end

      # Snapshot this entry was read from. Set by the directory when the
      # snapshot is built so historical objects stay interpretable.
      def origin
        @origin
      end

      def version
        origin&.version
      end

      # Resolves the parent against the snapshot this entry belongs to, never
      # against a newer directory. Returns nil for a root or an orphan kept for
      # historical attribution.
      def parent
        return nil unless parent_code && origin

        origin.find(country, parent_code)
      end

      def children
        origin.children_of(identity)
      end

      def valid?
        origin ? origin.valid_identity?(identity) : true
      end

      def ==(other)
        other.is_a?(Entry) && other.identity == identity
      end
      alias eql? ==

      def hash
        identity.hash
      end

      def to_s
        name || code
      end

      # Plain hash representation used when bridging a committed snapshot into
      # the legacy {ISO3166::Data} custom store.
      def to_data_hash
        {
          'code' => code,
          'country' => country,
          'name' => name,
          'type' => type,
          'level' => level,
          'parent_code' => parent_code,
          'version' => origin&.version
        }.merge(data)
      end

      def inspect
        "#<#{self.class.name} #{country}:#{code}#{parent_code ? " parent=#{parent_code}" : ''}>"
      end

      # @api private
      def bind_origin(snapshot)
        @origin = snapshot
        self
      end

      ENTRY_KEYS = %w[code country name type level parent_code source_file line_number].freeze
    end

    # A validation problem located on the source row.
    ValidationError = Struct.new(:reason, :code, :country, :source_file, :line_number, keyword_init: true) do
      def to_s
        location = [source_file, line_number].compact.join(':')
        "#{reason} for #{country}:#{code}#{" at #{location}" unless location.empty?}"
      end
    end

    # Immutable view of a published batch. Older snapshots stay reachable so
    # receipts read against them keep resolving their parent relations.
    class Snapshot
      attr_reader :version, :source_file, :entries

      def initialize(version, entries, source_file)
        @version = version
        @source_file = source_file
        entries = entries.transform_values { |entry| entry.dup.bind_origin(self) }
        @entries = entries.freeze
        @by_country = entries.values.group_by(&:country).transform_values! { |list| list.to_h { |e| [e.code, e] } }.freeze
        @short_codes = entries.values.group_by(&:code).freeze
      end

      def find(country, code)
        @by_country.dig(country.to_s.upcase, code.to_s)
      end

      # A short code is only a usable default fallback when it is unique across
      # countries. Same-named codes in another country never leak through.
      def find_by_code(code)
        matches = @short_codes[code.to_s] || []
        matches.first if matches.size == 1
      end

      def ambiguous_code?(code)
        (@short_codes[code.to_s] || []).size > 1
      end

      def identities
        entries.keys
      end

      def valid_identity?(identity)
        entries.key?(identity)
      end

      def children_of(identity)
        country, code = identity
        entries.values.select { |entry| entry.country == country && entry.parent_code == code }
      end

      def entries_of_type(type)
        entries.values.select { |entry| entry.type == type }
      end

      def names_by_type(type)
        entries_of_type(type).map(&:name)
      end

      def relation?(child_identity, parent_identity)
        child = entries[child_identity]
        child && child.parent_identity == parent_identity
      end
    end

    # Result of reviewing a batch. Nothing on a plan touches the live
    # directory, so an invalid batch can never expose partial entries.
    class Plan
      attr_reader :directory, :entries, :errors, :source_file,
                  :relations, :cycle_sources, :moves, :historical_references,
                  :identity_map, :base_snapshot

      def initialize(directory, rows, source_file:, base_snapshot:, allowed_levels:)
        @directory = directory
        @source_file = source_file
        @base_snapshot = base_snapshot
        @allowed_levels = allowed_levels
        @errors = []
        @entries = build_entries(rows)
        @identity_map = build_identity_map
        @relations = []
        @cycle_sources = []
        @moves = []
        @historical_references = []
        review
      end

      def valid?
        errors.empty?
      end

      def commit
        directory.commit(self)
      end

      private

      def build_entries(rows)
        rows.each_with_index.map do |row, index|
          attrs = row.transform_keys(&:to_s).merge(
            'source_file' => source_file,
            'line_number' => row.transform_keys(&:to_s)['line_number'] || index + 1
          )
          Entry.new(attrs)
        end
      end

      # Local codes stay bound to the identity already frozen in the base
      # snapshot instead of being re-resolved by name in another country.
      def build_identity_map
        @entries.each_with_object({}) do |entry, map|
          map[[entry.country, entry.code]] = entry.identity
        end
      end

      def review
        detect_duplicates
        detect_unknown_parents
        detect_level_violations
        detect_cycles
        build_relations
        analyze_impacts
      end

      def detect_duplicates
        seen = Set.new
        @entries.each do |entry|
          @errors << error(:duplicate_identity, entry) unless seen.add?(entry.identity)
        end
      end

      def resolve(identity)
        country, code = identity
        @entries.find { |entry| entry.identity == identity } || base_snapshot.find(country, code)
      end

      def detect_unknown_parents
        @entries.each do |entry|
          next unless entry.parent_code

          @errors << error(:unknown_parent, entry) unless resolve(entry.parent_identity)
        end
      end

      def detect_level_violations
        return if @allowed_levels.nil? || @allowed_levels.empty?

        @entries.each do |entry|
          next unless entry.level

          @errors << error(:disallowed_level, entry) unless @allowed_levels.include?(entry.level)
        end
      end

      def detect_cycles
        graph = merged_graph
        @cycle_sources = cycle_nodes(graph).sort
        @cycle_sources.each do |identity|
          @errors << ValidationError.new(
            reason: :cyclic_hierarchy,
            code: identity.last,
            country: identity.first,
            source_file: source_file,
            line_number: line_number_for(identity)
          )
        end
      end

      def merged_graph
        graph = {}
        base_snapshot.entries.each_value do |entry|
          graph[entry.identity] = entry.parent_identity
        end
        @entries.each do |entry|
          graph[entry.identity] = entry.parent_identity
        end
        graph
      end

      def cycle_nodes(graph)
        nodes = []
        graph.each_key do |start|
          visiting = []
          current = start
          while current && graph.key?(current)
            if (index = visiting.index(current))
              nodes.concat(visiting[index..])
              break
            end
            visiting << current
            current = graph[current]
          end
        end
        nodes.uniq
      end

      def build_relations
        return unless valid?

        @relations = @entries.filter_map do |entry|
          [entry.identity, entry.parent_identity] if entry.parent_identity
        end
      end

      def analyze_impacts
        batch_identities = @entries.map(&:identity)
        moved_identities = moved_parent_identities(batch_identities)

        moved_identities.each do |parent_identity|
          base_snapshot.children_of(parent_identity).each do |child|
            next if batch_identities.include?(child.identity)

            if identity_map.key?(child.parent_identity)
              @moves << child.identity
            else
              @historical_references << child.identity
            end
          end
        end

        analyze_orphaned_identities(batch_identities)
      end

      # A frozen identity that no longer exists in the new directory keeps the
      # references that used it as historical attribution instead of letting a
      # same local code in another country backfill them.
      def analyze_orphaned_identities(batch_identities)
        base_snapshot.entries.each do |identity, entry|
          next if batch_identities.include?(identity)
          next if entry.parent_identity.nil?
          next if identity_map.key?(entry.parent_identity)

          @historical_references << identity
        end
      end

      def moved_parent_identities(batch_identities)
        batch_identities.select do |identity|
          previous = base_snapshot.entries[identity]
          current = @entries.find { |entry| entry.identity == identity }
          next false unless previous && current

          previous.parent_identity != current.parent_identity || previous.level != current.level
        end
      end

      def line_number_for(identity)
        @entries.find { |entry| entry.identity == identity }&.line_number
      end

      def error(reason, entry)
        ValidationError.new(
          reason: reason,
          code: entry.code,
          country: entry.country,
          source_file: source_file,
          line_number: entry.line_number
        )
      end
    end

    attr_reader :snapshots, :allowed_levels

    def initialize(allowed_levels: nil)
      @allowed_levels = allowed_levels
      @snapshots = [Snapshot.new(0, {}, nil)]
      @mutex = Mutex.new
    end

    # Reviews rows without touching the live directory. The plan keeps the
    # source file location so a failed import can be fixed and retried.
    def plan(rows, source_file: nil, against: nil)
      base = snapshot_ref(against) || current
      Plan.new(self, rows, source_file: source_file, base_snapshot: base, allowed_levels: allowed_levels)
    end

    # Publishes a validated plan atomically. Partial entries from an invalid
    # batch never reach the query surface.
    def commit(plan)
      raise ArgumentError, 'cannot commit an invalid plan' unless plan.valid?

      @mutex.synchronize do
        merged = current.entries.dup
        plan.entries.each { |entry| merged[entry.identity] = entry }
        snapshot = Snapshot.new(@snapshots.size, merged, plan.source_file)
        publish_to_data_store(snapshot)
        @snapshots << snapshot
        snapshot
      end
    end

    def current
      @snapshots.last
    end

    def current_version
      current.version
    end

    def snapshot(version)
      @snapshots.find { |candidate| candidate.version == version }
    end
    alias version snapshot

    def find(country, code)
      current.find(country, code)
    end

    def find_by_code(code)
      current.find_by_code(code)
    end

    def ambiguous_code?(code)
      current.ambiguous_code?(code)
    end

    def entries_of_type(type)
      current.entries_of_type(type)
    end

    def names_by_type(type)
      current.names_by_type(type)
    end

    def children_of(identity)
      current.children_of(identity)
    end

    def reset
      @mutex.synchronize do
        @snapshots = [Snapshot.new(0, {}, nil)]
      end
    end

    private

    # Only a fully validated, committed batch reaches the real query surface.
    # Individual entries registered here are always complete, so an in-flight
    # plan can never expose a half-built custom object.
    def publish_to_data_store(snapshot)
      return unless defined?(ISO3166::Data)

      snapshot.entries.values.group_by(&:country).each do |country, entries|
        ISO3166::Data.register(
          alpha2: country,
          iso_short_name: entries.find { |entry| entry.level.nil? }&.name || entries.first.name,
          custom_directory_entries: entries.map(&:to_data_hash)
        )
      end
    end

    def snapshot_ref(reference)
      case reference
      when Snapshot then reference
      when Integer then snapshot(reference)
      end
    end
  end
end

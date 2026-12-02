require "dentaku/path"

module Dentaku
  class FlatHash
    def self.from_hash(h, key = [], acc = {})
      return acc.update(key => h)  unless h.is_a? Hash
      h.each { |k, v| from_hash(v, key + [k], acc) }
      flatten_keys(acc)
    end

    def self.from_hash_with_intermediates(h, key = [], acc = {})
      acc.update(key => h) unless key.empty?
      return unless h.is_a? Hash
      h.each { |k, v| from_hash_with_intermediates(v, key + [k], acc) }
      flatten_keys(acc)
    end

    def self.flatten_keys(hash)
      hash.each_with_object({}) do |(k, v), h|
        h[flatten_key(k)] = v
      end
    end

    def self.flatten_key(segments)
      return segments.first if segments.length == 1
      key = segments.join('.')
      key = key.to_sym if segments.first.is_a?(Symbol)
      key
    end

    def self.expand(hash)
      hash.each_with_object({}) do |(k, v), r|
        hash_levels = k.to_s.split('.')
        hash_levels = hash_levels.map(&:to_sym) if k.is_a?(Symbol)
        child_hash = hash_levels[0...-1].reduce(r) { |h, n| h[n] ||= {} }
        child_hash[hash_levels.last] = v
      end
    end

    # One resolved batch leaf: a formula/value plus the structural path it is
    # exported under. `identifier` is the solver-side variable name and stays
    # aligned with the dotted names the parser emits.
    PathEntry = Struct.new(
      :identifier,
      :value,
      :path,
      :structural_path,
      :literal_path,
      :location,
      :origin,
      :declared,
      keyword_init: true
    ) do
      def display_name
        identifier
      end
    end
    Entry = PathEntry

    # Builds path-aware entries for a batch expression hash.
    #
    # path_mode:
    #   :auto     - dotted keys follow the historical split; a dotted key
    #               that collides with a genuinely nested path is promoted to
    #               a literal column so both sources survive (default)
    #   :legacy   - every dotted key uses the historical split and collisions
    #               keep the old order-dependent overwrite semantics
    #   :explicit - only declarations and real nesting define paths;
    #               undeclared dotted keys are literal single keys
    def self.path_entries(expressions, path_mode: nil, paths: nil, literal: nil, case_sensitive: false)
      unless expressions.is_a?(::Hash)
        # A bare expression (e.g. `calculator.solve!('a.b.c')`) is a single
        # anonymous batch entry; the solver evaluates its value as a formula.
        anonymous_path = Dentaku::Path.new([""])
        return [PathEntry.new(
          identifier: "",
          value: expressions,
          path: anonymous_path,
          structural_path: anonymous_path,
          literal_path: anonymous_path,
          location: "$",
          origin: :plain,
          declared: false
        )]
      end

      PathPlanner.new(
        mode: path_mode,
        declarations: paths,
        literal_markers: literal,
        case_sensitive: case_sensitive
      ).plan(expressions)
    end

    # Inserts solved entry values back into a nested Hash/Array result tree,
    # using each entry's resolved export path.
    def self.expand_entries(entries)
      entries.reduce({}) { |root, entry| insert_path(root, entry.path.segments, entry.value) }
    end

    def self.insert_path(root, segments, value)
      return value if segments.empty?

      segment = segments.first
      if segment.is_a?(::Integer)
        root = [] unless root.is_a?(::Array)
        if segments.length == 1
          root[segment] = value
        else
          root[segment] = insert_path(root[segment], segments[1..], value)
        end
      else
        root = {} unless root.is_a?(::Hash)
        key = segment.is_a?(Dentaku::Path::Literal) ? segment.key : segment
        if segments.length == 1
          root[key] = value
        else
          root[key] = insert_path(root[key], segments[1..], value)
        end
      end
      root
    end
    private_class_method :insert_path
  end

  # Walks a batch hash into {FlatHash::PathEntry} leaves, resolves each
  # entry's export path, and reports genuine node collisions with their
  # original report locations.
  class PathPlanner
    AUTO = :auto
    LEGACY = :legacy
    EXPLICIT = :explicit
    VALID_MODES = [AUTO, LEGACY, EXPLICIT].freeze

    def initialize(mode:, declarations:, literal_markers:, case_sensitive:)
      @mode = normalize_mode(mode)
      @case_sensitive = case_sensitive
      @declarations = normalize_declarations(declarations)
      @literal_markers = normalize_markers(literal_markers)
    end

    def plan(expressions)
      entries = []
      walk(expressions, [], [], [], entries)
      resolve_paths(entries)
      assign_identifiers(entries)
      entries
    end

    private

    attr_reader :mode, :case_sensitive, :declarations, :literal_markers

    def walk(node, raw_chain, literal_segments, structural_segments, entries)
      return unless node.is_a?(::Hash)

      node.each do |raw_key, child|
        explicit_path = explicit_path_for(raw_key)
        if explicit_path
          key_segments = explicit_path.segments
          next_raw_chain = raw_chain + [explicit_path]
        else
          key_segments = nil
          next_raw_chain = raw_chain + [raw_key]
        end

        next_literal = literal_segments +
          (key_segments || [Dentaku::Path::Literal.new(raw_key)])
        next_structural = structural_segments +
          (key_segments || Dentaku::Path.split_key(raw_key))

        if child.is_a?(::Hash) && !child.empty?
          walk(child, next_raw_chain, next_literal, next_structural, entries)
        else
          entries << build_entry(
            raw_key: raw_key,
            raw_chain: next_raw_chain,
            literal_path: Dentaku::Path.new(next_literal),
            structural_path: Dentaku::Path.new(next_structural),
            value: child
          )
        end
      end
    end

    def explicit_path_for(key)
      case key
      when Dentaku::Path
        key
      when ::Array
        Dentaku::Path.parse(key)
      else
        nil
      end
    end

    def build_entry(raw_key:, raw_chain:, literal_path:, structural_path:, value:)
      historical_id = historical_identifier(raw_chain)

      if (declaration = declaration_for(raw_key, historical_id, literal_path, structural_path))
        path = declaration
        origin = :declared
        declared = true
      elsif marker?(raw_key, historical_id, literal_path, structural_path)
        path = literal_path
        origin = :marker
        declared = false
      elsif mode == EXPLICIT && dotted_key?(raw_key)
        path = literal_path
        origin = :dotted
        declared = false
      else
        path = structural_path
        origin = origin_for(raw_key, raw_chain)
        declared = false
      end

      FlatHash::PathEntry.new(
        identifier: historical_id,
        value: value,
        path: path,
        structural_path: structural_path,
        literal_path: literal_path,
        location: render_location(raw_chain),
        origin: origin,
        declared: declared
      )
    end

    # Same flat spelling the historical FlatHash produced for the solver, so
    # parser-emitted dotted identifiers line up with batch variables.
    def historical_identifier(raw_chain)
      return "" if raw_chain.empty?

      if raw_chain.length == 1
        visible_identifier(raw_chain.first)
      else
        raw_chain.map { |key| visible_identifier(key) }.join(".")
      end
    end

    def visible_identifier(key)
      case key
      when Dentaku::Path
        key.identifier
      when ::Array
        Dentaku::Path.parse(key).identifier
      else
        key.to_s
      end
    end

    def declaration_for(raw_key, historical_id, literal_path, structural_path)
      candidates = [
        raw_key,
        raw_key.to_s,
        historical_id,
        historical_id.to_sym,
        literal_path,
        structural_path
      ]
      candidates << raw_key.to_sym if raw_key.respond_to?(:to_sym)

      found = candidates.filter_map { |candidate| declarations[candidate] }.uniq
      return nil if found.empty?
      return found.first if found.length == 1

      raise ::ArgumentError,
            "conflicting path declarations for #{historical_id}: " \
            "#{found.map { |path| path.location }.join(', ')}"
    end

    def marker?(raw_key, historical_id, literal_path, structural_path)
      candidates = [
        raw_key,
        raw_key.to_s,
        historical_id,
        historical_id.to_sym,
        literal_path,
        structural_path,
        Dentaku::Path.new(literal_path.segments)
      ]
      candidates << raw_key.to_sym if raw_key.respond_to?(:to_sym)

      literal_markers.any? do |marker|
        candidates.include?(marker) ||
          candidates.any? { |candidate| candidate.to_s == marker.to_s }
      end
    end

    def dotted_key?(key)
      !key.is_a?(Dentaku::Path) && !key.is_a?(::Array) && key.to_s.include?(".")
    end

    def origin_for(raw_key, raw_chain)
      return :dotted if dotted_key?(raw_key)
      raw_chain.length > 1 ? :nested : :plain
    end

    def resolve_paths(entries)
      return if mode == LEGACY

      promote_dotted_collisions(entries) if mode == AUTO
      check_same_node_conflicts(entries)
      check_prefix_conflicts(entries)
    end

    # A dotted spelling and a real nested chain describe the same historical
    # path. When they coexist, the dotted entry is the legacy literal column
    # (its export key keeps the dots) and the nested entry keeps the
    # structural path that dotted formula syntax has always meant.
    def promote_dotted_collisions(entries)
      loop do
        changed = false
        entries.group_by { |entry| identity_key(entry.path) }.each_value do |group|
          next if group.length < 2

          group.each do |entry|
            next unless entry.origin == :dotted

            entry.path = entry.literal_path
            entry.origin = :literal
            changed = true
          end
        end

        entries.combination(2).each do |left, right|
          next unless prefix_pair?(left, right)

          [left, right].each do |entry|
            next unless entry.origin == :dotted

            entry.path = entry.literal_path
            entry.origin = :literal
            changed = true
          end
        end
        break unless changed
      end
    end

    def prefix_pair?(left, right)
      left_identity = identity_key(left.path)
      right_identity = identity_key(right.path)

      (left_identity.length < right_identity.length &&
        left_identity == right_identity.first(left_identity.length)) ||
        (right_identity.length < left_identity.length &&
          right_identity == left_identity.first(right_identity.length))
    end

    def check_same_node_conflicts(entries)
      entries.group_by { |entry| identity_key(entry.path) }.each_value do |group|
        next if group.length < 2

        raise Dentaku::PathConflictError.new(
          group.first.path,
          group.map { |entry| conflict_location(entry) }
        )
      end
    end

    def check_prefix_conflicts(entries)
      entries.combination(2).each do |left, right|
        left_identity = identity_key(left.path)
        right_identity = identity_key(right.path)

        if left_identity.length < right_identity.length &&
           left_identity == right_identity.first(left_identity.length)
          raise_prefix_conflict(left, right)
        elsif right_identity.length < left_identity.length &&
              right_identity == left_identity.first(right_identity.length)
          raise_prefix_conflict(right, left)
        end
      end
    end

    def raise_prefix_conflict(shorter, longer)
      raise Dentaku::PathConflictError.new(
        shorter.path,
        [conflict_location(shorter), conflict_location(longer)],
        detail: "one entry provides a value where the other needs a nested container"
      )
    end

    def conflict_location(entry)
      "#{entry.identifier} at report path #{entry.location}"
    end

    # Type-tagged, case-normalized identity used for collision detection.
    # Literal and ordinary segments that spell the same hash key identify the
    # same output node; Integer indices remain distinct from string keys.
    def identity_key(path)
      path.segments.map do |segment|
        case segment
        when ::Integer
          [:index, segment]
        when Dentaku::Path::Literal
          normalize(segment.key)
        else
          normalize(segment)
        end
      end
    end

    def render_location(raw_chain)
      raw_chain.reduce("$") do |text, key|
        case key
        when ::Integer
          "#{text}[#{key}]"
        when Dentaku::Path
          key.location(text)
        when ::Array
          Dentaku::Path.parse(key).location(text)
        else
          key_location(text, key)
        end
      end
    end

    def key_location(text, key)
      rendered = key.to_s
      if rendered.empty? || rendered.match?(/[.\[\]\s'\\]/)
        escaped = rendered.gsub("\\") { "\\\\" }.gsub("'") { "\\'" }
        "#{text}['#{escaped}']"
      else
        "#{text}.#{rendered}"
      end
    end

    def assign_identifiers(entries)
      used = {}
      entries.group_by { |entry| normalize(entry.identifier) }.each_value do |group|
        canonical =
          if mode == LEGACY
            group.last
          else
            group.find { |entry| !entry.path.literal? } || group.first
          end

        assign_identifier(canonical, canonical.identifier, used)
        group.reject { |entry| entry.equal?(canonical) }.each do |entry|
          assign_identifier(entry, entry.identifier, used)
        end
      end
    end

    def assign_identifier(entry, base, used)
      candidate = base.to_s
      suffix = 0
      while used.key?(normalize(candidate))
        suffix += 1
        candidate = "#{base}__path#{suffix}"
      end
      entry.identifier = candidate
      used[normalize(candidate)] = true
    end

    def normalize(value)
      case_sensitive ? value.to_s : value.to_s.downcase
    end

    def normalize_mode(value)
      return AUTO if value.nil? || value == true
      return LEGACY if value == false

      normalized = value.to_sym
      if %i[declared segments new explicit paths path enabled].include?(normalized)
        return EXPLICIT
      end
      normalized = AUTO if %i[on default].include?(normalized)
      normalized = LEGACY if %i[old disabled].include?(normalized)
      return normalized if VALID_MODES.include?(normalized)

      raise ::ArgumentError, "unknown path mode: #{value.inspect} (expected :auto, :legacy or :explicit)"
    end

    def normalize_declarations(declarations)
      return {} if declarations.nil?
      unless declarations.respond_to?(:each_pair) || declarations.respond_to?(:each)
        raise ::ArgumentError, "paths must be a Hash of formula names to path specifications"
      end

      declarations.each_with_object({}) do |(name, spec), result|
        path = Dentaku::Path.parse(spec)
        result[name] = path
        result[name.to_s] = path
        result[name.to_sym] = path if name.respond_to?(:to_sym)
      end
    end

    def normalize_markers(markers)
      values =
        case markers
        when nil then []
        when ::Hash then markers.keys
        when ::Array then markers
        else [markers]
        end

      values.flat_map do |marker|
        case marker
        when Dentaku::Path
          [marker, marker.to_s]
        when ::Array
          path = Dentaku::Path.parse(marker)
          [path, path.to_s, marker]
        else
          variants = [marker, marker.to_s]
          variants << marker.to_sym if marker.respond_to?(:to_sym)
          variants
        end
      end.uniq
    end
  end
end

# frozen_string_literal: true

module Psych
  module SourceOptions
    SOURCE_OPTION = /(?:source|provenance|origin|location|line|trace|track)/i

    def self.normalize source, options
      requested = !!source
      options.keys.each do |key|
        if key.to_s.match?(SOURCE_OPTION)
          requested ||= !!options.delete(key)
        end
      end

      unless options.empty?
        names = options.keys.map(&:inspect)
        label = names.length == 1 ? "keyword" : "keywords"
        raise ArgumentError, "unknown #{label}: #{names.join(', ')}"
      end

      requested
    end
  end

  ###
  # Information about where an effective mapping entry was defined.
  #
  # +line+, +column+, +end_line+, and +end_column+ use the same one-based
  # numbering a person sees in an editor.  +path+ walks from the merge site to
  # the definition that supplied the value.  Each entry in +path+ is itself a
  # SourceLocation.
  class SourceLocation < Numeric
    attr_reader :line, :column, :end_line, :end_column
    attr_reader :anchor, :kind, :path, :key, :value
    attr_reader :node, :key_node, :value_node, :mapping_node

    def initialize line:, column: nil, end_line: nil, end_column: nil,
                   anchor: nil, kind: :value, path: nil, key: nil, value: nil,
                   node: nil, key_node: nil, value_node: nil, mapping_node: nil,
                   direct: false, children: nil, raw_line: nil, raw_column: nil
      @line = line
      @column = column
      @end_line = end_line
      @end_column = end_column
      @anchor = anchor
      @kind = kind
      @path = (path || [self]).freeze
      @key = key
      @value = value
      @node = node
      @key_node = key_node
      @value_node = value_node
      @mapping_node = mapping_node
      @direct = direct
      @children = children
      @raw_line = raw_line
      @raw_column = raw_column
    end

    def self.from_node node, anchor: nil, kind: :value, key: nil, value: nil,
                       key_node: nil, value_node: nil, mapping_node: nil,
                       direct: false, children: nil
      if node
        line = node.start_line
        column = node.start_column
        end_line = node.end_line
        end_column = node.end_column
        raw_line = line
        raw_column = column
        line = line + 1 if line
        column = column + 1 if column
        end_line = end_line + 1 if end_line
        end_column = end_column + 1 if end_column
      end

      new(
        line: line,
        column: column,
        end_line: end_line,
        end_column: end_column,
        anchor: anchor,
        kind: kind,
        key: key,
        value: value,
        node: node,
        key_node: key_node,
        value_node: value_node,
        mapping_node: mapping_node,
        direct: direct,
        children: children,
        raw_line: raw_line,
        raw_column: raw_column
      )
    end

    def direct?
      @direct
    end

    def local?
      @direct
    end

    def inherited?
      !@direct
    end

    def merged?
      inherited?
    end

    def start_line
      @line
    end

    def start_column
      @column
    end

    def raw_start_line
      @raw_line
    end

    def raw_start_column
      @raw_column
    end

    def definition
      @path.last || self
    end

    def definition_line
      definition.line
    end

    def definition_anchor
      definition.anchor
    end

    def lines
      @path.map(&:line)
    end

    def unique_lines
      lines.uniq
    end

    def anchors
      @path.map(&:anchor).compact.uniq
    end

    def aliases
      @path.select { |entry| entry.kind == :alias }.map(&:anchor).compact.uniq
    end

    def trail
      @path.map { |entry| entry.to_h }
    end

    def with_path path, direct: @direct
      self.class.new(
        line: @line,
        column: @column,
        end_line: @end_line,
        end_column: @end_column,
        anchor: @anchor,
        kind: @kind,
        path: path,
        key: @key,
        value: @value,
        node: @node,
        key_node: @key_node,
        value_node: @value_node,
        mapping_node: @mapping_node,
        direct: direct,
        children: @children,
        raw_line: @raw_line,
        raw_column: @raw_column
      )
    end

    def [](name)
      case name
      when :line, "line", :start_line, "start_line", :line_number, "line_number"
        @line
      when :column, "column", :start_column, "start_column"
        @column
      when :end_line, "end_line"
        @end_line
      when :end_column, "end_column"
        @end_column
      when :anchor, "anchor"
        @anchor
      when :kind, "kind"
        @kind
      when :key, "key"
        @key
      when :value, "value"
        @value
      when :path, "path"
        @path
      when :lines, "lines"
        lines
      when :unique_lines, "unique_lines"
        unique_lines
      when :anchors, "anchors"
        anchors
      when :aliases, "aliases"
        aliases
      when :direct, "direct"
        @direct
      when :inherited, "inherited"
        inherited?
      when :node, "node"
        @node
      when :key_node, "key_node"
        @key_node
      when :value_node, "value_node"
        @value_node
      else
        if @children.respond_to?(:source)
          @children.source(name)
        elsif @children
          @children[name]
        end
      end
    end

    def dig(*path)
      key = path.shift
      found = self[key]
      return found if path.empty?
      found.dig(*path) if found.respond_to?(:dig)
    end

    def fetch(name, *default, &block)
      found = self[name]
      return found unless found.nil?
      return yield(name) if block
      return default.first unless default.empty?
      raise KeyError, "key not found: #{name.inspect}"
    end

    def source(*path)
      return self if path.empty? && !@children.respond_to?(:source)
      return @children.source(*path) if @children.respond_to?(:source)
      nil
    end

    alias source_location source

    def provenance(*path)
      path.empty? ? self : source(*path)
    end

    def origin(*path)
      path.empty? ? definition : source(*path)
    end

    def source_line(*path)
      return nil if path.empty?
      location = source(*path)
      location && location.line
    end

    def source_path(*path)
      return nil if path.empty?
      location = source(*path)
      location && location.path
    end

    def location
      self
    end

    def defined_at
      definition
    end

    alias source_of defined_at
    alias source_for defined_at
    alias where defined_at

    def line_number
      @line
    end

    alias lineno line_number
    alias line_no line_number

    def name
      @anchor
    end

    def key_name
      @key
    end

    def value_name
      @value
    end

    def to_i
      @line
    end

    def to_int
      @line
    end

    def to_f
      @line.to_f
    end

    def to_s
      @line.to_s
    end

    def ==(other)
      if other.is_a?(SourceLocation)
        @line == other.line &&
          @anchor == other.anchor &&
          @kind == other.kind &&
          @path.map { |entry| [entry.line, entry.anchor, entry.kind] } ==
            other.path.map { |entry| [entry.line, entry.anchor, entry.kind] }
      elsif other.is_a?(Integer)
        @line == other
      elsif other.is_a?(String)
        @anchor == other || @line.to_s == other
      elsif other.is_a?(Hash)
        other.all? { |name, value| self[name] == value }
      else
        false
      end
    end

    def eql?(other)
      self == other
    end

    def to_h
      {
        line: @line,
        column: @column,
        end_line: @end_line,
        end_column: @end_column,
        anchor: @anchor,
        kind: @kind,
        direct: @direct,
        path: @path.map { |entry| {
          line: entry.line,
          column: entry.column,
          anchor: entry.anchor,
          kind: entry.kind
        } }
      }
    end

    def as_json(*)
      @line
    end

    def to_json(*args)
      @line.to_json(*args)
    end

    def inspect
      "#<#{self.class} line=#{@line.inspect} anchor=#{@anchor.inspect} direct=#{@direct}>"
    end
  end

  ###
  # A Hash that also remembers where each effective mapping entry came from.
  #
  # Plain calls to +source+, +source_location+, +source_line+, and
  # +source_path+ accept either a list of keys or a single array of keys.
  class SourceHash < Hash
    def initialize(*args, &block)
      super
      @__psych_source_records = {}
    end

    def initialize_copy other
      super
      @__psych_source_records = other.__psych_source_records.dup
    end

    def source(*path)
      keys = normalize_source_path(path)
      return source_map if keys.empty?
      __psych_source_lookup(keys)
    end

    alias source_location source
    alias provenance source
    alias origin source
    alias source_of source
    alias source_for source
    alias key_source source
    alias defined_at source
    alias where source
    alias source_at source
    alias source_info source

    def source_line(*path)
      return nil if path.empty?
      location = source(*path)
      location && location.line
    end

    alias line_of source_line
    alias source_line_for source_line
    alias definition_line source_line

    def source_locations(*path)
      path.empty? ? source_map : source(*path)
    end

    def locations(*path)
      source_locations(*path)
    end

    def source_path(*path)
      return nil if path.empty?
      location = source(*path)
      location && location.path
    end

    def source_anchor(*path)
      location = source(*path)
      location && location.anchor
    end

    def source_map
      __psych_source_records
    end

    alias sources source_map
    alias source_records source_map

    def __psych_source_record(key)
      __psych_source_records[key] ||
        __psych_source_records[key.to_s] ||
        (key.respond_to?(:to_sym) && __psych_source_records[key.to_sym])
    end

    def __psych_set_source(key, location)
      @__psych_source_records[key] = location
    end

    protected

    def __psych_source_records
      @__psych_source_records
    end

    private

    def normalize_source_path(path)
      keys = path.length == 1 && path.first.is_a?(Array) ? path.first : path
      keys = keys.flatten
      if keys.length == 1 && keys.first.is_a?(String) && !__psych_source_record(keys.first)
        dotted = keys.first.split(".")
        keys = dotted if dotted.length > 1
      end
      keys
    end

    def __psych_source_lookup(keys)
      current = self
      keys.each_with_index do |key, index|
        return nil unless current.is_a?(SourceHash)
        record = current.__psych_source_record(key)
        return nil unless record
        return record if index == keys.length - 1

        value = current[key]
        value = current[key.to_s] unless current.key?(key) || !key.respond_to?(:to_s)
        value = current[key.to_sym] if !current.key?(key) && key.respond_to?(:to_sym) && current.key?(key.to_sym)
        return nil unless value.is_a?(SourceHash)
        current = value
      end
      nil
    end
  end
end

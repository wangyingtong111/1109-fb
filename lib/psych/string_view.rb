# frozen_string_literal: true

require_relative "nodes"
require_relative "visitors/to_ruby"

module Psych
  class StringView
    class ConflictError < StandardError
      attr_reader :query

      def initialize(query)
        @query = query
        paths = query.candidates.map { |candidate| candidate.key.inspect }
        super("multiple YAML keys resolve to string path #{query.path.join(".")}: #{paths.join(", ")}")
      end
    end

    class Location
      attr_reader :file, :start_line, :start_column, :end_line, :end_column

      def initialize(start_line, start_column, end_line, end_column, file = nil)
        @file = file
        @start_line = start_line
        @start_column = start_column
        @end_line = end_line
        @end_column = end_column
      end

      def line
        @start_line.nil? ? nil : @start_line + 1
      end
      alias_method :line_number, :line

      def column
        @start_column.nil? ? nil : @start_column + 1
      end
      alias_method :column_number, :column

      def to_s
        [@file, line, column].compact.join(":")
      end

      def to_h
        {
          file: file,
          line: line,
          column: column,
          start_line: start_line,
          start_column: start_column,
          end_line: end_line,
          end_column: end_column
        }
      end

      def [](name)
        to_h[name.to_sym]
      end

      def =~(pattern)
        to_s =~ pattern
      end
    end

    class Candidate
      attr_reader :path, :key, :key_node, :value, :location, :kind, :source_path

      def initialize(path:, key:, key_node:, value:, location:, kind:, source_path:)
        @path = path.freeze
        @key = key
        @key_node = key_node
        @value = value
        @location = location
        @kind = kind
        @source_path = source_path&.freeze
      end

      def key_type
        @key.class
      end
      alias_method :type, :key_type

      def key_type_name
        key_type.name
      end

      def value_type
        @value.class
      end

      def file
        @location&.file
      end

      def line
        @location&.line
      end
      alias_method :line_number, :line

      def column
        @location&.column
      end
      alias_method :column_number, :column

      def definition_location
        @location&.to_s
      end

      def mapping_key?
        @kind == :mapping_key
      end

      def sequence_index?
        @kind == :sequence_index
      end

      def to_h
        {
          path: @path.dup,
          key: @key,
          key_type: key_type,
          type: key_type,
          key_type_name: key_type_name,
          value: @value,
          value_type: value_type,
          location: @location&.to_h,
          definition_location: definition_location,
          source_path: @source_path&.dup,
          kind: @kind
        }
      end

      def [](name)
        to_h[name.to_sym]
      end

      alias_method :to_hash, :to_h
    end

    class Query
      attr_reader :view, :path, :candidates
      include Enumerable

      def initialize(view, path, candidates)
        @view = view
        @path = path.freeze
        @candidates = candidates
      end

      def each(&block)
        @candidates.each(&block)
      end

      def size
        @candidates.size
      end
      alias_method :length, :size

      def [](index)
        @candidates[index]
      end

      alias_method :entries, :candidates

      def conflict?
        @candidates.size > 1
      end
      alias_method :ambiguous?, :conflict?

      def empty?
        @candidates.empty?
      end

      def value
        @candidates.size == 1 ? @candidates.first.value : nil
      end

      def candidate_for(candidate: nil, key: nil, key_type: nil, type: nil, prefer: nil, &block)
        if block_given?
          found = @candidates.find { |item| yield(item) }
        elsif !candidate.nil?
          found = @candidates.find { |item| item.equal?(candidate) || item == candidate }
        elsif !key.nil?
          found = @candidates.find { |item| item.key == key }
        elsif !key_type.nil? || !type.nil?
          wanted = key_type || type
          found = @candidates.find do |item|
            item.key_type == wanted || item.key_type.name == wanted.to_s
          end
        elsif !prefer.nil?
          wanted_types =
            case prefer
            when :integer, :int, Integer then [Integer]
            when :string, :str, String then [String]
            when :boolean, :bool then [TrueClass, FalseClass]
            when :float, :number then [Numeric]
            else [prefer]
            end
          found = @candidates.find { |item| wanted_types.include?(item.key_type) }
        else
          raise ArgumentError, "a candidate, key, key_type, or block is required"
        end

        raise ArgumentError, "no matching string-path candidate" unless found
        found
      end

      def choose_candidate(**options, &block)
        candidate_for(**options, &block)
      end

      def choose(**options, &block)
        choose_candidate(**options, &block).value
      end
      alias_method :resolve, :choose

      def to_h
        {
          path: @path.dup,
          conflict: conflict?,
          value: value,
          candidates: @candidates.map(&:to_h)
        }
      end
    end

    Binding = Struct.new(:key, :key_node, :value_node, :location, :source_path, :kind)
    private_constant :Binding

    def self.load(source, filename: nil, **options)
      new(source, filename: filename, **options)
    end

    class << self
      alias_method :parse, :load
    end

    def self.load_file(path, **options)
      File.open(path, "r:bom|utf-8") do |io|
        new(io, filename: path.to_s, **options)
      end
    end

    attr_reader :filename, :native, :groups

    def initialize(source = nil, filename: nil, symbolize_names: false)
      @filename = filename || source_path_from(source)
      @symbolize_names = symbolize_names
      @groups = {}
      @anchors = {}
      @models = {}
      @lexical_paths = {}

      if source.nil?
        @native = nil
      elsif source.is_a?(String) || source.respond_to?(:read)
        document = Psych.parse(source, filename: @filename)
        if document == false
          @document = nil
          @root = nil
          @native = nil
        else
          @document = document
          @root = document.root
          @converter = Visitors::ToRuby.create(symbolize_names: symbolize_names)
          @native = @converter.accept(document)
          prepare_ast
          index_ast(@root, [])
        end
      elsif source.is_a?(Nodes::Node)
        @document = source.is_a?(Nodes::Document) ? source : nil
        @root = source.is_a?(Nodes::Document) ? source.root : source
        @converter = Visitors::ToRuby.create(symbolize_names: symbolize_names)
        @native = @converter.accept(@document || @root)
        prepare_ast
        index_ast(@root, [])
      elsif source.is_a?(Hash) || source.is_a?(Array)
        @native = source
        index_ruby(source, [])
      else
        raise ArgumentError, "unsupported StringView source: #{source.class}"
      end
    end

    def query(*path)
      segments = coerce_path(*path)
      Query.new(self, segments, (@groups[segments] || []).dup)
    end
    alias_method :get, :query
    alias_method :at_path, :query
    alias_method :path, :query
    alias_method :lookup, :query
    alias_method :find_path, :query
    alias_method :path_for, :query

    def [](*path)
      result = query(*path)
      return nil if result.empty?
      return result if result.conflict?
      result.value
    end
    alias_method :dig, :[]

    def candidates(*path)
      query(*path).candidates
    end

    def conflict?(*path)
      query(*path).conflict?
    end

    def fetch(*path, &block)
      result = query(*path)
      if result.empty?
        return yield(result.path) if block_given?
        raise KeyError, "path not found: #{result.path.join(".")}"
      end
      if result.conflict?
        return yield(result) if block_given?
        raise ConflictError.new(result)
      end
      result.value
    end

    def choose(*path, **options, &block)
      query(*path).choose(**options, &block)
    end
    alias_method :resolve, :choose

    def has_path?(*path)
      !query(*path).empty?
    end
    alias_method :key?, :has_path?
    alias_method :include?, :has_path?

    def conflicts
      @groups.each_with_object([]) do |(path, candidates), output|
        result = Query.new(self, path, candidates.dup)
        output << result if result.conflict?
      end
    end

    def conflict_paths
      conflicts.map(&:path)
    end

    def each
      return enum_for(:each) unless block_given?
      @groups.each do |path, candidates|
        yield Query.new(self, path, candidates.dup)
      end
    end
    include Enumerable

    def to_h
      each_with_object({}) do |result, output|
        output[result.path.join(".")] = result.to_h
      end
    end

    private

    def source_path_from(source)
      return nil unless source.respond_to?(:path) && !source.is_a?(String)
      source.path
    end

    def coerce_path(*path)
      if path.length == 1
        input = path.first
        return input.segments.freeze if input.respond_to?(:segments)
        if input.is_a?(Array)
          return input.map { |segment| normalize_key(segment) }.freeze
        end
        return parse_string_path(input.to_s) if input.is_a?(String)
        return [normalize_key(input)].freeze
      end
      path.map { |segment| normalize_key(segment) }.freeze
    end

    def parse_string_path(string)
      return [].freeze if string.empty?
      if string.start_with?("/")
        segments = string.split("/")[1..] || []
        return segments.map { |segment| segment.gsub("~1", "/").gsub("~0", "~") }.freeze
      end

      segments = []
      current = String.new
      escaped = false
      string.each_char do |char|
        if escaped
          current << char
          escaped = false
        elsif char == "\\"
          escaped = true
        elsif char == "." || char == "/"
          segments << current
          current = String.new
        else
          current << char
        end
      end
      segments << current unless escaped
      segments.freeze
    end

    def normalize_key(key)
      case key
      when String then key
      when Symbol then key.to_s
      when nil then ""
      else key.to_s
      end
    end

    def prepare_ast
      walk_ast(@root, [])
    end

    def walk_ast(node, path)
      return unless node.is_a?(Nodes::Node)

      if node.respond_to?(:anchor) && node.anchor && !node.is_a?(Nodes::Alias)
        @anchors[node.anchor] ||= node
      end

      case node
      when Nodes::Mapping
        node.children.each_slice(2) do |key_node, value_node|
          key_path = path + [normalize_key(@converter.accept(key_node))]
          @lexical_paths[key_node] = key_path.freeze
          walk_ast(value_node, key_path)
        end
      when Nodes::Sequence
        node.children.each_with_index do |child, index|
          walk_ast(child, path + [index.to_s])
        end
      when Nodes::Stream
        node.children.each { |document| walk_ast(document, path) }
      when Nodes::Document
        walk_ast(node.root, path)
      end
    end

    def resolve_node(node)
      seen = {}
      while node.is_a?(Nodes::Alias)
        anchor = node.anchor
        raise Psych::AnchorNotDefined, anchor if seen[anchor]
        seen[anchor] = true
        node = @anchors[anchor]
        raise Psych::AnchorNotDefined, anchor if node.nil?
      end
      node
    end

    def location_for(node)
      return nil unless node.respond_to?(:start_line)
      Location.new(node.start_line, node.start_column, node.end_line, node.end_column, @filename)
    end

    def merge_key?(key_node, key)
      key == "<<" && key_node.tag != "tag:yaml.org,2002:str"
    end

    def mapping_model(node)
      @models[node] ||= build_mapping_model(node)
    end

    def build_mapping_model(node)
      entries = {}
      order = []

      node.children.each_slice(2) do |key_node, value_node|
        key = @converter.accept(key_node)
        if merge_key?(key_node, key)
          append_merge(entries, order, key_node, value_node)
        else
          binding = Binding.new(
            key,
            key_node,
            value_node,
            location_for(key_node),
            @lexical_paths[key_node],
            :mapping_key
          )
          assign_binding(entries, order, binding)
        end
      end

      order.map { |key| entries[key] }
    end

    def append_merge(entries, order, merge_key_node, value_node)
      resolved = resolve_node(value_node)
      case resolved
      when Nodes::Mapping
        apply_model(entries, order, mapping_model(resolved))
      when Nodes::Sequence
        sources = resolved.children.map { |child| resolve_node(child) }
        if sources.all? { |source| source.is_a?(Nodes::Mapping) }
          combined_entries = {}
          combined_order = []
          sources.reverse_each do |source|
            apply_model(combined_entries, combined_order, mapping_model(source))
          end
          apply_model(entries, order, combined_order.map { |key| combined_entries[key] })
        else
          add_merge_fallback(entries, order, merge_key_node, value_node)
        end
      else
        add_merge_fallback(entries, order, merge_key_node, value_node)
      end
    rescue Psych::AnchorNotDefined
      raise
    end

    def add_merge_fallback(entries, order, merge_key_node, value_node)
      binding = Binding.new(
        "<<",
        merge_key_node,
        value_node,
        location_for(merge_key_node),
        @lexical_paths[merge_key_node],
        :mapping_key
      )
      assign_binding(entries, order, binding)
    end

    def assign_binding(entries, order, binding)
      order << binding.key unless entries.key?(binding.key)
      entries[binding.key] = binding
    end

    def apply_model(entries, order, model)
      model.each { |binding| assign_binding(entries, order, binding) }
    end

    def add_group(path, candidate)
      @groups[path] ||= []
      @groups[path] << candidate
    end

    def index_ast(node, path)
      return if node.nil?
      node = resolve_node(node)

      case node
      when Nodes::Mapping
        mapping_model(node).each do |binding|
          child_path = (path + [normalize_key(binding.key)]).freeze
          candidate = Candidate.new(
            path: child_path,
            key: binding.key,
            key_node: binding.key_node,
            value: @converter.accept(binding.value_node),
            location: binding.location,
            kind: binding.kind,
            source_path: binding.source_path
          )
          add_group(child_path, candidate)
          index_ast(binding.value_node, child_path)
        end
      when Nodes::Sequence
        node.children.each_with_index do |child, index|
          child_path = (path + [index.to_s]).freeze
          candidate = Candidate.new(
            path: child_path,
            key: index,
            key_node: nil,
            value: @converter.accept(child),
            location: location_for(child),
            kind: :sequence_index,
            source_path: child_path
          )
          add_group(child_path, candidate)
          index_ast(child, child_path)
        end
      when Nodes::Document
        index_ast(node.root, path)
      when Nodes::Stream
        node.children.each { |document| index_ast(document, path) }
      when Nodes::Scalar
        if path.empty?
          candidate = Candidate.new(
            path: [].freeze,
            key: nil,
            key_node: node,
            value: @converter.accept(node),
            location: location_for(node),
            kind: :root,
            source_path: [].freeze
          )
          add_group([].freeze, candidate)
        end
      end
    end

    def index_ruby(value, path)
      case value
      when Hash
        value.each do |key, child_value|
          child_path = (path + [normalize_key(key)]).freeze
          candidate = Candidate.new(
            path: child_path,
            key: key,
            key_node: nil,
            value: child_value,
            location: nil,
            kind: :mapping_key,
            source_path: child_path
          )
          add_group(child_path, candidate)
          index_ruby(child_value, child_path)
        end
      when Array
        value.each_with_index do |child_value, index|
          child_path = (path + [index.to_s]).freeze
          candidate = Candidate.new(
            path: child_path,
            key: index,
            key_node: nil,
            value: child_value,
            location: nil,
            kind: :sequence_index,
            source_path: child_path
          )
          add_group(child_path, candidate)
          index_ruby(child_value, child_path)
        end
      end
    end
  end

  StringPathView = StringView
  StringPath = StringView
  StringCandidate = StringView::Candidate
  StringPathCandidate = StringView::Candidate
  StringPathQuery = StringView::Query
  StringPathConflict = StringView::ConflictError
end

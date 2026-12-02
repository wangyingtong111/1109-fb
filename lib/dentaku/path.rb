module Dentaku
  # A structural path identifying one node inside a batch result tree.
  #
  # Segments are hash keys by default. An Integer segment is an array index.
  # A Literal segment is one exact external column name: it may contain dots
  # and is never split into several path segments.
  #
  #   Dentaku::Path.segments("region", "rate")       # region -> rate
  #   Dentaku::Path.literal("region.rate")           # one key "region.rate"
  #   Dentaku::Path.segments("rows", 0, "rate")      # rows[0] -> rate
  #
  # A Path used as an expression hash key is also a formula declaration. Its
  # `name` is the formula-side identifier; without a name the visible path
  # spelling is used.
  class Path
    # A path segment that must be used as one exact key, never split.
    class Literal
      attr_reader :key

      def initialize(key)
        @key = key
        freeze
      end

      def to_s
        key.to_s
      end

      def ==(other)
        other.is_a?(Literal) && key == other.key
      end
      alias_method :eql?, :==

      def hash
        [Literal, key].hash
      end
    end

    attr_reader :segments, :name

    def initialize(segments, name: nil)
      @segments = Array(segments).freeze
      @name = name&.to_s
      freeze
    end

    def self.segments(*segments, name: nil)
      new(segments, name: name)
    end

    def self.literal(key, name: nil)
      new([Literal.new(key)], name: name)
    end

    def self.index(index, name: nil)
      new([index], name: name)
    end

    # Accepts a Path, an array of segments, a dotted String/Symbol (split
    # historically), a bare Integer index, or a Hash declaration with
    # `segments:`/`path:` and optional `literal:` markers.
    def self.parse(spec)
      case spec
      when Path
        spec
      when Array
        new(spec)
      when Hash
        parse_hash(spec)
      when String, Symbol
        new(split_key(spec))
      when Integer
        new([spec])
      else
        raise ::ArgumentError, "invalid path specification: #{spec.inspect}"
      end
    end

    # Splits a dotted key the way batch solving historically did. Symbol keys
    # keep their symbol flavor so nested symbol-keyed reports still produce
    # symbol keys.
    def self.split_key(key)
      parts = key.to_s.split(".")
      key.is_a?(Symbol) ? parts.map(&:to_sym) : parts
    end

    def identifier
      name || segments.map(&:to_s).join(".")
    end

    def to_s
      identifier
    end

    def literal?
      segments.any? { |segment| segment.is_a?(Literal) }
    end

    # Returns a copy with prefix segments prepended. Used to render nested
    # declarations in report coordinates.
    def with_prefix(prefix, name: self.name)
      self.class.new(Array(prefix) + segments, name: name)
    end

    # Renders a report-style coordinate such as `$.region.rate`,
    # `$['region.rate']` or `$.rows[0].rate`.
    def location(prefix = "$")
      segments.reduce(prefix) do |text, segment|
        case segment
        when Integer
          "#{text}[#{segment}]"
        when Literal
          append_key(text, segment.key)
        else
          append_key(text, segment)
        end
      end
    end

    def ==(other)
      other.is_a?(Path) && identity == other.identity
    end
    alias_method :eql?, :==

    def hash
      [Path, identity].hash
    end

    # Type-tagged identity so Integer index 0 and String key "0" never merge.
    def identity
      segments.map do |segment|
        case segment
        when Integer
          [:index, segment]
        when Literal
          [:literal, segment.key.to_s]
        else
          [:key, segment.to_s]
        end
      end
    end

    private

    def append_key(text, key)
      rendered = key.to_s
      if rendered.empty? || rendered.match?(/[.\[\]\s'\\]/)
        escaped = rendered.gsub("\\") { "\\\\" }.gsub("'") { "\\'" }
        "#{text}['#{escaped}']"
      else
        "#{text}.#{rendered}"
      end
    end

    private_class_method def self.parse_hash(spec)
      raw_segments = spec[:segments] || spec[:path]
      raise ::ArgumentError, "invalid path specification: #{spec.inspect}" if raw_segments.nil?

      segments = Array(raw_segments)
      name = spec[:name] || spec[:as]
      case spec[:literal]
      when true
        new([Literal.new(segments.join("."))], name: name)
      when Array
        marked = spec[:literal]
        resolved = segments.each_with_index.map do |segment, index|
          marked.include?(index) || marked.include?(segment) ? Literal.new(segment) : segment
        end
        new(resolved, name: name)
      else
        new(segments, name: name)
      end
    end
  end
end

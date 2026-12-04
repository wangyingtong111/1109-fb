# frozen_string_literal: true

module Liquid
  # A Fragment is the structured counterpart of a single rendered output
  # (a `{{ ... }}` expression or an `{% echo %}` tag).
  #
  # Unlike the concatenated render output, a fragment keeps the *raw* value
  # that the expression evaluated to. Arrays are preserved as arrays (their
  # elements are not flattened or split on any separator), empty arrays stay
  # empty, and +nil+ is kept distinct from an output that was never produced.
  #
  # Each fragment also records the bookkeeping needed to correlate it with the
  # plain text render: its unique +path+, output +type+, originating template
  # and line, and the exact +text+ that was appended to the render buffer.
  class Fragment
    # Stable, machine readable name of the Ruby value the output resolved to.
    # These mirror Liquid's own value vocabulary rather than Ruby class names
    # so that drops and other Liquid values report a meaningful type.
    TYPES = {
      NilClass => "nil",
      TrueClass => "boolean",
      FalseClass => "boolean",
      Integer => "number",
      Float => "number",
      String => "string",
      Array => "array",
      Hash => "object",
    }.freeze

    attr_reader :path, :key, :value, :type, :text, :template_name, :line_number
    attr_accessor :error

    def initialize(path:, key:, value:, type:, text:, template_name:, line_number:)
      @path = path
      @key = key
      @value = value
      @type = type
      @text = text
      @template_name = template_name
      @line_number = line_number
      @error = nil
    end

    # Whether the output genuinely produced a fragment, including one whose
    # value is +nil+ or an empty collection. Presence here means "the output
    # ran", never "the rendered text was non-empty".
    def produced?
      true
    end

    def to_h
      {
        "path" => path,
        "key" => key,
        "value" => value,
        "type" => type,
        "text" => text,
        "template_name" => template_name,
        "line_number" => line_number,
        "error" => error,
      }
    end

    def self.type_for(value)
      TYPES[value.class] || "string"
    end
  end

  # Raised when a caller asks for a fragment path that no output actually
  # produced during the render. This is intentionally distinct from a fragment
  # that produced +nil+ or an empty array.
  class FragmentNotFound < Error
    attr_reader :path

    def initialize(path)
      @path = path
      super("no fragment was produced for path #{path.inspect}")
    end
  end
end

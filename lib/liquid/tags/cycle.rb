# frozen_string_literal: true

module Liquid
  # @liquid_public_docs
  # @liquid_type tag
  # @liquid_category iteration
  # @liquid_name cycle
  # @liquid_summary
  #   Loops through a group of strings and outputs them one at a time for each iteration of a [`for` loop](/docs/api/liquid/tags/for).
  # @liquid_description
  #   The `cycle` tag must be used inside a `for` loop.
  #
  #   > Tip:
  #   > Use the `cycle` tag to output text in a predictable pattern. For example, to apply odd/even classes to rows in a table.
  # @liquid_syntax
  #   {% cycle [name:] string, string, ... [scope: expression] %}
  # @liquid_optional_param name: [string] The name of the cycle group.
  # @liquid_optional_param scope: [untyped] Resets the cycle for each distinct scope value.
  class Cycle < Tag
    SimpleSyntax = /\A#{QuotedFragment}+/o
    NamedSyntax  = /\A(#{QuotedFragment})\s*\:\s*(.*)/om
    ScopeSyntax  = /(?:,|\s)(?:scope|group_by|group|scoped)\s*:\s*(#{QuotedFragment})\s*,?\s*\z/om
    UNNAMED_CYCLE_PATTERN = /\w+:0x\h{8}/

    attr_reader :variables, :scope

    def initialize(tag_name, markup, options)
      super
      parse_with_selected_parser(markup)
    end

    def named?
      @is_named
    end

    def scoped?
      @has_scope
    end

    def render_to_output_buffer(context, output)
      cycles = cycle_register(context)

      key       = context.evaluate(@name)
      iteration = cycles[key].to_i

      val = context.evaluate(@variables[iteration])

      if val.is_a?(Array)
        val = val.join
      elsif !val.is_a?(String)
        val = val.to_s
      end

      output << val

      iteration += 1
      iteration = 0 if iteration >= @variables.size

      cycles[key] = iteration
      output
    end

    private

    def cycle_register(context)
      return context.registers[:cycle] ||= {} unless scoped?

      scoped_cycles = context.registers[:cycle_scoped] ||= {}
      scoped_cycles[scope_key(context)] ||= {}
    end

    def scope_key(context)
      value = context.evaluate(@scope)
      case value
      when String, Symbol, Numeric, NilClass, TrueClass, FalseClass
        value
      else
        value.object_id
      end
    end

    # cycle [name:] expression(, expression)*
    def strict2_parse(markup)
      markup, scope_markup = extract_scope_markup(markup)
      parse_strict_scope(scope_markup) if scope_markup

      p = @parse_context.new_parser(markup)

      @variables = []

      raise SyntaxError, options[:locale].t("errors.syntax.cycle") if p.look(:end_of_string)

      first_expression = safe_parse_expression(p)
      if p.look(:colon)
        # cycle name: expr1, expr2, ...
        @name = first_expression
        @is_named = true
        p.consume(:colon)
        # After the colon, parse the first variable (required for named cycles)
        @variables << maybe_dup_lookup(safe_parse_expression(p))
      else
        # cycle expr1, expr2, ...
        @variables << maybe_dup_lookup(first_expression)
      end

      # Parse remaining comma-separated expressions
      while p.consume?(:comma)
        break if p.look(:end_of_string)

        @variables << maybe_dup_lookup(safe_parse_expression(p))
      end

      p.consume(:end_of_string)

      unless @is_named
        @name = @variables.to_s
        @is_named = !@name.match?(UNNAMED_CYCLE_PATTERN)
      end
    end

    def strict_parse(markup)
      lax_parse(markup)
    end

    def lax_parse(markup)
      markup, scope_markup = extract_scope_markup(markup)
      parse_scope(scope_markup) if scope_markup

      case markup
      when NamedSyntax
        @variables = variables_from_string(Regexp.last_match(2))
        @name      = parse_expression(Regexp.last_match(1))
        @is_named = true
      when SimpleSyntax
        @variables = variables_from_string(markup)
        @name      = @variables.to_s
        @is_named = !@name.match?(UNNAMED_CYCLE_PATTERN)
      else
        raise SyntaxError, options[:locale].t("errors.syntax.cycle")
      end
    end

    def extract_scope_markup(markup)
      match = ScopeSyntax.match(markup)
      return [markup, nil] unless match

      [match.pre_match, match[1]]
    end

    def parse_strict_scope(markup)
      parser = @parse_context.new_parser(markup)
      @scope = safe_parse_expression(parser)
      parser.consume(:end_of_string)
      @has_scope = true
    end

    def parse_scope(markup)
      @scope = parse_expression(markup)
      @has_scope = true
    end

    def variables_from_string(markup)
      markup.split(',').collect do |var|
        var =~ /\s*(#{QuotedFragment})\s*/o
        next unless Regexp.last_match(1)

        var = parse_expression(Regexp.last_match(1))
        maybe_dup_lookup(var)
      end.compact
    end

    # For backwards compatibility, whenever a lookup is used in an unnamed cycle,
    # we make it so that the @variables.to_s produces different strings for cycles
    # called with the same arguments (since @variables.to_s is used as the cycle counter key)
    # This makes it so {% cycle a, b %} and {% cycle a, b %} have independent counters even if a and b share value.
    # This is not true for literal values, {% cycle "a", "b" %} and {% cycle "a", "b" %} share the same counter.
    # I was really scratching my head about this one, but migrating away from this would be more headache
    # than it's worth. So we're keeping this quirk for now.
    def maybe_dup_lookup(var)
      var.is_a?(VariableLookup) ? var.dup : var
    end

    class ParseTreeVisitor < Liquid::ParseTreeVisitor
      def children
        Array(@node.variables) + [@node.scope].compact
      end
    end
  end
end

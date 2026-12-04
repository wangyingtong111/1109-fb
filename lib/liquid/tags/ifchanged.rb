# frozen_string_literal: true

module Liquid
  class Ifchanged < Block
    attr_reader :group_name

    def initialize(tag_name, markup, options)
      super
      parse_with_selected_parser(markup)
    end

    def render_to_output_buffer(context, output)
      block_output = +''
      super(context, block_output)

      groups = Ifchanged.groups(context)
      key    = @group_name ? context.evaluate(@group_name) : nil

      if block_output != groups[key]
        groups[key] = block_output
        output << block_output
      end

      output
    end

    # Comparison state is kept in a hash of group => last delivered output,
    # so that explicitly grouped {% ifchanged %} tags compare independently
    # from each other within the same render. Tags without a group share the
    # default (nil) group, preserving the historic behaviour of compressing
    # consecutive identical output.
    def self.groups(context)
      groups = context.registers[:ifchanged]

      unless groups.is_a?(Hash)
        # A non-hash value comes from the historic behaviour of storing the
        # last rendered output directly in the register; treat it as the last
        # value of the default (ungrouped) comparison.
        groups = groups.nil? ? {} : { nil => groups }
        context.registers[:ifchanged] = groups
      end

      groups
    end

    private

    # ifchanged (expression)?
    def strict2_parse(markup)
      p = @parse_context.new_parser(markup)
      @group_name = safe_parse_expression(p) unless p.look(:end_of_string)
      p.consume(:end_of_string)
    end

    def strict_parse(markup)
      lax_parse(markup)
    end

    def lax_parse(markup)
      @group_name = parse_expression(markup) unless markup.strip.empty?
    end

    class ParseTreeVisitor < Liquid::ParseTreeVisitor
      def children
        [@node.group_name, *@node.nodelist].compact
      end
    end
  end
end

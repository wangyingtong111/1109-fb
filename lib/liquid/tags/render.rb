# frozen_string_literal: true

module Liquid
  # @liquid_public_docs
  # @liquid_type tag
  # @liquid_category theme
  # @liquid_name render
  # @liquid_summary
  #   Renders a [snippet](/themes/architecture/snippets) or [app block](/themes/architecture/sections/section-schema#render-app-blocks).
  # @liquid_description
  #   Inside snippets and app blocks, you can't directly access variables that are [created](/docs/api/liquid/tags/variable-tags) outside
  #   of the snippet or app block. However, you can [specify variables as parameters](/docs/api/liquid/tags/render#render-passing-variables-to-a-snippet)
  #   to pass outside variables to snippets.
  #
  #   While you can't directly access created variables, you can access global objects, as well as any objects that are
  #   directly accessible outside the snippet or app block. For example, a snippet or app block inside the [product template](/themes/architecture/templates/product)
  #   can access the [`product` object](/docs/api/liquid/objects/product), and a snippet or app block inside a [section](/themes/architecture/sections)
  #   can access the [`section` object](/docs/api/liquid/objects/section).
  #
  #   Outside a snippet or app block, you can't access variables created inside the snippet or app block.
  #
  #   > Note:
  #   > When you render a snippet using the `render` tag, you can't use the [`include` tag](/docs/api/liquid/tags/include)
  #   > inside the snippet.
  # @liquid_syntax
  #   {% render 'filename' %}
  # @liquid_syntax_keyword filename The name of the snippet to render, without the `.liquid` extension.
  class Render < Tag
    FOR = 'for'
    # Keywords that opt the rendered partial into inheriting the enclosing
    # (read-only) `forloop` position chain. Both the bare keyword form and the
    # keyword argument form (e.g. `inherit_forloop: true`) are accepted.
    INHERIT_KEYWORDS = ['inherit_forloop', 'inherit'].freeze
    SYNTAX = /(#{QuotedString}+)(\s+(with|#{FOR})\s+(#{QuotedFragment}+))?(\s+(?:as)\s+(#{VariableSegment}+))?/o

    disable_tags "include"

    attr_reader :template_name_expr, :variable_name_expr, :attributes, :alias_name, :inherit_forloop_expr

    def initialize(tag_name, markup, options)
      super
      parse_with_selected_parser(markup)
    end

    def for_loop?
      @is_for_loop
    end

    def inherit_forloop?
      !@inherit_forloop_expr.nil?
    end

    def render_to_output_buffer(context, output)
      render_tag(context, output)
    end

    def render_tag(context, output)
      # The expression should be a String literal, which parses to a String object
      template_name = @template_name_expr
      raise ::ArgumentError unless template_name.is_a?(String)

      partial = PartialCache.load(
        template_name,
        context: context,
        parse_context: parse_context,
      )

      context_variable_name = @alias_name || template_name.split('/').last

      parent_forloop = inherit_parent_forloop?(context) ? enclosing_forloop(context) : nil
      last_inner_context = nil

      render_partial_func = ->(var, forloop) {
        # `parent_forloop` is nil unless inheritance is enabled AND an enclosing
        # loop exists, so its presence alone signals an inherited position chain.
        inherited_forloop           = forloop || parent_forloop
        inner_context               = context.new_isolated_subcontext(parent_forloop: inherited_forloop)
        inner_context.template_name = partial.name
        inner_context.partial       = true
        inner_context['forloop']    = inherited_forloop unless inherited_forloop.nil?

        @attributes.each do |key, value|
          inner_context[key] = context.evaluate(value)
        end
        inner_context[context_variable_name] = var unless var.nil?
        partial.render_to_output_buffer(inner_context, output)
        last_inner_context = inner_context
        forloop&.send(:increment!)
      }

      variable = @variable_name_expr ? context.evaluate(@variable_name_expr) : nil
      if @is_for_loop && variable.respond_to?(:each) && variable.respond_to?(:count)
        forloop = Liquid::ForloopDrop.new(template_name, variable.count, parent_forloop)
        variable.each do |var|
          render_partial_func.call(var, forloop)

          # A `break` raised inside the rendered partial targets this isolated
          # render loop. It is consumed here so it can never advance or interrupt
          # any enclosing parent/grandparent loop.
          if last_inner_context&.interrupt? &&
             last_inner_context.pop_interrupt.is_a?(BreakInterrupt)
            break
          end
        end
      else
        render_partial_func.call(variable, nil)
      end

      output
    end

    private

    # Resolves the read-only position object of the enclosing loop. A native
    # `for` exposes it through its scope, while a nested `render` loop carries it
    # across the isolated subcontext boundary. The explicitly carried value takes
    # precedence because scope lookups cannot cross the isolated subcontext
    # boundary and would otherwise resolve to an unrelated outer loop.
    def enclosing_forloop(context)
      context.parent_forloop || context['forloop']
    end

    def inherit_parent_forloop?(context)
      return false if @inherit_forloop_expr.nil?

      value = context.evaluate(@inherit_forloop_expr)
      !!value
    end

    # render (string) (with|for expression)? (as id)? (key: value)*
    def strict2_parse(markup)
      p = @parse_context.new_parser(markup)

      @template_name_expr = parse_expression(strict2_template_name(p), safe: true)
      with_or_for         = p.id?("for") || p.id?("with")
      @variable_name_expr = safe_parse_expression(p) if with_or_for
      @alias_name         = p.consume(:id) if p.id?("as")
      @is_for_loop        = (with_or_for == FOR)

      p.consume?(:comma)

      @attributes = {}
      @inherit_forloop_expr = nil
      while p.look(:id)
        key = p.consume
        if INHERIT_KEYWORDS.include?(key)
          p.consume?(:comma)
          if p.consume?(:colon)
            @inherit_forloop_expr = safe_parse_expression(p)
          else
            @inherit_forloop_expr = true
          end
        else
          p.consume(:colon)
          @attributes[key] = safe_parse_expression(p)
        end
        p.consume?(:comma)
      end

      p.consume(:end_of_string)
    end

    def strict2_template_name(p)
      p.consume(:string)
    end

    def strict_parse(markup)
      lax_parse(markup)
    end

    def lax_parse(markup)
      inherit_keyword_pattern = /\b(?:#{INHERIT_KEYWORDS.join('|')})\b/o

      # Validate the core render syntax while tolerating the optional bare
      # inheritance keyword by treating it like an ordinary attribute token.
      syntax_markup = markup.gsub(inherit_keyword_pattern, 'inherit_forloop: true')

      raise SyntaxError, options[:locale].t("errors.syntax.render") unless syntax_markup =~ SYNTAX

      template_name = Regexp.last_match(1)
      with_or_for = Regexp.last_match(3)
      variable_name = Regexp.last_match(4)

      @alias_name = Regexp.last_match(6)
      @variable_name_expr = variable_name ? parse_expression(variable_name) : nil
      @template_name_expr = parse_expression(template_name)
      @is_for_loop = (with_or_for == FOR)

      @attributes = {}
      @inherit_forloop_expr = nil

      # A bare inheritance keyword (no colon) opts into inheritance with a
      # truthy value. Strip these before attribute scanning so they are not also
      # treated as key/value pairs.
      bare_inherit = markup.match?(/\b(?:#{INHERIT_KEYWORDS.join('|')})\b(?!\s*:)/o)
      attribute_markup = markup.gsub(/\b(?:#{INHERIT_KEYWORDS.join('|')})\b(?!\s*:)/o, '')
      @inherit_forloop_expr = true if bare_inherit

      attribute_markup.scan(TagAttributes) do |key, value|
        if INHERIT_KEYWORDS.include?(key)
          @inherit_forloop_expr = parse_expression(value)
        else
          @attributes[key] = parse_expression(value)
        end
      end
    end

    class ParseTreeVisitor < Liquid::ParseTreeVisitor
      def children
        [
          @node.template_name_expr,
          @node.variable_name_expr,
        ] + @node.attributes.values
      end
    end
  end
end

# frozen_string_literal: true

module Liquid
  # Performs a parse-only, non-executing validation of a template and every
  # template it references through tags such as +{% render %}+ and
  # +{% include %}+.
  #
  # Unlike rendering, a ParseChecker never executes a template. It compiles
  # each referenced file independently so that a broken attachment can never be
  # executed in order to surface a problem in another one, and it keeps going
  # until every independently checkable location has been examined.
  #
  # Each check runs against a fresh instance, so findings and cached parses
  # from one main template never leak into the next one.
  class ParseChecker
    # A single independently checkable problem.
    #
    # +error+ is the Liquid::Error raised while parsing. +reference+ points at
    # the place in the immediate parent that pulls the offending template in,
    # while +reference_chain+ describes every hop from the main template.
    class Finding
      attr_reader :error, :reference, :reference_chain

      def initialize(error, reference_chain)
        @error = error
        @reference_chain = reference_chain.dup
        @reference = @reference_chain.last
      end

      def template_name
        @error.template_name
      end

      def line_number
        @error.line_number
      end

      def message
        @error.message
      end
    end

    # One hop in a reference chain: a +{% render %}/+{% include %}+ usage.
    class Reference
      attr_reader :template_name, :line_number

      def initialize(template_name, line_number)
        @template_name = template_name
        @line_number = line_number
      end
    end

    attr_reader :findings

    def initialize(
      file_system: nil,
      template_factory: nil,
      environment: Environment.default,
      error_mode: :strict,
      locale: nil
    )
      @environment = environment
      @file_system = file_system || environment.file_system
      @template_factory = template_factory || TemplateFactory.new
      @error_mode = error_mode
      @locale = locale
      @findings = []
      @parse_cache = {}
    end

    # Validates +source+ as a main template and walks every template it
    # references. Returns self so callers can inspect {#findings} or
    # {#ok?}. No rendering is performed.
    def check(source, name: nil)
      template, error = parse_source(source, name)
      if error
        @findings << Finding.new(error, [])
      else
        walk(template, [])
      end
      self
    end

    def ok?
      @findings.empty?
    end

    private

    def parse_options
      options = { line_numbers: true, error_mode: @error_mode, environment: @environment }
      options[:locale] = @locale if @locale
      options
    end

    # Returns [template, error]. A given file is read and parsed at most once
    # per check, even when it is referenced from several locations.
    def parse_source(source, name)
      template = new_template(name)
      begin
        template.parse(source, parse_options)
        [template, nil]
      rescue Liquid::Error => e
        e.template_name ||= name
        [nil, e]
      end
    end

    def new_template(name)
      template = @template_factory.for(name)
      template.name = name if name && template.name.nil?
      template
    end

    def load_partial(template_name)
      return @parse_cache[template_name] if @parse_cache.key?(template_name)

      begin
        source = @file_system.read_template_file(template_name)
      rescue Liquid::Error => e
        e.template_name ||= template_name
        # A reference/configuration problem has no fragment line of its own;
        # its declaration location is carried by the reference chain.
        result = [:reference_error, e]
        @parse_cache[template_name] = result
        return result
      end

      template = new_template(template_name)
      begin
        template.parse(source, parse_options)
        result = [:ok, template]
      rescue Liquid::Error => e
        e.template_name ||= template_name
        result = [:error, e]
      end

      @parse_cache[template_name] = result
    end

    def walk(template, chain)
      each_reference(template) do |reference|
        next if chain_cycle?(reference, chain)

        status, payload = load_partial(reference.template_name)
        next_chain = chain + [reference]

        case status
        when :error
          payload.line_number ||= reference.line_number
          @findings << Finding.new(payload, next_chain)
        when :reference_error
          @findings << Finding.new(payload, next_chain)
        when :ok
          walk(payload, next_chain)
        end
      end
    end

    def chain_cycle?(reference, chain)
      names = chain.map(&:template_name)
      names.include?(reference.template_name)
    end

    def each_reference(template)
      visit_nodelist(template.root.nodelist) do |reference|
        yield reference
      end
    end

    def visit_nodelist(nodelist)
      nodelist.each do |node|
        if reference?(node)
          yield Reference.new(node.template_name_expr, node.line_number)
        end

        if node.respond_to?(:nodelist)
          visit_nodelist(Array(node.nodelist)) { |reference| yield reference }
        end
      end
    end

    def reference?(node)
      node.is_a?(Tag) &&
        node.respond_to?(:template_name_expr) &&
        node.template_name_expr.is_a?(String)
    end
  end
end

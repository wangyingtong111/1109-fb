# frozen_string_literal: true

module Liquid
  # RunReceipt is an opt-in record of what actually happened during a single
  # template render. It is meant for tooling (template workbenches, editors)
  # that need to explain a render after the fact: which filters ran, with
  # which real input values and arguments, which step failed and stopped the
  # rest of a filter chain, and which registered filters never ran at all.
  #
  # The receipt is recorded while the template renders; reading it never
  # re-renders the template or re-invokes any filter, so filters with side
  # effects (counters, external calls) are not disturbed by inspecting the
  # receipt, and registered filter implementations do not need to be changed.
  #
  # To request a receipt, pass <tt>receipt: true</tt> to
  # <tt>Liquid::Template#render</tt>:
  #
  #   template = Liquid::Template.parse("{{ post.title | upcase }}")
  #   output   = template.render({ 'post' => post }, receipt: true)
  #   receipt  = template.receipt
  #
  #   receipt.invocations.first.filter_name # => "upcase"
  #   receipt.invocations.first.input       # => the real value of post.title
  #   receipt.unused_filters                # => registered filters that never ran
  #
  # Rendering without the option performs no recording at all, and
  # <tt>Template#receipt</tt> returns the same receipt object on every call
  # until the next render replaces it.
  class RunReceipt
    # A single filter invocation recorded during the render.
    class Invocation
      attr_reader :filter_name, :input, :arguments, :template_name, :line_number
      attr_accessor :output, :error

      def initialize(filter_name:, input:, arguments:, template_name:, line_number:)
        @filter_name   = filter_name
        @input         = input
        @arguments     = arguments
        @template_name = template_name
        @line_number   = line_number
        @output        = nil
        @error         = nil
      end

      def failed?
        !@error.nil?
      end

      def executed?
        @error.nil?
      end
    end

    # An error that was handled while the receipt was active. Carries the
    # actual source path (template name) of the template being rendered when
    # the error happened, including subtemplates rendered through
    # {% include %} / {% render %}, and the value involved when the error
    # came from a filter invocation.
    class ErrorRecord
      attr_reader :error, :template_name, :line_number, :value

      def initialize(error:, template_name:, line_number:, value:)
        @error         = error
        @template_name = template_name
        @line_number   = line_number
        @value         = value
      end
    end

    # The record of a single {{ ... }} variable and its filter chain.
    class VariableTrace
      # One planned filter step of the chain. A step is +executed+ when its
      # filter actually ran, +failed+ when the filter raised, and +skipped+
      # when a previous step failed and the chain stopped before reaching it.
      class Step
        attr_reader :filter_name, :invocation

        def initialize(filter_name, invocation)
          @filter_name = filter_name
          @invocation  = invocation
        end

        def status
          return :skipped if @invocation.nil?

          @invocation.failed? ? :failed : :executed
        end

        def executed?
          status == :executed
        end

        def failed?
          status == :failed
        end

        def skipped?
          status == :skipped
        end
      end

      attr_reader :markup, :template_name, :line_number, :invocations
      attr_accessor :output, :error

      def initialize(markup:, filter_names:, template_name:, line_number:)
        @markup        = markup
        @filter_names  = filter_names
        @template_name = template_name
        @line_number   = line_number
        @invocations   = []
        @output        = nil
        @error         = nil
      end

      def steps
        @filter_names.each_with_index.map do |name, index|
          Step.new(name, @invocations[index])
        end
      end

      def failed?
        !@error.nil?
      end
    end

    attr_reader :context, :invocations, :variables, :errors

    def initialize(context)
      @context          = context
      @invocations      = []
      @variables        = []
      @errors           = []
      @current_variable = nil
    end

    # Names of every filter that ran at least once, in first-use order.
    def invoked_filters
      @invocations.map(&:filter_name).uniq
    end

    def invoked?(filter_name)
      invoked_filters.include?(filter_name.to_s)
    end

    # How many times a filter actually ran during this render.
    def call_count(filter_name)
      name = filter_name.to_s
      @invocations.count { |invocation| invocation.filter_name == name }
    end

    # Names of all filters registered on the render context (environment
    # filters plus any filters added for this render).
    def registered_filters
      @context.strainer.class.filter_method_names
    end

    # Registered filters that never ran during this render.
    def unused_filters
      registered_filters - invoked_filters
    end

    def failed?
      !@errors.empty?
    end

    # @api private
    def trace_variable(variable, context)
      trace = VariableTrace.new(
        markup: variable.raw,
        filter_names: variable.filters.map(&:first),
        template_name: context.template_name,
        line_number: variable.line_number,
      )
      @variables << trace

      previous_variable = @current_variable
      @current_variable = trace
      begin
        trace.output = yield
      rescue => exc
        trace.error = exc
        raise
      ensure
        @current_variable = previous_variable
      end
    end

    # @api private
    def record_invoke(context, method, args)
      invocation = Invocation.new(
        filter_name: method.to_s,
        input: args.first,
        arguments: args[1..] || [],
        template_name: context.template_name,
        line_number: @current_variable&.line_number,
      )
      @invocations << invocation
      @current_variable&.invocations&.push(invocation)

      begin
        invocation.output = yield
      rescue => exc
        invocation.error = exc
        record_error(exc, context, value: invocation.input, line_number: invocation.line_number)
        raise
      end
    end

    # @api private
    def record_error(error, context, value: nil, line_number: nil)
      return if @errors.any? { |record| record.error.equal?(error) }

      @errors << ErrorRecord.new(
        error: error,
        template_name: context.template_name,
        line_number: line_number,
        value: value,
      )
    end
  end

  # @api private
  module RunReceiptVariableHook
    def render(context)
      if (receipt = context.receipt)
        receipt.trace_variable(self, context) { super }
      else
        super
      end
    end
  end
  Variable.prepend(RunReceiptVariableHook)

  # @api private
  module RunReceiptContextHook
    attr_accessor :receipt

    def invoke(method, *args)
      if (receipt = self.receipt)
        receipt.record_invoke(self, method, args) { super }
      else
        super
      end
    end

    def handle_error(error, line_number = nil)
      receipt&.record_error(error, self, line_number: line_number)
      super
    end

    def new_isolated_subcontext
      subcontext = super
      subcontext.receipt = receipt
      subcontext
    end
  end
  Context.prepend(RunReceiptContextHook)
end

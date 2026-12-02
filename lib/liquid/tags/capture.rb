# frozen_string_literal: true

module Liquid
  # @liquid_public_docs
  # @liquid_type tag
  # @liquid_category variable
  # @liquid_name capture
  # @liquid_summary
  #   Creates a new variable with a string value.
  # @liquid_description
  #   You can create complex strings with Liquid logic and variables.
  #
  #   > Caution:
  #   > Predefined Liquid objects can be overridden by variables with the same name.
  #   > To make sure that you can access all Liquid objects, make sure that your variable name doesn't match a predefined object's name.
  #
  #   == Flow-safe captures
  #
  #   By default a capture publishes whatever its body produced, even when the
  #   body is stopped early by a `{% break %}`/`{% continue %}` interrupt or one
  #   of its nodes registers a render error. The partial buffer is then stored in
  #   the target variable, which can leave a half-written sentence in the output.
  #
  #   A host application can opt in to the business "capture success" convention
  #   without changing templates that rely on the legacy capture output:
  #
  #   * Tag level: mark the capture as flow-safe with the `safe` selector, for
  #     example `{% capture memo safe %}...{% endcapture %}`. The `flow_safe`,
  #     `flow-safe`, `transactional` and `atomic` selectors are aliases.
  #   * Render level: pass `registers: { flow_safe_capture: true }` (or
  #     `capture_mode: :safe`) to `Template#render`; every capture in that render
  #     uses the safe convention.
  #
  #   In safe mode the body is rendered into a private buffer and the target
  #   variable is replaced only when the whole fragment reaches its completion
  #   boundary (no early interrupt and no newly registered render error). An
  #   empty but complete fragment is still published, so an empty string is a
  #   confirmed value rather than a failure signal. On an unfinished capture the
  #   previous value of the target variable is kept and a {CaptureReport} is
  #   recorded in the `:capture_reports` register, alongside a `:capture_status`
  #   hash keyed by variable name. The report keeps both the newly generated
  #   candidate text and the previous business value so the outer layer can
  #   compare them and decide how to take over or roll back.
  # @liquid_syntax
  #   {% capture variable %}
  #     value
  #   {% endcapture %}
  # @liquid_syntax_keyword variable The name of the variable being created.
  # @liquid_syntax_keyword value The value you want to assign to the variable.
  class Capture < Block
    include ParserSwitching

    Syntax = /(#{VariableSignature}+)/o

    MarkupWithSafety = /\A\s*(?<name>[A-Za-z_][\w-]*)(?:\s+(?<modifier>[A-Za-z_][\w-]*))?\s*\z/o

    SAFE_MODIFIER_WORDS   = %w[safe flow_safe transactional atomic].freeze
    LEGACY_MODIFIER_WORDS = %w[legacy default classic unsafe].freeze
    SAFE_POLICY_MODES     = %i[safe flow_safe transactional atomic].freeze

    REPORT_REGISTER = :capture_reports
    STATUS_REGISTER = :capture_status

    attr_reader :to, :safety

    def initialize(tag_name, markup, options)
      @safety = nil
      super
      parse_with_selected_parser(markup)
    end

    def lax_parse(markup)
      if (match = markup.match(MarkupWithSafety))
        @to     = match[:name]
        @safety = modifier_mode(match[:modifier])
      elsif markup =~ Syntax
        @to     = Regexp.last_match(1)
        @safety = nil
      else
        raise SyntaxError, options[:locale].t("errors.syntax.capture")
      end
    end

    def strict_parse(markup)
      lax_parse(markup)
    end

    def strict2_parse(markup)
      parser = @parse_context.new_parser(markup.strip)
      @to = parser.consume(:id)
      @safety = nil
      if (modifier = parser.consume?(:id))
        @safety = modifier_mode(modifier)
        raise SyntaxError, options[:locale].t("errors.syntax.capture") unless @safety
      end
      parser.consume(:end_of_string)
    end

    def render_to_output_buffer(context, output)
      if flow_safe?(context)
        render_flow_safe(context)
      else
        context.resource_limits.with_capture do
          capture_output = render(context)
          context.scopes.last[@to] = capture_output
        end
      end
      output
    end

    def blank?
      true
    end

    private

    def modifier_mode(word)
      return nil if word.nil?

      normalized = word.tr("-", "_").downcase
      return :safe if SAFE_MODIFIER_WORDS.include?(normalized)
      return :legacy if LEGACY_MODIFIER_WORDS.include?(normalized)
      nil
    end

    # The tag selector wins over the host policy; the `legacy` selector opts a
    # single tag out of a render-wide safe convention.
    def flow_safe?(context)
      return false if @safety == :legacy
      return true if @safety == :safe

      static = context.registers.static
      return true if static[:flow_safe_capture] == true || static[:capture_safe] == true

      mode = static[:capture_mode] || static[:capture_safety]
      mode = mode.tr("-", "_").downcase.to_sym if mode.is_a?(String)
      SAFE_POLICY_MODES.include?(mode)
    end

    # Renders the body into an independent buffer and publishes it only at the
    # real completion boundary. Resource limits and error accounting go through
    # the same `with_capture` path as the legacy capture.
    def render_flow_safe(context)
      context.resource_limits.with_capture do
        candidate      = +""
        errors_before  = context.errors.length
        previous_value = lookup_previous_value(context)

        @body.render_to_output_buffer(context, candidate)

        new_errors         = context.errors[errors_before..] || []
        pending_interrupts = drain_interrupts(context)
        interrupted        = !pending_interrupts.empty?
        had_error          = !new_errors.empty?
        completed          = !interrupted && !had_error

        published = false
        if completed
          context.scopes.last[@to] = candidate
          published = true
        else
          # Leave the interrupt visible to the enclosing control-flow tag (for
          # example the `for` loop outside the capture), matching legacy flow.
          restore_interrupts(context, pending_interrupts)
        end

        reason = completion_reason(interrupted, had_error)
        report = CaptureReport.new(
          name: @to,
          status: completed ? CaptureReport::COMPLETED : CaptureReport::FAILED,
          reason: reason,
          content: candidate,
          previous: previous_value,
          errors: new_errors,
          interrupts: pending_interrupts,
          published: published,
        )
        record_report(context, report)
      end
    end

    def completion_reason(interrupted, had_error)
      if interrupted && had_error
        :interrupted_with_error
      elsif interrupted
        :interrupted
      elsif had_error
        :error
      else
        :completed
      end
    end

    def drain_interrupts(context)
      interrupts = []
      interrupts << context.pop_interrupt while context.interrupt?
      interrupts
    end

    def restore_interrupts(context, interrupts)
      interrupts.reverse_each { |interrupt| context.push_interrupt(interrupt) }
    end

    # Mirrors variable resolution precedence (local scopes first, then the
    # environments) without evaluating the name as a Liquid expression, so a
    # missing target or strict-variable mode cannot raise while reporting.
    def lookup_previous_value(context)
      context.scopes.each do |scope|
        return scope[@to] if scope.is_a?(Hash) && scope.key?(@to)
      end

      [context.environments, context.static_environments].each do |environments|
        environments.each do |environment|
          return environment[@to] if environment.is_a?(Hash) && environment.key?(@to)
        end
      end

      nil
    end

    def record_report(context, report)
      static = context.registers.static

      reports = static[REPORT_REGISTER]
      unless reports.is_a?(Array)
        reports = []
        static[REPORT_REGISTER] = reports
      end
      reports << report

      statuses = static[STATUS_REGISTER]
      unless statuses.is_a?(Hash)
        statuses = {}
        static[STATUS_REGISTER] = statuses
      end
      statuses[@to] = report.status
    end
  end

  # Outcome of a flow-safe {Capture} round.
  #
  # `completed?` reflects the declared business success convention: the whole
  # captured fragment finished without an early interrupt or a registered
  # render error. It is deliberately independent of whether `content` is empty,
  # so a complete empty capture is published as an empty string. On failure the
  # candidate text is retained here alongside `previous`, letting the outer
  # layer compare the new generation with the confirmed business record and
  # decide whether to take over or roll back.
  class CaptureReport
    COMPLETED = :completed
    FAILED    = :failed

    attr_reader :name, :status, :reason, :content, :previous, :errors, :interrupts

    def initialize(name:, status:, reason:, content:, previous:, errors:, interrupts:, published:)
      @name       = name
      @status     = status
      @reason     = reason
      @content    = content
      @previous   = previous
      @errors     = errors
      @interrupts = interrupts
      @published  = published
    end

    def completed?
      @status == COMPLETED
    end

    def failed?
      !completed?
    end

    def published?
      @published
    end

    def interrupted?
      @reason == :interrupted || @reason == :interrupted_with_error
    end

    def error?
      !@errors.empty?
    end
  end
end

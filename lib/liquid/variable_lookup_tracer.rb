# frozen_string_literal: true

require 'liquid/variable_lookup_tracer/hooks'

module Liquid
  # A VariableLookupTracer records the variable lookups a render actually
  # performs and, independently, lists the variable references that exist
  # statically in a template's parse tree.
  #
  # The two views are intentionally separate:
  #
  # * {.static_candidates} is computed from the parse tree without rendering, so
  #    it reports every branch even when only one of them runs. It is not proof
  #    that a lookup was observed at run time.
  # * {#events} is populated while rendering and only contains lookups that were
  #    really evaluated, along with where each one resolved.
  #
  # Require the file and pass an instance to render to enable recording. When no
  # tracer is attached, rendering behaves exactly as before.
  #
  #   require 'liquid/variable_lookup_tracer'
  #
  #   tracer = Liquid::VariableLookupTracer.new
  #   template.render(assigns, variable_lookup_tracer: tracer)
  #   tracer.events # actual lookups performed during this render
  #
  class VariableLookupTracer
    # A single variable resolution observed while rendering.
    #
    # A lookup of `docs[chosen]` walks two segments, producing two steps: the
    # base variable `docs` and the key that `chosen` resolved to at run time.
    # Each step knows whether the key existed and the value it produced.
    class Event
      attr_reader :steps, :template_name

      def initialize(_variable_lookup, context)
        @template_name = context.template_name
        @steps = []
      end

      # Full path walked by this lookup, e.g. ["docs", "B"] or ["docs", "B",
      # "title"]. A dynamic segment reports the key it actually resolved to.
      def path
        steps.map(&:key)
      end

      alias_method :segments, :path

      # The first segment that could not be resolved, or nil when every
      # segment resolved (including segments explicitly set to nil).
      def missing_step
        steps.find { |step| !step.found? }
      end

      def missing?
        !missing_step.nil?
      end

      # Records one segment of the lookup.
      def record_step(key, kind, found, value)
        @steps << Step.new(key: key, kind: kind, found: found, value: value)
      end

      # One resolution within an {Event}.
      class Step
        attr_reader :key, :kind, :value

        def initialize(key:, kind:, found:, value:)
          @key = key
          @kind = kind
          @found = found
          @value = value
        end

        # A key explicitly present with a nil value is still considered found.
        # Only an absent key is reported as missing.
        def found?
          @found
        end

        def dynamic?
          kind == :dynamic
        end

        def command?
          kind == :command
        end

        def explicit_nil?
          found? && value.nil?
        end
      end
    end

    # A variable reference discovered statically in the parse tree. It is never
    # evaluated, so dynamic segments remain placeholders and both sides of a
    # conditional are reported.
    class StaticCandidate
      # Placeholder for a segment whose key is computed from another
      # expression, e.g. `docs[chosen]`.
      DYNAMIC = :'*dynamic*'

      attr_reader :path

      def initialize(path)
        @path = path
      end

      def to_a
        @path
      end

      def ==(other)
        other.is_a?(StaticCandidate) && other.path == @path
      end
      alias_method :eql?, :==

      def hash
        @path.hash
      end
    end

    attr_reader :events

    def initialize
      @events = []
    end

    # Called by the rendering hook when a variable lookup begins.
    def start_lookup(variable_lookup, context)
      Event.new(variable_lookup, context).tap { |event| @events << event }
    end

    # Records a base variable resolution (the first segment of a lookup).
    def record_base(event, key, found, value)
      event.record_step(key, :static, found, value)
    end

    # Records a hash/array key resolution.
    def record_key(event, key, found, value, dynamic:)
      event.record_step(key, dynamic ? :dynamic : :static, found, value)
    end

    # Records a command method such as `size`, `first` or `last`.
    def record_command(event, key, value)
      event.record_step(key, :command, true, value)
    end

    # Lookups that hit a missing key. Useful for surfacing unresolved paths
    # while leaving normal (non-strict) output untouched.
    def missing_events
      events.select(&:missing?)
    end

    # Static variable references in a parsed template. Both branches of a
    # conditional are included and no rendering or variable evaluation happens.
    #
    # @param template [Liquid::Template] a parsed template
    # @return [Array<StaticCandidate>] distinct references, in encounter order
    def self.static_candidates(template)
      StaticAnalyzer.new(template).candidates
    end

    def static_candidates(template)
      VariableLookupTracer.static_candidates(template)
    end

    # Walks the parse tree collecting {StaticCandidate}s without evaluating it.
    class StaticAnalyzer
      attr_reader :candidates

      def initialize(template)
        @seen = {}
        @candidates = []

        visitor = ParseTreeVisitor.for(template.root)
        visitor.add_callback_for(VariableLookup) { |node| collect(node) }
        visitor.visit
      end

      private

      def collect(node)
        path = [segment(node.name, dynamic: dynamic_name?(node.name))]
        node.lookups.each do |lookup|
          path << if dynamic_lookup?(lookup)
            StaticCandidate::DYNAMIC
          else
            lookup
          end
        end
        return if @seen.key?(path)

        @seen[path] = true
        @candidates << StaticCandidate.new(path)
      end

      def dynamic_name?(name)
        dynamic_lookup?(name)
      end

      def segment(name, dynamic:)
        dynamic ? StaticCandidate::DYNAMIC : name
      end

      def dynamic_lookup?(part)
        part.is_a?(VariableLookup) || part.is_a?(RangeLookup)
      end
    end
  end
end

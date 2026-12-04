# frozen_string_literal: true

module Liquid
  # Collects structured {Fragment} records while a template renders.
  #
  # The collector is stored in the render registers and is therefore shared by
  # every context (including the isolated contexts created by the `render`
  # tag), so a single render produces one ordered collection of fragments.
  #
  # Normal `Template#render` never installs a collector, so the plain text
  # rendering path is unchanged. Fragment capture is opt-in via
  # {Template#render_fragments}.
  class FragmentCollector
    REGISTER_KEY = :fragment_collector

    attr_reader :fragments

    def initialize
      @fragments = []
      # Stack of path prefixes for nested partials. The root template uses "".
      @scopes = [nil]
      # Number of times a fully-qualified path has been seen, so repeated
      # outputs (loops, two renders of the same snippet) get unique paths.
      @occurrences = Hash.new(0)
      # Depth of `{% capture %}` blocks. Outputs inside them build internal
      # strings but are not themselves delivered fragments.
      @capture_depth = 0
    end

    # Runs while a `render`/`include` partial is on the stack so that the
    # partial's outputs get namespaced under a stable, unique subtemplate path.
    def with_partial(template_name)
      base = template_name.to_s.tr('/', '.')
      index = @occurrences[["partial", base].join(':')]
      @occurrences[["partial", base].join(':')] += 1
      prefix = index.zero? ? base : "#{base}##{index}"
      @scopes.push(prefix)
      begin
        yield
      ensure
        @scopes.pop
      end
    end

    # Pauses fragment delivery while a `{% capture %}` block builds its string.
    # The captured outputs remain available to the enclosing render as text,
    # but the internal intermediate outputs are not recorded as delivered.
    def with_capture
      @capture_depth += 1
      begin
        yield
      ensure
        @capture_depth -= 1
      end
    end

    # Called by {Variable#render_to_output_buffer} for every real output.
    #
    # Returns the recorded fragment (or nil while capturing) so the caller can
    # attach an error if the output raises while resolving its value.
    def record(variable, context, value, text)
      return nil if @capture_depth.positive?

      key = variable.fragment_key
      path = unique_path(scope_path, key)
      fragment = Fragment.new(
        path: path,
        key: key,
        value: value,
        type: Fragment.type_for(value),
        text: text,
        template_name: context.template_name,
        line_number: variable.line_number,
      )
      @fragments << fragment
      fragment
    end

    # Records a fragment whose value could not be resolved. The error is still
    # re-raised by the rendering layer so the ordinary error flow (and the
    # plain text output) is unaffected, but the structured result keeps a
    # fragment whose +error+ and +path+ tie it back to the failed output.
    def record_error(variable, context, error)
      return nil if @capture_depth.positive?

      key = variable.fragment_key
      path = unique_path(scope_path, key)
      fragment = Fragment.new(
        path: path,
        key: key,
        value: nil,
        type: "error",
        text: +'',
        template_name: context.template_name,
        line_number: variable.line_number,
      )
      fragment.error = error
      @fragments << fragment
      fragment
    end

    # Ordered list of every produced fragment path.
    def paths
      @fragments.map(&:path)
    end

    def find(path)
      @fragments.find { |fragment| fragment.path == path }
    end

    def fetch(path)
      find(path) || raise(FragmentNotFound.new(path))
    end

    # Backing fragment for a path, or nil when nothing was produced. Never
    # conflates a missing output with one that rendered an empty value.
    def produced?(path)
      !find(path).nil?
    end

    private

    def scope_path
      @scopes.compact.last
    end

    def unique_path(scope, key)
      base = [scope, key].compact.reject(&:empty?).join('.')
      seen = @occurrences[base]
      @occurrences[base] += 1
      seen.zero? ? base : "#{base}##{seen}"
    end
  end
end

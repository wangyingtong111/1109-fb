# frozen_string_literal: true

module Liquid
  # Return value of {Template#render_fragments}.
  #
  # It carries the exact same +output+ string that an ordinary
  # {Template#render} would have produced, alongside the ordered structured
  # {Fragment} records captured during that render. Text compatibility is
  # therefore preserved while structured data stays available to the caller.
  class FragmentRenderResult
    attr_reader :output, :fragments, :errors

    def initialize(output:, collector:, errors:)
      @output = output
      @fragments = collector.fragments
      @errors = errors
    end

    # The rendered text. Implicit conversion keeps the result usable wherever
    # a plain render string was expected.
    def to_s
      @output
    end

    def to_str
      @output
    end

    # Every produced fragment path, in render order.
    def paths
      @fragments.map(&:path)
    end

    # Structured value delivered by the output at +path+.
    #
    # Raises {FragmentNotFound} when no output produced that path, so an empty
    # array or +nil+ (both valid delivered values) are never confused with an
    # output that never ran.
    def value(path)
      fetch(path).value
    end

    def fragment(path)
      @fragments.find { |candidate| candidate.path == path }
    end

    def fetch(path)
      fragment(path) || raise(FragmentNotFound.new(path))
    end

    def produced?(path)
      !fragment(path).nil?
    end

    def to_h
      {
        "output" => output,
        "fragments" => @fragments.map(&:to_h),
        "errors" => errors,
      }
    end
  end
end

# -*- coding: utf-8 -*-
require "minitest/autorun"
require "execjs"

class SourceLocationTest < Minitest::Test
  BASE_SOURCE = "\nfunction fixed(){\n throw new Error('base error');\n}\n".freeze
  SCRATCH_SOURCE = "throw new Error('input error');".freeze
  WIDE_SOURCE = "const label = \"\u00E9\u{1F642}\"; throw new Error(\"wide\");".freeze
  EVAL_SOURCE = "(function(){ throw new Error('eval input'); })()".freeze
  WRAPPER_PREFIX = "(function(program, execJS) { execJS(program) })(function() { "
  WRAPPER_SUFFIX = "\n}, function(program) { result = program(); });\n"

  class ScriptedRuntime < ExecJS::ExternalRuntime
    attr_reader :last_path
    attr_accessor :mode

    def initialize
      super(name: "scripted-node", command: "ruby")
      @mode = :ok
      @last_path = nil
    end

    def compile_source(source)
      "#{WRAPPER_PREFIX}#{source}#{WRAPPER_SUFFIX}"
    end

    def exec_runtime(path)
      @last_path = path
      generated = File.read(path, encoding: "UTF-8")
      case @mode
      when :ok
        JSON.generate(["ok", nil])
      when :main
        error_line, error_column = location_for(generated, "new Error('base error')")
        helper_line, helper_column = location_for(generated, "result = program()")
        stack = [
          "Error: base error",
          "    at fixed (#{path}:#{error_line}:#{error_column})",
          "    at ExecJSWrapper (#{path}:#{helper_line}:#{helper_column})",
          "    at Module._compile (node:internal/modules/cjs/loader:1929:14)"
        ].join("\n")
        JSON.generate(["err", "Error: base error", stack])
      when :scratch
        error_line, error_column = location_for(generated, "new Error('input error')")
        helper_line, helper_column = location_for(generated, "result = program()")
        stack = [
          "Error: input error",
          "    at #{path}:#{error_line}:#{error_column}",
          "    at ExecJSWrapper (#{path}:#{helper_line}:#{helper_column})"
        ].join("\n")
        JSON.generate(["err", "Error: input error", stack])
      when :wide
        error_line, error_column = location_for(generated, "new Error(\"wide\")")
        helper_line, helper_column = location_for(generated, "result = program()")
        stack = [
          "Error: wide",
          "    at #{path}:#{error_line}:#{error_column}",
          "    at ExecJSWrapper (#{path}:#{helper_line}:#{helper_column})"
        ].join("\n")
        JSON.generate(["err", "Error: wide", stack])
      when :eval_user
        stack = [
          "Error: eval input",
          "    at eval (<anonymous>:1:30)",
          "    at eval (eval at <anonymous> (#{path}:6:8), <anonymous>:1:1)",
          "    at #{path}:6:8"
        ].join("\n")
        JSON.generate(["err", "Error: eval input", stack])
      when :syntax
        needle_offset = generated.index("missing: ;")
        error_offset = generated.index(";", needle_offset)
        error_line, error_column = location_for_offset(generated, error_offset)
        source_line = generated.lines[error_line - 1].to_s.chomp
        diagnostic = [
          "#{path}:#{error_line}",
          source_line,
          "#{" " * (error_column - 1)}^",
          "",
          "SyntaxError: Unexpected token ';'"
        ].join("\n")
        raise exec_runtime_error(diagnostic)
      else
        raise "unknown mode #{@mode}"
      end
    end

    private

    def location_for(source, needle)
      offset = source.index(needle)
      raise "missing #{needle.inspect}" unless offset
      location_for_offset(source, offset)
    end

    def location_for_offset(source, offset)
      prefix = source[0...offset]
      line = prefix.count("\n") + 1
      line_break = prefix.rindex("\n")
      line_prefix = line_break ? prefix[(line_break + 1)..] : prefix
      column = line_prefix.encode(Encoding::UTF_16LE).bytesize / 2 + 1
      [line, column]
    end
  end

  def context_with_base(label: "base.js")
    runtime = ScriptedRuntime.new
    context = ExecJS::ExternalRuntime::Context.new(runtime, BASE_SOURCE, filename: label)
    [runtime, context]
  end

  def test_compiled_and_temporary_errors_use_independent_labels
    runtime, context = context_with_base

    runtime.mode = :main
    main_error = assert_raises(ExecJS::ProgramError) do
      context.call("fixed")
    end

    assert_equal "Error: base error", main_error.message
    assert_equal "base.js:3:8:in `fixed'", main_error.backtrace.first
    assert_equal "base.js", main_error.source_location[:label]
    assert_equal 3, main_error.source_location[:line]
    assert_equal 8, main_error.source_location[:column]
    assert_equal "fixed", main_error.source_location[:method]
    assert main_error.backtrace.any? { |line| line.include?("test_source_location.rb") }
    assert main_error.javascript_backtrace.any? { |line| line.include?("at fixed") }
    refute_includes main_error.backtrace.join("\n"), runtime.last_path

    runtime.mode = :scratch
    scratch_error = assert_raises(ExecJS::ProgramError) do
      context.exec(SCRATCH_SOURCE, filename: "scratch.js")
    end

    assert_equal "Error: input error", scratch_error.message
    assert_equal "scratch.js:1:7", scratch_error.backtrace.first
    assert_equal "scratch.js", scratch_error.source_location[:label]
    assert_equal 1, scratch_error.source_location[:line]
    assert_equal 7, scratch_error.source_location[:column]
    assert_equal ["scratch.js"], scratch_error.source_locations.map { |location| location[:label] }.uniq
    assert_includes scratch_error.backtrace.join("\n"), "[ExecJS runtime helper]"
    assert_includes scratch_error.backtrace.join("\n"), "(execjs):"
    refute_includes scratch_error.backtrace.join("\n"), "base.js"
    refute_includes scratch_error.backtrace.join("\n"), runtime.last_path
    assert scratch_error.backtrace.any? { |line| line.include?("test_source_location.rb") }
  end

  def test_wide_character_column_uses_original_encoding_caliber
    runtime, context = context_with_base
    runtime.mode = :wide

    error = assert_raises(ExecJS::ProgramError) do
      context.exec(WIDE_SOURCE, filename: "wide-config.js")
    end

    location = error.source_location
    assert_equal "wide-config.js", location[:label]
    assert_equal 1, location[:line]
    assert_equal 27, location[:column]
    assert_equal 27, location[:codepoint_column]
    assert_equal 31, location[:byte_column]
    assert_equal "UTF-8", location[:encoding]
    assert_equal 28, location[:generated_column]
    assert_equal "wide-config.js:1:27", error.backtrace.first
  end

  def test_eval_input_has_its_own_label_and_keeps_wrapper_helper
    runtime, context = context_with_base
    runtime.mode = :eval_user

    error = assert_raises(ExecJS::ProgramError) do
      context.eval(EVAL_SOURCE, filename: "eval-scratch.js")
    end

    labels = error.source_locations.map { |location| location[:label] }
    assert_includes labels, "eval-scratch.js"
    assert_includes error.backtrace.join("\n"), "eval-scratch.js:"
    assert_includes error.backtrace.join("\n"), "ExecJS eval wrapper"
    refute_includes error.backtrace.join("\n"), "base.js"
  end

  def test_options_accept_label_aliases
    map = ExecJS::SourceMap.new("one", "one")
    context = ExecJS::ExternalRuntime::Context.allocate
    context.instance_variable_set(:@source, "")
    context.instance_variable_set(:@source_original, "")
    context.instance_variable_set(:@source_encoding, Encoding::UTF_8)
    context.instance_variable_set(:@source_label, "(execjs)")

    assert_equal "from-label", context.send(:source_label, { label: "from-label" })
    assert_equal "from-filename", context.send(:source_label, { filename: "from-filename" })
    assert_equal "from-source-label", context.send(:source_label, { source_label: "from-source-label" })
    assert_equal "(execjs)", context.send(:source_label, {})
  end

  def test_eval_input_maps_wide_columns_to_original_encoding
    map = ExecJS::SourceMap.new(WIDE_SOURCE, WIDE_SOURCE)
    map.add_eval_input(
      "eval-wide.js", WIDE_SOURCE,
      encoding: Encoding::UTF_8,
      original_source: WIDE_SOURCE
    )

    location = map.map_anonymous_coordinate(1, 29)
    assert_equal "eval-wide.js", location[:label]
    assert_equal 27, location[:column]
    assert_equal 27, location[:codepoint_column]
    assert_equal 31, location[:byte_column]
  end

  def test_process_level_syntax_diagnostic_uses_source_label
    runtime, context = context_with_base
    runtime.mode = :syntax

    error = assert_raises(ExecJS::RuntimeError) do
      context.exec("const broken = { missing: ;", filename: "syntax-config.js")
    end

    assert_includes error.message, "SyntaxError: Unexpected token ';'"
    assert_equal "syntax-config.js:1:27:in `SyntaxError'", error.backtrace.first
    assert_equal "syntax-config.js", error.source_location[:label]
    assert_equal 1, error.source_location[:line]
    assert_equal 27, error.source_location[:column]
    assert error.backtrace.any? { |line| line.include?("test_source_location.rb") }
    refute_includes error.backtrace.join("\n"), runtime.last_path
  end
end

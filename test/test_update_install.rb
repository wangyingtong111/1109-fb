require File.expand_path('../helper', __FILE__)
require 'stringio'

class TestUpdateInstall < TestCase
  class StubPortile < MiniPortile
    attr_reader :calls

    def initialize(*args, **kwargs)
      @calls = []
      super
    end

    def detect_host
      "x86_64-w64-mingw32"
    end

    private

    def execute(action, command, command_opts = {})
      case action
      when "configure"
        @calls << "configure"
        @prefix = Array(command).map(&:to_s).find { |arg| arg.start_with?("--prefix=") }.sub("--prefix=", "")
        FileUtils.mkdir_p(work_path)
        File.write(File.join(work_path, "Makefile"), "")
        true
      when "compile"
        @calls << "compile"
        if File.exist?(File.join(@native_source, "FAIL_COMPILE"))
          diagnostics = log_file("compile")
          FileUtils.mkdir_p(File.dirname(diagnostics))
          File.write(diagnostics, "compile-broke\n")
          raise "Failed to complete compile task"
        end
        true
      when "install"
        @calls << "install"
        FileUtils.mkdir_p(File.join(@prefix, "include"))
        FileUtils.cp(File.join(@native_source, "header.h"), File.join(@prefix, "include", "header.h"))
        true
      else
        super
      end
    end
  end

  def setup
    super
    FileUtils.rm_rf(["tmp", "ports"])
    @source_directory = File.expand_path("../../tmp/update-install-source", __FILE__)
    FileUtils.mkdir_p(@source_directory)
    File.write(File.join(@source_directory, "header.h"), "old\n")
    File.write(File.join(@source_directory, "configure"), "#!/bin/sh\n")
    @recipe = StubPortile.new("update-install", "1.0", update_install: true, logger: StringIO.new)
    @recipe.source_directory = @source_directory
    @recipe.instance_variable_set(:@native_source, @source_directory)
  end

  def teardown
    FileUtils.rm_rf(["tmp", "ports"])
    super
  end

  def test_update_install_is_opt_in
    recipe = StubPortile.new("default-install", "1.0")
    refute(recipe.update_install?)
    assert_equal(:replace, recipe.install_strategy)

    recipe = StubPortile.new("update-install", "1.0", atomic_install: true)
    assert(recipe.update_install?)
    assert_equal(:update, recipe.install_strategy)
  end

  def test_failed_compile_keeps_previous_install_and_retry_swaps
    @recipe.cook
    assert_equal("old", read_header)
    assert(@recipe.installed?)

    File.write(File.join(@source_directory, "header.h"), "new\n")
    FileUtils.touch(File.join(@source_directory, "FAIL_COMPILE"))

    error = assert_raises(RuntimeError) { @recipe.cook }
    assert_match(/compile/, error.message)
    assert_equal("old", read_header)
    refute(@recipe.installed?)
    assert(File.exist?(compile_log))
    assert_includes(File.read(compile_log), "compile-broke")

    FileUtils.rm_f(File.join(@source_directory, "FAIL_COMPILE"))
    @recipe.cook
    assert_equal("new", read_header)
    assert(@recipe.installed?)
    refute(File.exist?(staging_path))
  end

  def test_swap_error_is_reported_and_previous_install_stays_readable
    @recipe.cook
    assert_equal("old", read_header)

    File.write(File.join(@source_directory, "header.h"), "new\n")
    @recipe.define_singleton_method(:install_to_staging) do
      raise Errno::EACCES, "local reader still holds the previous install"
    end

    error = assert_raises(Errno::EACCES) { @recipe.cook }
    assert_match(/local reader/, error.message)
    assert_equal("old", read_header)
  end

  private

  def read_header
    File.read(File.join(@recipe.include_path, "header.h")).strip
  end

  def compile_log
    File.join("tmp", @recipe.host, "ports", @recipe.name, @recipe.version, "compile.log")
  end

  def staging_path
    File.join("tmp", @recipe.host, "ports", @recipe.name, @recipe.version, ".mini_portile2-install")
  end
end

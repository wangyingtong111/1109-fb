require "minitest/autorun"
require "fileutils"
require "mini_portile2"

#
# End to end verification of declared configure inputs using a tiny
# autotools style source tree (see test/assets/build-state-project).
#
# The fixtures are pure Ruby so the tests do not depend on a POSIX shell or a
# real make, while still exercising MiniPortile's Process.spawn executor.
#
class ConfigureInputsIntegrationTest < Minitest::Test
  PROJECT_SOURCE = File.expand_path("assets/build-state-project", __dir__)
  SANDBOX = File.expand_path("../tmp/configure-inputs-integration", __dir__)

  class Recipe < MiniPortile
    attr_writer :source_directory

    # tell the configure subprocess to overwrite an input while it is running
    def mutate_input_during_configure(input_path, content)
      @mutate_env = {
        "MUTATE_INPUT_DURING_CONFIGURE" => "File.write(#{input_path.inspect}, #{content.inspect})"
      }
    end

    def detect_host
      RbConfig::CONFIG["host"]
    end

    # drive the pure-Ruby fixtures without relying on a POSIX shell or make
    def make_cmd
      "#{RbConfig.ruby} #{File.join(source_directory, "fake-make")}"
    end

    def configure
      return if configured?

      FileUtils.mkdir_p(tmp_path)
      cache_file = File.join(tmp_path, "configure.options_cache")
      File.open(cache_file, "w") { |file| file.write(computed_options.to_s) }

      command = [RbConfig.ruby, File.join(source_directory, "configure")]
      run_tracked_phase(:configure) do
        execute("configure", command + computed_options,
                altlog: "config.log", env: @mutate_env || {})
      end
    end
  end

  def setup
    FileUtils.rm_rf(SANDBOX)
    FileUtils.rm_rf(generated_ports_root)
    FileUtils.mkdir_p(SANDBOX)

    @project = File.join(SANDBOX, "project")
    FileUtils.cp_r(PROJECT_SOURCE, @project)

    # the declared input lives outside the build work directory
    @input = File.join(SANDBOX, "declared-input.cfg")
    File.write(@input, "first revision!") # 15 bytes
  end

  def teardown
    FileUtils.rm_rf(SANDBOX)
    FileUtils.rm_rf(generated_ports_root)
  end

  def test_a_successful_build_is_reusable_and_reports_why
    recipe = build_recipe("target-a")
    recipe.configure_inputs << @input

    recipe.cook

    assert recipe.configured?
    assert_reusable recipe, :configure
    assert_reusable recipe, :compile
    assert File.exist?(makefile(recipe))
  end

  def test_equal_length_new_content_invalidates_despite_preserved_mtime_and_length
    recipe = build_recipe("target-a")
    recipe.configure_inputs << @input
    recipe.cook

    original_mtime = File.mtime(@input)
    original_length = File.size(@input)

    File.write(@input, "SECOND revision") # 15 bytes, same length, new content
    FileUtils.touch(@input, mtime: original_mtime)

    assert_equal original_length, File.size(@input)
    assert_equal original_mtime, File.mtime(@input)

    refute recipe.configured?
    explanation = recipe.build_status(:configure)
    assert_equal MiniPortileBuildState::INPUT_CHANGED, explanation[:status]
    assert_equal "input_changed", explanation[:reason]
    assert_includes explanation[:message], @input
  end

  def test_failed_configure_leaves_a_stale_even_with_unchanged_inputs
    recipe = build_recipe("target-a")
    recipe.configure_inputs << @input
    recipe.cook

    # change the input, then make the next configure rewrite the Makefile and fail
    File.write(@input, "SECOND revision")
    with_env("FAIL_CONFIGURE" => "1") do
      error = assert_raises(RuntimeError) { recipe.configure }
      assert_match(/Failed to complete configure/, error.message)
    end

    # the Makefile was rewritten by the failed configure run
    assert File.exist?(makefile(recipe))

    # touch the input without changing its content; the failed record still wins
    FileUtils.touch(@input)

    refute recipe.configured?, "a failed configure must still require reconfiguration"
    explanation = recipe.build_status(:configure)
    assert_equal MiniPortileBuildState::FAILED, explanation[:status]
    assert_equal "configure_failed", explanation[:reason]

    # a subsequent successful configure with the same inputs becomes reusable
    recipe.configure
    assert recipe.configured?
    assert_reusable recipe, :configure
  end

  def test_input_changed_during_execution_invalidates_until_a_clean_success
    recipe = build_recipe("target-a")
    recipe.configure_inputs << @input
    recipe.cook

    # force configure to run again; a third revision then lands while the
    # configure subprocess is still executing
    File.write(@input, "force reconfigure")
    recipe.mutate_input_during_configure(@input, "third revision!") # 15 bytes
    recipe.configure

    explanation = recipe.build_status(:configure)
    assert_equal MiniPortileBuildState::DIRTY, explanation[:status]
    assert_equal "inputs_changed_during_configure", explanation[:reason]
    refute recipe.configured?

    # restoring stability and completing a clean configure makes it reusable
    recipe.configure
    assert recipe.configured?
    assert_reusable recipe, :configure
  end

  def test_build_temporary_files_do_not_invalidate_the_result
    recipe = build_recipe("target-a")
    recipe.configure_inputs << @input
    recipe.cook

    # touch files produced inside the build work directory (not declared inputs)
    File.write(File.join(work_dir(recipe), "some-temp-file.o"), "junk")
    FileUtils.touch(makefile(recipe))

    assert recipe.configured?
    assert_reusable recipe, :compile
  end

  def test_another_recipe_pointing_at_the_same_source_cannot_reuse_target_a
    recipe_a = build_recipe("target-a")
    recipe_a.configure_inputs << @input
    recipe_a.cook

    recipe_b = build_recipe("target-b")
    recipe_b.configure_inputs << @input

    refute recipe_b.configured?
    explanation_b = recipe_b.build_status(:configure)
    assert_equal MiniPortileBuildState::UNKNOWN, explanation_b[:status]
    assert_equal "no_record", explanation_b[:reason]

    recipe_b.cook
    assert_reusable recipe_b, :configure

    # each target keeps its own state file
    refute_equal state_path(recipe_a), state_path(recipe_b)
  end

  def test_recipe_without_declared_inputs_keeps_legacy_behaviour
    recipe = build_recipe("legacy")
    recipe.cook

    assert recipe.configured?
    explanation = recipe.build_status(:configure)
    assert_equal MiniPortileBuildState::UNKNOWN, explanation[:status]
    assert_equal "no_declared_inputs", explanation[:reason]
  end

  private

  def build_recipe(name)
    recipe = Recipe.new(name, "1.0.0", logger: StringIO.new)
    recipe.source_directory = @project
    recipe
  end

  # MiniPortile writes build state under the process working directory's tmp/
  # and installs under ports/, independent of the fixture sandbox.
  def generated_ports_root
    File.expand_path("../tmp/#{RbConfig::CONFIG["host"]}", __dir__)
  end

  def work_dir(recipe)
    recipe.send(:work_path)
  end

  def makefile(recipe)
    File.join(work_dir(recipe), "Makefile")
  end

  def state_path(recipe)
    File.join(recipe.send(:tmp_path), "build_state.json")
  end

  def assert_reusable(recipe, phase)
    explanation = recipe.build_status(phase)
    assert_equal MiniPortileBuildState::REUSABLE, explanation[:status],
                 "expected #{phase} to be reusable but was #{explanation.inspect}"
  end

  def with_env(values)
    previous = values.keys.each_with_object({}) { |key, memo| memo[key] = ENV[key] }
    values.each { |key, value| ENV[key] = value }
    yield
  ensure
    previous.each { |key, value| ENV[key] = value }
  end
end

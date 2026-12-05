require "minitest/autorun"
require "fileutils"
require "mini_portile2"

class MiniPortileBuildStateTest < Minitest::Test
  def setup
    @root = File.expand_path("../tmp/build-state-unit", __dir__)
    FileUtils.rm_rf(@root)
    FileUtils.mkdir_p(@root)
    @input = File.join(@root, "input.cfg")
    write_input("version one")
  end

  def teardown
    FileUtils.rm_rf(@root)
  end

  def test_unknown_when_no_record_exists
    state = build_state
    assert_status MiniPortileBuildState::UNKNOWN, "no_record", state.explain(:configure)
    assert_status MiniPortileBuildState::UNKNOWN, "no_record", state.explain(:compile)
    stale, explanation = state.configure_stale?
    assert stale
    assert_kind_of Hash, explanation
  end

  def test_reusable_after_successful_configure_and_compile
    state = successful_state

    assert state.configure_reusable?
    assert state.compile_reusable?
    assert_status MiniPortileBuildState::REUSABLE, "up_to_date", state.explain(:configure)
    assert_status MiniPortileBuildState::REUSABLE, "up_to_date", state.explain(:compile)
  end

  def test_same_length_new_content_invalidates_the_record
    state = successful_state
    original_size = File.size(@input)

    write_input("version two") # same length as "version one"
    assert_equal original_size, File.size(@input)

    assert_status MiniPortileBuildState::INPUT_CHANGED, "input_changed", state.explain(:configure)
    assert_status MiniPortileBuildState::INPUT_CHANGED, "input_changed", state.explain(:compile)
    assert_includes state.explain(:configure)[:message], @input
    refute state.configure_reusable?
  end

  def test_preserved_mtime_still_invalidates_changed_content
    state = successful_state
    mtime = File.mtime(@input)

    write_input("totally different content here")
    FileUtils.touch(@input, mtime: mtime)
    assert_equal mtime, File.mtime(@input)

    assert_status MiniPortileBuildState::INPUT_CHANGED, "input_changed", state.explain(:configure)
  end

  def test_changed_options_invalidate_the_record
    state = successful_state
    new_state = MiniPortileBuildState.new(state.path, inputs: [@input], options: "--prefix=/elsewhere")

    assert_status MiniPortileBuildState::INPUT_CHANGED, "options_changed", new_state.explain(:configure)
    assert_includes new_state.explain(:configure)[:message], "options"
  end

  def test_failed_configure_is_never_reused
    state = build_state
    state.begin_configure
    state.finish_configure(false)

    assert_status MiniPortileBuildState::FAILED, "configure_failed", state.explain(:configure)
    assert_status MiniPortileBuildState::UNKNOWN, "compile_not_run", state.explain(:compile)
    refute state.configure_reusable?
  end

  def test_failed_compile_keeps_successful_configure_reusable
    state = build_state
    state.begin_configure
    state.finish_configure(true)
    state.begin_compile
    state.finish_compile(false)

    assert_status MiniPortileBuildState::REUSABLE, "up_to_date", state.explain(:configure)
    assert_status MiniPortileBuildState::FAILED, "compile_failed", state.explain(:compile)
    refute state.compile_reusable?
  end

  def test_input_changed_during_configure_is_dirty
    state = build_state
    state.begin_configure
    write_input("changed while running!!")
    state.note_phase_activity(:configure)
    state.finish_configure(true)

    explanation = state.explain(:configure)
    assert_status MiniPortileBuildState::DIRTY, "inputs_changed_during_configure", explanation
    refute state.configure_reusable?
  end

  def test_input_changed_then_restored_during_configure_is_still_dirty
    state = build_state
    state.begin_configure
    write_input("changed while running!!")
    state.note_phase_activity(:configure)
    write_input("version one") # restored to the starting content
    state.finish_configure(true)

    assert_status MiniPortileBuildState::DIRTY, "inputs_changed_during_configure", state.explain(:configure)
  end

  def test_input_changed_during_compile_is_dirty
    state = successful_state
    state.begin_compile
    write_input("changed while compile")
    state.note_phase_activity(:compile)
    state.finish_compile(true)

    assert_status MiniPortileBuildState::DIRTY, "inputs_changed_during_compile", state.explain(:compile)
  end

  def test_identical_content_remains_reusable
    state = successful_state
    FileUtils.touch(@input) # mtime change only

    assert state.configure_reusable?
    assert state.compile_reusable?
  end

  def test_missing_declared_input_is_reported
    state = successful_state
    FileUtils.rm_f(@input)

    assert_status MiniPortileBuildState::INPUT_CHANGED, "input_changed", state.explain(:configure)
  end

  def test_corrupt_record_is_treated_as_unknown
    state = successful_state
    File.write(state.path, "{this is not json")

    reloaded = MiniPortileBuildState.new(state.path, inputs: [@input], options: "--prefix=/x")
    assert_status MiniPortileBuildState::UNKNOWN, "no_record", reloaded.explain(:configure)
  end

  private

  def write_input(content)
    File.write(@input, content)
  end

  def build_state
    MiniPortileBuildState.new(
      File.join(@root, "build_state.json"),
      inputs: [@input],
      options: "--prefix=/install"
    )
  end

  def successful_state
    build_state.tap do |state|
      state.begin_configure
      state.finish_configure(true)
      state.begin_compile
      state.finish_compile(true)
    end
  end

  def assert_status(expected_status, expected_reason, explanation)
    assert_equal expected_status, explanation[:status]
    assert_equal expected_reason, explanation[:reason]
  end
end

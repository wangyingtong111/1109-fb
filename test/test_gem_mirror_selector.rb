require "rubygems"
require "rubygems/mirror"
require "rubygems/mirror/selector"

require "minitest/autorun"

class TestGemMirrorSelector < Minitest::Test
  def v(version)
    Gem::Version.new(version)
  end

  # Index deliberately shuffled and mixing platforms/stable/prerelease:
  # generic 1.2 and 1.10, a platform adapted artifact, and a prerelease
  # larger than every stable version.
  def specs
    [
      ["pg", v("2.0.pre1"), "ruby"],
      ["pg", v("1.2"), "ruby"],
      ["pg", v("1.5.0"), "x64-mingw32"],
      ["pg", v("1.10"), "ruby"],
      ["onlyruby", v("0.9"), "ruby"],
      ["onlyruby", v("1.0.rc1"), "ruby"],
      ["javaonly", v("3.0"), "java"],
    ]
  end

  def test_parse_platforms_from_string
    assert_equal %w[x64-mingw32 java],
      Gem::Mirror::Selector.parse_platforms(" x64-mingw32, java ")
  end

  def test_parse_platforms_from_array
    assert_equal %w[x64-mingw32 java],
      Gem::Mirror::Selector.parse_platforms(["x64-mingw32", "java"])
  end

  def test_parse_platforms_blank
    assert_equal [], Gem::Mirror::Selector.parse_platforms(nil)
    assert_equal [], Gem::Mirror::Selector.parse_platforms("  ")
  end

  def test_generic_target_picks_latest_stable_release
    selections = Gem::Mirror::Selector.new(specs, [Gem::Mirror::RUBY], true).selections
    pg = selections.find { |selection| selection.name == "pg" }

    assert_equal v("1.10"), pg.version
    assert_equal "ruby", pg.platform
    assert pg.exact?
    refute pg.fallback?
  end

  def test_platform_target_picks_its_own_stable_artifact
    selections = Gem::Mirror::Selector.new(specs, ["x64-mingw32"], false).selections
    pg = selections.find { |selection| selection.name == "pg" }

    assert_equal v("1.5.0"), pg.version
    assert_equal "x64-mingw32", pg.platform
    assert_equal "x64-mingw32", pg.target
    assert pg.exact?
  end

  def test_prerelease_never_influences_ranking
    selections = Gem::Mirror::Selector.new(specs, [Gem::Mirror::RUBY], true).selections
    onlyruby = selections.find { |selection| selection.name == "onlyruby" }

    assert_equal v("0.9"), onlyruby.version
    refute onlyruby.version.prerelease?
  end

  def test_missing_platform_artifact_is_skipped_without_fallback
    selections = Gem::Mirror::Selector.new(specs, ["x64-mingw32"], false).selections

    refute selections.any? { |selection| selection.name == "onlyruby" }
  end

  def test_missing_platform_artifact_uses_generic_when_fallback_allowed
    selections = Gem::Mirror::Selector.new(specs, ["x64-mingw32"], true).selections
    onlyruby = selections.find { |selection| selection.name == "onlyruby" }

    assert_equal v("0.9"), onlyruby.version
    assert_equal "ruby", onlyruby.platform
    assert_equal "x64-mingw32", onlyruby.target
    assert onlyruby.fallback?
    refute onlyruby.exact?
  end

  def test_each_target_keeps_its_own_selection_rationale
    selections = Gem::Mirror::Selector.new(
      specs, [Gem::Mirror::RUBY, "x64-mingw32"], true
    ).selections

    generic_pg = selections.find do |selection|
      selection.name == "pg" && selection.target == Gem::Mirror::RUBY
    end
    platform_pg = selections.find do |selection|
      selection.name == "pg" && selection.target == "x64-mingw32"
    end

    assert_equal v("1.10"), generic_pg.version
    assert_equal "ruby", generic_pg.platform
    assert_equal v("1.5.0"), platform_pg.version
    assert_equal "x64-mingw32", platform_pg.platform
  end

  def test_selection_filenames
    generic = Gem::Mirror::Selection.new("pg", v("1.10"), "ruby", "ruby", false)
    platform = Gem::Mirror::Selection.new("pg", v("1.5.0"), "x64-mingw32", "x64-mingw32", false)

    assert_equal "pg-1.10.gem", generic.filename
    assert_equal "pg-1.5.0-x64-mingw32.gem", platform.filename
  end

  def test_platform_objects_normalized_to_index_strings
    tuple_platform = Gem::Platform.new("x64-mingw32")
    data = [["pg", v("1.5.0"), tuple_platform]]

    selections = Gem::Mirror::Selector.new(data, ["x64-mingw32"], false).selections

    assert_equal ["x64-mingw32"], selections.map(&:platform)
  end
end

require "rubygems"
require "rubygems/mirror"
require "rubygems/mirror/selector"

require "minitest/autorun"
require "tmpdir"
require "fileutils"

class TestGemMirrorPlatforms < Minitest::Test
  def v(version)
    Gem::Version.new(version)
  end

  # Same scenario as TestGemMirrorSelector but expressed through the real
  # marshaled index files on disk.
  def spec_tuples
    [
      ["pg", v("2.0.pre1"), "ruby"],
      ["pg", v("1.2"), "ruby"],
      ["pg", v("1.5.0"), Gem::Platform.new("x64-mingw32")],
      ["pg", v("1.10"), "ruby"],
      ["onlyruby", v("0.9"), "ruby"],
      ["onlyruby", v("1.0.rc1"), "ruby"],
    ]
  end

  def new_mirror(**options)
    Dir.mktmpdir("test_gem_mirror_platforms_#{$$}") do |path|
      write_index(path, spec_tuples)
      mirror = Gem::Mirror.new("http://example.invalid/", path, 1, 1, true, false, **options)
      yield mirror, path
    end
  end

  def write_index(path, tuples)
    Gem::Mirror::SPECS_FILES.each do |sf|
      File.binwrite(File.join(path, sf), Marshal.dump(tuples))
    end
  end

  def test_legacy_only_latest_keeps_generic_latest
    new_mirror do |mirror|
      with_only_latest do
        assert_equal %w[onlyruby-0.9.gem pg-1.10.gem], mirror.gems.sort
      end
    end
  end

  def test_platform_selection_uses_real_index_versions
    new_mirror(platforms: "ruby, x64-mingw32", allow_platform_fallback: true) do |mirror|
      with_only_latest do
        assert_equal %w[
          onlyruby-0.9.gem
          pg-1.10.gem
          pg-1.5.0-x64-mingw32.gem
        ], mirror.gems.sort
      end
    end
  end

  def test_download_list_is_deduplicated_across_targets
    new_mirror(platforms: "ruby, x64-mingw32", allow_platform_fallback: true) do |mirror|
      with_only_latest do
        selections = mirror.latest_gem_selections
        generic_onlyruby = selections.select do |selection|
          selection.name == "onlyruby"
        end

        assert_equal 2, generic_onlyruby.size
        assert generic_onlyruby.all? { |selection| selection.filename == "onlyruby-0.9.gem" }
        assert_equal 1, mirror.gems.count { |gem| gem == "onlyruby-0.9.gem" }
      end
    end
  end

  def test_fallback_requires_explicit_opt_in
    new_mirror(platforms: "x64-mingw32", allow_platform_fallback: false) do |mirror|
      with_only_latest do
        refute_includes mirror.gems, "onlyruby-0.9.gem"
        assert_includes mirror.gems, "pg-1.5.0-x64-mingw32.gem"
      end
    end
  end

  def test_inventory_reports_exact_and_fallback_selections
    new_mirror(platforms: "x64-mingw32", allow_platform_fallback: true) do |mirror|
      with_only_latest do
        exact = mirror.selection_for("pg-1.5.0-x64-mingw32.gem")
        fallback = mirror.selection_for("onlyruby-0.9.gem")

        assert_equal 1, exact.size
        assert exact.first.exact?
        assert_equal "x64-mingw32", exact.first.platform

        assert_equal 1, fallback.size
        assert fallback.first.fallback?
        assert_equal "ruby", fallback.first.platform
        assert_equal "x64-mingw32", fallback.first.target

        assert_nil mirror.selection_for("missing-1.0.gem")
      end
    end
  end

  def test_platforms_can_be_configured_via_environment
    Dir.mktmpdir("test_gem_mirror_platforms_env_#{$$}") do |path|
      write_index(path, spec_tuples)
      ENV["RUBYGEMS_MIRROR_PLATFORMS"] = "x64-mingw32"
      ENV["RUBYGEMS_MIRROR_ALLOW_PLATFORM_FALLBACK"] = "TRUE"
      mirror = Gem::Mirror.new("http://example.invalid/", path)

      with_only_latest do
        assert_equal %w[x64-mingw32], mirror.platforms
        assert mirror.allow_platform_fallback?
        assert_includes mirror.gems, "onlyruby-0.9.gem"
      end
    ensure
      ENV.delete("RUBYGEMS_MIRROR_PLATFORMS")
      ENV.delete("RUBYGEMS_MIRROR_ALLOW_PLATFORM_FALLBACK")
    end
  end

  def test_full_mirror_mode_is_unchanged
    new_mirror(platforms: "x64-mingw32", allow_platform_fallback: true) do |mirror|
      filenames = mirror.gems

      assert_includes filenames, "pg-2.0.pre1.gem"
      assert_includes filenames, "pg-1.5.0-x64-mingw32.gem"
      assert_includes filenames, "onlyruby-1.0.rc1.gem"
    end
  end

  def test_fetch_and_delete_lists_follow_deduplicated_selection
    new_mirror(platforms: "ruby, x64-mingw32", allow_platform_fallback: true) do |mirror, path|
      with_only_latest do
        FileUtils.mkdir_p File.join(path, "gems")
        FileUtils.touch File.join(path, "gems", "onlyruby-0.9.gem")
        FileUtils.touch File.join(path, "gems", "stale-9.9.gem")

        gems_to_fetch = mirror.send(:gems_to_fetch)

        refute_includes gems_to_fetch, "onlyruby-0.9.gem"
        assert_includes gems_to_fetch, "pg-1.10.gem"
        assert_includes gems_to_fetch, "pg-1.5.0-x64-mingw32.gem"
        assert_equal 1, gems_to_fetch.count("pg-1.10.gem")
        assert_equal %w[stale-9.9.gem], mirror.send(:gems_to_delete)
      end
    end
  end

  private

  def with_only_latest
    previous = ENV["RUBYGEMS_MIRROR_ONLY_LATEST"]
    ENV["RUBYGEMS_MIRROR_ONLY_LATEST"] = "TRUE"
    yield
  ensure
    ENV["RUBYGEMS_MIRROR_ONLY_LATEST"] = previous
  end
end

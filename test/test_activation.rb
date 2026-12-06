require File.expand_path('../helper', __FILE__)

class TestActivation < TestCase
  attr_reader :recipe

  VARIABLES = %w[PATH CPATH LIBRARY_PATH LDFLAGS].freeze

  def setup
    super

    @save_env = VARIABLES.inject({}) { |env, var| env.update(var => ENV[var]) }
    MiniPortile::Activation.reset_registry!

    FileUtils.rm_rf(["tmp", "ports"])

    @recipe = MiniPortile.new("foo", "1.0.0").tap do |recipe|
      recipe.logger = StringIO.new
    end
  end

  def teardown
    FileUtils.rm_rf(["tmp", "ports"])

    @save_env.each do |var, val|
      ENV[var] = val
    end
    MiniPortile::Activation.reset_registry!

    super
  end

  def test_block_activation_removes_only_own_segment_and_keeps_later_append
    base = fixture_dir("base")
    added = fixture_dir("added")
    FileUtils.mkdir_p(include_path)

    ENV["CPATH"] = base
    recipe.activate do
      ENV["CPATH"] = [ENV["CPATH"], added].join(File::PATH_SEPARATOR)
    end

    assert_equal([base, added], path_elements("CPATH"))
  end

  def test_explicit_handle_release_is_surgical_and_order_preserving
    base = fixture_dir("base")
    added = fixture_dir("added")
    FileUtils.mkdir_p(include_path)

    ENV["CPATH"] = base
    handle = recipe.activate
    assert_equal(MiniPortile.native_path(include_path), path_elements("CPATH").first)

    ENV["CPATH"] = [ENV["CPATH"], added].join(File::PATH_SEPARATOR)
    handle.deactivate

    assert_equal([base, added], path_elements("CPATH"))
    assert(handle.released?)
    assert_equal(handle, handle.deactivate)
  end

  def test_recipe_deactivate_releases_latest_activation
    base = fixture_dir("base")
    added = fixture_dir("added")
    FileUtils.mkdir_p(include_path)

    ENV["CPATH"] = base
    recipe.activate
    ENV["CPATH"] = [ENV["CPATH"], added].join(File::PATH_SEPARATOR)

    recipe.deactivate

    assert_equal([base, added], path_elements("CPATH"))
  end

  def test_shared_path_is_reference_counted_across_recipes
    base = fixture_dir("base")
    FileUtils.mkdir_p(include_path)

    other = MiniPortile.new("foo", "1.0.0").tap { |r| r.logger = StringIO.new }
    assert_equal(MiniPortile.native_path(recipe.include_path),
                 MiniPortile.native_path(other.include_path))

    ENV["CPATH"] = base
    first = recipe.activate
    second = other.activate

    assert_equal(1, path_elements("CPATH").count { |path| same_path?(path, include_path) })

    first.deactivate
    assert_includes(path_elements("CPATH").map { |path| MiniPortile.native_path(path) },
                    MiniPortile.native_path(include_path))

    second.deactivate
    assert_equal([base], path_elements("CPATH"))
  end

  def test_block_cleanup_runs_when_the_block_raises
    base = fixture_dir("base")
    hook = fixture_dir("hook-added")
    FileUtils.mkdir_p(include_path)

    ENV["CPATH"] = base
    error = assert_raises(RuntimeError) do
      recipe.activate do
        ENV["CPATH"] = [ENV["CPATH"], hook].join(File::PATH_SEPARATOR)
        raise "compile failed"
      end
    end
    assert_equal("compile failed", error.message)

    assert_equal([base, hook], path_elements("CPATH"))
    refute_includes(path_elements("CPATH"), MiniPortile.native_path(include_path))
  end

  def test_scoped_activation_cleans_every_lookup_variable
    base_path = fixture_dir("cpath-base")
    base_lib = fixture_dir("library-base")
    base_path_var = fixture_dir("path-base")
    FileUtils.mkdir_p(bin_path)
    FileUtils.mkdir_p(include_path)
    FileUtils.mkdir_p(lib_path)

    ENV["PATH"] = base_path_var
    ENV["CPATH"] = base_path
    ENV["LIBRARY_PATH"] = base_lib

    recipe.activate do
      assert_includes(path_elements("PATH"), MiniPortile.native_path(bin_path))
      assert_includes(path_elements("CPATH"), MiniPortile.native_path(include_path))
      assert_includes(path_elements("LIBRARY_PATH"), MiniPortile.native_path(lib_path))
    end

    assert_equal([base_path_var], path_elements("PATH"))
    assert_equal([base_path], path_elements("CPATH"))
    assert_equal([base_lib], path_elements("LIBRARY_PATH"))
  end

  def test_path_identity_uses_platform_case_and_separator_rules
    FileUtils.mkdir_p(include_path)

    exotic = if File::ALT_SEPARATOR
               include_path.tr("/", File::ALT_SEPARATOR).downcase
             else
               include_path
             end
    if File::ALT_SEPARATOR
      assert(MiniPortile::Activation.normalize_identity(exotic) ==
             MiniPortile::Activation.normalize_identity(include_path))
    end

    ENV["CPATH"] = exotic
    recipe.activate
    assert_equal([exotic], path_elements("CPATH"))

    recipe.deactivate
    assert_equal([exotic], path_elements("CPATH"),
                 "a pre-existing spelling is base configuration, not our contribution")
  end

  def test_removal_still_matches_after_current_directory_changes
    FileUtils.mkdir_p(include_path)
    base = fixture_dir("cwd-base")
    ENV["CPATH"] = base
    handle = recipe.activate

    Dir.chdir(Dir.tmpdir) do
      handle.deactivate
    end

    assert_equal([base], path_elements("CPATH"))
  end

  def test_sources_report_the_exact_owning_recipe
    base = fixture_dir("source-base")
    FileUtils.mkdir_p(include_path)
    ENV["CPATH"] = base

    handle = recipe.activate
    sources = MiniPortile.activation_sources("CPATH", include_path)
    assert_equal(1, sources.size)
    assert_equal("foo", sources.first.recipe_name)
    assert_equal("1.0.0", sources.first.recipe_version)
    assert_equal("foo 1.0.0", sources.first.label)

    described = MiniPortile.describe_activation_env("CPATH")
    managed = described.find do |entry|
      entry["identity"] == MiniPortile::Activation.normalize_identity(include_path)
    end
    base_entry = described.find do |entry|
      entry["identity"] == MiniPortile::Activation.normalize_identity(base)
    end
    assert(managed && managed["managed"])
    assert_equal(["foo"], managed["sources"].map { |source| source["recipe"] })
    refute(base_entry["managed"])
    assert_empty(base_entry["sources"])

    handle.deactivate
  end

  def test_long_lived_activate_keeps_historical_behavior
    FileUtils.mkdir_p(bin_path)
    FileUtils.mkdir_p(include_path)
    FileUtils.mkdir_p(lib_path)
    ENV["CPATH"] = "base"

    handle = recipe.activate
    assert(handle.active?)
    assert_equal(MiniPortile.native_path(include_path), path_elements("CPATH").first)
    assert_includes(path_elements("CPATH"), "base")
    assert_includes(path_elements("CPATH"), MiniPortile.native_path(include_path))
  end

  private

  def fixture_dir(name)
    FileUtils.mkdir_p(File.join("tmp", "activation-fixtures", name)).first
  end

  def path_elements(varname)
    ENV.fetch(varname, "").split(File::PATH_SEPARATOR)
  end

  def same_path?(segment, path)
    MiniPortile::Activation.normalize_identity(segment) ==
      MiniPortile::Activation.normalize_identity(path)
  end

  def bin_path
    MiniPortile.native_path(File.join(recipe.path, "bin"))
  end

  def include_path
    MiniPortile.native_path(File.join(recipe.path, "include"))
  end

  def lib_path
    MiniPortile.native_path(File.join(recipe.path, "lib"))
  end
end

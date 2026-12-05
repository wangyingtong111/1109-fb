require "minitest/autorun"
require "fileutils"
require "tmpdir"
require "json"
require "stringio"
require "digest"

$LOAD_PATH.unshift File.expand_path("../../lib", __FILE__)
require "mini_portile2"

# A recipe whose patch backend is fully under test control. The backend records
# every application and, for one patch, can reproduce the real-world situation in
# which the patch tool writes part of its result and then reports failure.
#
# The call bookkeeping lives on the class so that a fresh recipe instance (the
# way a retried build starts from a recovered workspace) shares the history.
class RecoverableRecipe < MiniPortile
  class << self
    attr_accessor :applications, :partial_write_index, :flaky, :failures_remaining
  end

  def self.reset!
    @applications = Hash.new(0)
    @partial_write_index = 1
    @flaky = false
    @failures_remaining = 1
  end

  def detect_host
    "x86_64-w64-mingw32"
  end

  # The msys bsdtar shipped in some Windows toolchains cannot be spawned in a
  # restricted sandbox; prefer the system bsdtar, which behaves identically for
  # the plain tar.gz archives used here.
  def tar_exe
    system_tar = "C:/Windows/System32/tar.exe"
    File.exist?(system_tar) ? system_tar : super
  end

  def apply_patch(patch_file)
    index = patch_files.index(patch_file)
    self.class.applications[index] += 1

    # When flaky, the designated patch fails until its failure budget is spent.
    if self.class.flaky &&
       index == self.class.partial_write_index &&
       self.class.failures_remaining > 0
      # Half-written change left behind by a patch tool that then fails.
      File.write(File.join(work_path, "partial.txt"), "partial-write\n")
      self.class.failures_remaining -= 1
      raise "simulated patch tool failure"
    end

    partial = File.join(work_path, "partial.txt")
    File.unlink(partial) if index == self.class.partial_write_index && File.exist?(partial)
    File.write(File.join(work_path, "patch-#{index}.txt"), "change-#{index}\n")
    true
  end
end

class TestPatchRecovery < Minitest::Test
  PATCH_COUNT = 3

  attr_reader :sandbox, :archive, :patch_paths, :recipe_name, :recipe_version

  def setup
    super
    RecoverableRecipe.reset!
    @recipe_name = "recoverable"
    @recipe_version = "1.0.0"
    @sandbox = Dir.mktmpdir
    @original_wd = Dir.pwd
    Dir.chdir(sandbox)

    source = File.join(sandbox, "src", "#{recipe_name}-#{recipe_version}")
    FileUtils.mkdir_p(source)
    File.write(File.join(source, "original.txt"), "original\n")

    archive_dir = File.join(sandbox, "archives")
    FileUtils.mkdir_p(archive_dir)
    @archive = File.join(archive_dir, "#{recipe_name}-#{recipe_version}.tar.gz")
    system("tar", "czf", @archive, "-C", File.join(sandbox, "src"),
           "#{recipe_name}-#{recipe_version}")

    patch_dir = File.join(sandbox, "patches")
    FileUtils.mkdir_p(patch_dir)
    @patch_paths = Array.new(PATCH_COUNT) do |i|
      path = File.join(patch_dir, "patch-#{i}.diff")
      File.write(path, "diff #{i} v1\n")
      path
    end
  end

  def teardown
    Dir.chdir(@original_wd) if @original_wd
    FileUtils.rm_rf(sandbox) if sandbox && File.exist?(sandbox)
    super
  end

  def test_resumes_after_partial_failure_without_redownloading_or_reapplying
    RecoverableRecipe.flaky = true
    first = new_recipe
    first.download
    first.extract

    error = assert_raises(RuntimeError) { first.patch }
    assert_match(/simulated patch tool failure/, error.message)

    work = first.send(:work_path)
    state = read_state(first)

    # First patch succeeded and is durably recorded; failure points at patch two.
    assert_equal 1, state["patches"].length
    assert_equal 1, state["failed_index"]
    refute state["completed"]
    assert File.exist?(File.join(work, "patch-0.txt"))
    assert File.exist?(File.join(work, "partial.txt"))
    refute File.exist?(File.join(work, "patch-1.txt"))
    refute File.exist?(File.join(work, "patch-2.txt"))

    archive_mtime = File.mtime(archived_copy(first))

    # Retry with a brand new recipe instance against the same workspace.
    retry_recipe = new_recipe
    retry_recipe.patch

    # The local archive was reused, never fetched again.
    assert_equal archive_mtime, File.mtime(archived_copy(retry_recipe))

    retried_state = read_state(retry_recipe)
    assert retried_state["completed"]
    assert_nil retried_state["failed_index"]
    assert_equal PATCH_COUNT, retried_state["patches"].length

    # Patch one was not reapplied; patches two and three each ran once on retry.
    assert_equal 1, RecoverableRecipe.applications[0]
    assert_equal 2, RecoverableRecipe.applications[1]
    assert_equal 1, RecoverableRecipe.applications[2]

    # The half-written file is gone and the full chain of results is present.
    refute File.exist?(File.join(work, "partial.txt"))
    PATCH_COUNT.times do |i|
      assert File.exist?(File.join(work, "patch-#{i}.txt")), "patch-#{i} result missing"
    end
    assert_equal "original\n", File.read(File.join(work, "original.txt"))

    # A further run is a no-op because the workspace already carries every patch.
    before = RecoverableRecipe.applications.dup
    new_recipe.patch
    assert_equal before, RecoverableRecipe.applications
  end

  def test_rebuilds_workspace_when_a_previous_patch_file_changes
    first = new_recipe
    first.download
    first.extract
    first.patch
    assert read_state(first)["completed"]

    work = first.send(:work_path)
    marker = File.join(work, MiniPortile::PATCH_TREE_MARKER)
    assert File.exist?(marker)

    # Tamper with the first registered patch: the recorded digest no longer matches.
    File.write(patch_paths[0], "diff 0 v2 CHANGED\n")
    archive_mtime = File.mtime(archived_copy(first))

    RecoverableRecipe.applications.clear
    changed = new_recipe
    changed.patch

    # No network fetch happened and every patch was reapplied to a rebuilt tree.
    assert_equal archive_mtime, File.mtime(archived_copy(changed))
    assert_equal [1, 1, 1], PATCH_COUNT.times.map { |i| RecoverableRecipe.applications[i] }

    state = read_state(changed)
    assert state["completed"]
    assert_equal Digest::SHA256.file(patch_paths[0]).hexdigest,
                 state["patches"][0]["digest"]
    assert File.exist?(marker)
    assert_equal "original\n", File.read(File.join(work, "original.txt"))
  end

  def test_rebuilds_when_sources_were_reextracted_between_runs
    first = new_recipe
    first.download
    first.extract
    first.patch
    assert read_state(first)["completed"]

    work = first.send(:work_path)

    # Simulate the sources being re-expanded: applied changes vanish but the
    # state file (kept outside the source tree) still claims completion.
    FileUtils.rm_rf(work)
    system("tar", "xzf", archive, "-C", first.send(:tmp_path))
    refute File.exist?(File.join(work, MiniPortile::PATCH_TREE_MARKER))

    RecoverableRecipe.applications.clear
    recovered = new_recipe
    recovered.patch

    assert_equal [1, 1, 1], PATCH_COUNT.times.map { |i| RecoverableRecipe.applications[i] }
    assert read_state(recovered)["completed"]
    assert File.exist?(File.join(work, MiniPortile::PATCH_TREE_MARKER))
    PATCH_COUNT.times do |i|
      assert File.exist?(File.join(work, "patch-#{i}.txt"))
    end
  end

  def test_single_attempt_apply_patch_entry_point_is_unchanged
    RecoverableRecipe.flaky = true
    recipe = new_recipe
    recipe.download
    recipe.extract

    # Calling apply_patch directly still performs exactly one attempt and lets
    # the failure propagate without recording any resume state on its own.
    assert_raises(RuntimeError) { recipe.apply_patch(patch_paths[1]) }
    assert_equal 1, RecoverableRecipe.applications[1]
  end

  def test_records_the_earliest_failure_position
    # Fail on the second patch twice (first run and the retried run), then
    # succeed: the recorded failure position must stay at index 1.
    RecoverableRecipe.flaky = true
    first = new_recipe
    first.download
    first.extract
    assert_raises(RuntimeError) { first.patch }
    assert_equal 1, read_state(first)["failed_index"]

    # Re-arm the same patch so it fails once more on the next attempt.
    RecoverableRecipe.flaky = true
    RecoverableRecipe.failures_remaining = 1
    second = new_recipe
    assert_raises(RuntimeError) { second.patch }
    assert_equal 1, read_state(second)["failed_index"]

    # Let it succeed and confirm the readable applied record is retained.
    RecoverableRecipe.flaky = false
    third = new_recipe
    third.patch
    final_state = read_state(third)
    assert final_state["completed"]
    assert_nil final_state["failed_index"]
    assert_equal PATCH_COUNT, final_state["patches"].length
  end

  private

  def new_recipe
    recipe = RecoverableRecipe.new(recipe_name, recipe_version, **{ logger: StringIO.new })
    recipe.files << "file://#{archive}"
    patch_paths.each { |path| recipe.patch_files << path }
    recipe
  end

  def read_state(recipe)
    JSON.parse(File.read(File.join(recipe.send(:tmp_path), MiniPortile::PATCH_STATE_FILE)))
  end

  def archived_copy(recipe)
    recipe.send(:files_hashs).first[:local_path]
  end
end

# Exercises the genuine git-apply backend (when git is on PATH) with three small
# dependent patches: each later patch reads the result produced by the earlier
# one, so the registered order and the recovered workspace have to be exact.
class TestPatchRecoveryWithRealGit < Minitest::Test
  class GitRecipe < MiniPortile
    def detect_host
      "x86_64-w64-mingw32"
    end

    def tar_exe
      system_tar = "C:/Windows/System32/tar.exe"
      File.exist?(system_tar) ? system_tar : super
    end
  end

  def setup
    super
    @git_available = !system_git.nil?
    @sandbox = Dir.mktmpdir
    @original_wd = Dir.pwd
    Dir.chdir(@sandbox)
  end

  def teardown
    Dir.chdir(@original_wd) if @original_wd
    FileUtils.rm_rf(@sandbox) if @sandbox && File.exist?(@sandbox)
    super
  end

  def test_chained_patches_apply_in_registered_order
    skip "git is not available in this environment" unless @git_available

    name = "chain"
    version = "1.0.0"
    source = File.join(@sandbox, "src", "#{name}-#{version}")
    FileUtils.mkdir_p(source)
    File.write(File.join(source, "seed.txt"), "seed\n")

    archive_dir = File.join(@sandbox, "archives")
    FileUtils.mkdir_p(archive_dir)
    archive = File.join(archive_dir, "#{name}-#{version}.tar.gz")
    system("tar", "czf", archive, "-C", File.join(@sandbox, "src"), "#{name}-#{version}")

    patch_dir = File.join(@sandbox, "patches")
    FileUtils.mkdir_p(patch_dir)
    chain_patches(patch_dir)

    recipe = GitRecipe.new(name, version, **{ logger: StringIO.new })
    recipe.files << "file://#{archive}"
    Dir[File.join(patch_dir, "*.diff")].sort.each { |p| recipe.patch_files << p }

    recipe.download
    recipe.extract
    recipe.patch

    work = recipe.send(:work_path)
    assert_equal "one\ntwo\nthree\n", File.read(File.join(work, "chain.txt"))
    state = JSON.parse(File.read(File.join(recipe.send(:tmp_path), MiniPortile::PATCH_STATE_FILE)))
    assert state["completed"]
    assert_equal 3, state["patches"].length

    # Re-running against the recovered, fully-patched tree is a no-op.
    rerun = GitRecipe.new(name, version, **{ logger: StringIO.new })
    rerun.files << "file://#{archive}"
    recipe.patch_files.each { |p| rerun.patch_files << p }
    rerun.patch
    assert_equal "one\ntwo\nthree\n", File.read(File.join(work, "chain.txt"))
  end

  private

  def system_git
    exts = [""] + (ENV["PATHEXT"] ? ENV["PATHEXT"].split(";") : [])
    ENV["PATH"].split(File::PATH_SEPARATOR).each do |path|
      exts.each do |ext|
        exe = File.join(path, "git#{ext}")
        return exe if File.executable?(exe)
      end
    end
    nil
  end

  def chain_patches(dir)
    File.write(File.join(dir, "01-first.diff"), <<~P1)
      diff --git a/chain.txt b/chain.txt
      new file mode 100644
      index 0000000..1111111
      --- /dev/null
      +++ b/chain.txt
      @@ -0,0 +1 @@
      +one
    P1

    File.write(File.join(dir, "02-second.diff"), <<~P2)
      diff --git a/chain.txt b/chain.txt
      index 1111111..2222222 100644
      --- a/chain.txt
      +++ b/chain.txt
      @@ -1 +1,2 @@
       one
      +two
    P2

    File.write(File.join(dir, "03-third.diff"), <<~P3)
      diff --git a/chain.txt b/chain.txt
      index 2222222..3333333 100644
      --- a/chain.txt
      +++ b/chain.txt
      @@ -1,2 +1,3 @@
       one
       two
      +three
    P3
  end
end

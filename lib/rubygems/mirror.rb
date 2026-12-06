require 'rubygems'
require 'fileutils'
require 'rubygems/mirror/version'
require 'rubygems/util'

class Gem::Mirror
  autoload :Fetcher, 'rubygems/mirror/fetcher'
  autoload :Pool, 'rubygems/mirror/pool'
  autoload :Selection, 'rubygems/mirror/selector'
  autoload :Selector, 'rubygems/mirror/selector'

  SPECS_FILES = [ "specs.#{Gem.marshal_version}", "prerelease_specs.#{Gem.marshal_version}", "latest_specs.#{Gem.marshal_version}" ]

  DEFAULT_URI = 'http://production.cf.rubygems.org/'
  DEFAULT_TO = File.join(Gem.user_home, '.gem', 'mirror')

  RUBY = 'ruby'

  # Environment variable holding the comma/whitespace separated list of
  # target platforms to keep in only-latest mode, e.g. "x64-mingw32,java".
  PLATFORMS_ENV = 'RUBYGEMS_MIRROR_PLATFORMS'

  # Environment variable that allows a target platform without an adapted
  # artifact to fall back to the generic (ruby) artifact.
  ALLOW_FALLBACK_ENV = 'RUBYGEMS_MIRROR_ALLOW_PLATFORM_FALLBACK'

  def initialize(from = DEFAULT_URI, to = DEFAULT_TO, parallelism = nil, retries = nil, skiperror = nil, hashdir = false, platforms: nil, allow_platform_fallback: nil)
    @from, @to, @hashdir = from, to, hashdir
    @fetcher = Fetcher.new :retries => retries, :skiperror => skiperror
    @pool = Pool.new(parallelism || 10)
    @platforms = Selector.parse_platforms(platforms || ENV[PLATFORMS_ENV])
    @allow_platform_fallback =
      if allow_platform_fallback.nil?
        ENV[ALLOW_FALLBACK_ENV].to_s.upcase == 'TRUE'
      else
        allow_platform_fallback
      end
  end

  # Target platforms requested for the only-latest selection. An empty list
  # means the original generic (ruby) only behavior is used.
  def platforms
    @platforms
  end

  def allow_platform_fallback?
    @allow_platform_fallback
  end

  def from(*args)
    File.join(@from, *args)
  end

  def hash(path)
    return path unless @hashdir
    File.join(path[0], path[0,2], path)
  end

  def hash_glob(*args)
    args.insert(-2, "**") if @hashdir
    args
  end

  def to(*args)
    File.join(@to, *args)
  end

  def update_specs
    SPECS_FILES.each do |sf|
      sfz = "#{sf}.gz"
      specz = to(sfz)
      path = to(sf)

      @fetcher.fetch(from(sfz), specz)
      File.open(path, 'wb') { |f| f << Gem::Util.gunzip(File.binread(specz)) }
    end
  end

  def all_gems?
    ENV["RUBYGEMS_MIRROR_ONLY_LATEST"].to_s.upcase != "TRUE"
  end

  # Loads the raw [name, version, platform] tuples from the real repository
  # index files (specs, prerelease_specs and latest_specs). Prerelease tuples
  # are kept here and filtered by the caller so version comparison always
  # happens against real Gem::Version objects.
  def index_specs
    specs = []

    SPECS_FILES.each do |sf|
      path = to(sf)
      update_specs unless File.exist?(path)

      specs += Marshal.load(File.binread(path))
    end

    specs
  end

  def gems
    gems = index_specs

    if all_gems?
      gems.map! do |name, ver, plat|
        # If the platform is ruby, it is not in the gem name
        "#{name}-#{ver}#{"-#{plat}" unless plat == RUBY}.gem"
      end
    else
      gems = latest_gem_selections.map(&:filename).uniq
    end

    gems
  end

  # Returns the Selection objects backing the only-latest gem list.
  #
  # Without configured target platforms this keeps the historical behavior:
  # one generic (ruby) stable artifact per gem name. With target platforms,
  # each target gets either an exact platform match or, when fallback is
  # explicitly enabled and no adapted artifact exists, the generic artifact.
  def latest_gem_selections
    targets = @platforms.empty? ? [RUBY] : @platforms

    Selector.new(index_specs, targets, fallback_enabled?).selections
  end

  # Selection objects keyed by the actual filename that will be downloaded.
  # Several target platforms may resolve to the same generic artifact; the
  # map keeps every rationale while the download list stays deduplicated.
  def gem_selections
    latest_gem_selections.group_by(&:filename)
  end

  # Look up how a mirrored filename was selected. Returns an array of
  # Selection objects (one per requesting target platform) or nil when the
  # filename is not part of the only-latest selection.
  def selection_for(filename)
    gem_selections[filename]
  end

  def existing_gems
    path = to(*hash_glob('gems', '*.gem'))

    Dir.glob(path, File::FNM_DOTMATCH).entries.map { |f| File.basename(f) }
  end

  def existing_gemspecs
    path = to(*hash_glob("quick/Marshal.#{Gem.marshal_version}", '*.rz'))

    Dir[path].entries.map { |f| File.basename(f) }
  end

  def gems_to_fetch
    gems - existing_gems
  end

  def gemspecs_to_fetch
    gems.map { |g| "#{g}spec.rz" } - existing_gemspecs
  end

  def gems_to_delete
    existing_gems - gems
  end

  def update_gems
    gems_to_fetch.each do |g|
      @pool.job do
        path = to('gems', hash(g))

        @fetcher.fetch(from('gems', g), path)
        yield if block_given?
      end
    end

    if all_gems?
      gemspecs_to_fetch.each do |g_spec|
        @pool.job do
          path = to("quick/Marshal.#{Gem.marshal_version}", hash(g_spec))

          @fetcher.fetch(from("quick/Marshal.#{Gem.marshal_version}", g_spec), path)
          yield if block_given?
        end
      end
    end

    @pool.run_til_done
  end

  def delete_gems
    gems_to_delete.each do |g|
      @pool.job do
        File.delete(to('gems', hash(g)))
        yield if block_given?
      end
    end

    @pool.run_til_done
  end

  def update
    update_specs
    update_gems
    delete_gems
  end

  private

  # The generic-only legacy mode always uses ruby artifacts directly. In
  # platform mode fallback only happens when explicitly enabled.
  def fallback_enabled?
    @platforms.empty? || @allow_platform_fallback
  end
end

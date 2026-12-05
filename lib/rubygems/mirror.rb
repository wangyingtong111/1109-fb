require 'rubygems'
require 'fileutils'
require 'rubygems/mirror/version'
require 'rubygems/util'
require 'tmpdir'

class Gem::Mirror
  autoload :Fetcher, 'rubygems/mirror/fetcher'
  autoload :Pool, 'rubygems/mirror/pool'

  SPECS_FILES = [ "specs.#{Gem.marshal_version}", "prerelease_specs.#{Gem.marshal_version}", "latest_specs.#{Gem.marshal_version}" ]

  class SpecsError < StandardError; end

  DEFAULT_URI = 'http://production.cf.rubygems.org/'
  DEFAULT_TO = File.join(Gem.user_home, '.gem', 'mirror')

  RUBY = 'ruby'

  def self.specs_files_for(version = Gem.marshal_version)
    ["specs.#{version}", "prerelease_specs.#{version}", "latest_specs.#{version}"]
  end

  def initialize(from = DEFAULT_URI, to = DEFAULT_TO, parallelism = nil, retries = nil, skiperror = nil, hashdir = false, index_version: nil, specs_files: nil)
    @from, @to, @hashdir = from, to, hashdir
    @skiperror = skiperror.nil? ? true : skiperror
    if specs_files
      self.specs_files = specs_files
      @index_version = index_version if index_version
    else
      @index_version = index_version || Gem.marshal_version
      @specs_files = self.class.specs_files_for(@index_version)
    end
    @fetcher = Fetcher.new :retries => retries, :skiperror => skiperror
    @pool = Pool.new(parallelism || 10)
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

  def specs_files
    @specs_files.dup
  end

  def specs_files=(files)
    @specs_files = Array(files).dup
    version = @specs_files.first.to_s[/\Aspecs\.(.+)\z/, 1]
    @index_version = version if version
  end

  attr_reader :index_version

  def index_version=(version)
    @index_version = version
    @specs_files = self.class.specs_files_for(version)
  end

  def marshal_version
    @index_version || Gem.marshal_version
  end

  # Fetch and unpack the complete specs set before publishing any of it.
  # Readers therefore keep seeing the previous set until every file in the
  # new set has been fetched, unpacked, and validated.
  def update_specs
    files = specs_files
    staging = Dir.mktmpdir("rubygems-mirror-specs-#{Process.pid}-", @to)
    failures = []

    files.each do |sf|
      sfz = "#{sf}.gz"
      staged_specz = File.join(staging, sfz)

      begin
        @fetcher.fetch(from(sfz), staged_specz)
        raise SpecsError, "unable to fetch #{sfz}" unless File.file?(staged_specz)

        data = Gem::Util.gunzip(File.binread(staged_specz))
        specs = Marshal.load(data)
        raise SpecsError, "invalid specs data in #{sf}" unless specs.is_a?(Array)

        File.binwrite(File.join(staging, sf), data)
        yield sf if block_given?
      rescue StandardError => e
        failures << [sf, e]
      end
    end

    if failures.empty?
      publish_specs(staging, files)
      true
    elsif @skiperror
      false
    else
      raise failures.first.last
    end
  ensure
    FileUtils.rm_rf(staging) if staging
  end

  def all_gems?
    ENV["RUBYGEMS_MIRROR_ONLY_LATEST"].to_s.upcase != "TRUE"
  end

  def gems
    gems = []

    specs_snapshot.each do |sf, path|
      begin
        specs = Marshal.load(File.binread(path))
      rescue StandardError => e
        raise SpecsError, "unable to read confirmed specs #{sf}: #{e.message}"
      end

      raise SpecsError, "invalid specs data in #{sf}" unless specs.is_a?(Array)

      gems += specs
    end

    if all_gems?
      gems.map! do |name, ver, plat|
        # If the platform is ruby, it is not in the gem name
        "#{name}-#{ver}#{"-#{plat}" unless plat == RUBY}.gem"
      end
    else
      latest_gems = {}

      gems.each do |name, ver, plat|
        next if ver.prerelease?
        next unless plat == RUBY
        latest_gems[name] = ver
      end

      gems = latest_gems.map do |name, ver|
        "#{name}-#{ver}.gem"
      end
    end

    gems
  end

  def existing_gems
    path = to(*hash_glob('gems', '*.gem'))

    Dir.glob(path, File::FNM_DOTMATCH).entries.map { |f| File.basename(f) }
  end

  def existing_gemspecs
    path = to(*hash_glob("quick/Marshal.#{marshal_version}", '*.rz'))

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
          path = to("quick/Marshal.#{marshal_version}", hash(g_spec))

          @fetcher.fetch(from("quick/Marshal.#{marshal_version}", g_spec), path)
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

  def specs_snapshot
    files = specs_files
    snapshot = complete_specs_snapshot(files)
    return snapshot if snapshot

    update_specs

    snapshot = complete_specs_snapshot(files) || legacy_specs_snapshot
    return snapshot if snapshot

    raise SpecsError, "no complete specs set is available"
  end

  def complete_specs_snapshot(files)
    return nil unless files.all? { |sf| File.file?(to(sf)) }

    files.map { |sf| [sf, to(sf)] }
  end

  def legacy_specs_snapshot
    versions = Dir.glob(to('specs.*')).map { |path| File.basename(path) }
    versions.reject! { |name| name.end_with?('.gz') }
    versions.map! { |name| name.sub(/\Aspecs\./, '') }

    versions.sort_by { |version| File.mtime(to("specs.#{version}")) }.reverse!
    versions.each do |version|
      snapshot = complete_specs_snapshot(self.class.specs_files_for(version))
      return snapshot if snapshot
    end

    nil
  end

  def publish_specs(staging, files)
    backups = {}

    files.each do |sf|
      [sf, "#{sf}.gz"].each do |name|
        target = to(name)
        next unless File.exist?(target)

        backup = "#{target}.bak-#{Process.pid}-#{rand(1 << 32)}"
        FileUtils.cp(target, backup)
        backups[target] = backup
      end
    end

    begin
      files.each do |sf|
        replace_file(File.join(staging, sf), to(sf))
        replace_file(File.join(staging, "#{sf}.gz"), to("#{sf}.gz"))
      end
    rescue StandardError
      backups.each do |target, backup|
        FileUtils.cp(backup, target) if File.exist?(backup)
      end
      raise
    ensure
      backups.each_value { |backup| FileUtils.rm_f(backup) }
    end
  end

  def replace_file(source, target)
    FileUtils.mkdir_p(File.dirname(target))
    temporary = "#{target}.tmp-#{Process.pid}-#{rand(1 << 32)}"

    FileUtils.cp(source, temporary)
    File.rename(temporary, target)
  ensure
    FileUtils.rm_f(temporary) if temporary
  end
end

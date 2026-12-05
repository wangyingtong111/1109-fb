require 'rubygems'
require 'fileutils'
require 'digest'
require 'rubygems/mirror/version'
require 'rubygems/util'

class Gem::Mirror
  autoload :Fetcher, 'rubygems/mirror/fetcher'
  autoload :Pool, 'rubygems/mirror/pool'

  # A physical copy of an artifact in one of the supported layouts.
  class Candidate
    attr_reader :name, :layout, :relative_path, :absolute_path, :reason

    def initialize(name, layout, relative_path, absolute_path, verified, reason = nil)
      @name = name
      @layout = layout
      @relative_path = relative_path
      @absolute_path = absolute_path
      @verified = verified
      @reason = reason
    end

    def exists?
      File.file?(@absolute_path)
    end
    alias path absolute_path

    def verified?
      @verified
    end
    alias complete? verified?
    alias confirmed? verified?

    def flat?
      @layout == :flat
    end

    def sharded?
      @layout == :hashed
    end
    alias layer layout

    def status
      verified? ? 'confirmed' : 'unverified'
    end

    def to_h
      {
        name: @name,
        layout: @layout,
        relative_path: @relative_path,
        path: @absolute_path,
        verified: verified?,
        status: status,
        reason: @reason
      }
    end
  end

  # An inventory entry. It remains usable anywhere a gem name was previously
  # expected, while also describing which candidate was selected.
  class Artifact < String
    attr_reader :name, :candidates, :selected, :migration_state, :completion_reason_code

    def initialize(name, candidates, selected, migration_state, completion_reason_code = nil)
      super(name)
      @name = name
      @candidates = candidates
      @selected = selected
      @migration_state = migration_state
      @completion_reason_code = completion_reason_code
    end

    def path
      @selected.relative_path
    end
    alias relative_path path
    alias effective_path path

    def source
      @selected.layout
    end
    alias layout source

    def source_layer
      source == :hashed ? :sharded : source
    end

    def current_source
      source_layer.to_s
    end

    def absolute_path
      @selected.absolute_path
    end
    alias full_path absolute_path
    alias current_path absolute_path
    alias location absolute_path

    def candidate_paths
      @candidates.map(&:absolute_path)
    end

    def valid_candidate_paths
      @candidates.select(&:verified?).map(&:absolute_path)
    end

    def confirmed_candidates
      @candidates.select(&:verified?)
    end

    def unverified_candidates
      @candidates.reject(&:verified?)
    end

    def flat_candidates
      @candidates.select(&:flat?)
    end

    def sharded_candidates
      @candidates.select(&:sharded?)
    end

    def confirmed_flat
      flat_candidates.find(&:verified?)
    end

    def confirmed_sharded
      sharded_candidates.find(&:verified?)
    end

    def unverified_sharded
      sharded_candidates.reject(&:verified?).first
    end

    def complete?
      @selected.verified?
    end
    alias verified? complete?

    def needs_completion?
      confirmed_sharded.nil?
    end
    alias completion_required? needs_completion?

    def migrated?
      @selected.sharded?
    end

    def serving_old_layer?
      @selected.flat?
    end

    def status
      @migration_state
    end

    def pending_reason
      completion_reason
    end

    def completion_reason
      completion_explanation
    end

    def completion_explanation
      return nil unless needs_completion?
      if unverified_sharded
        "new sharded copy #{unverified_sharded.relative_path} for #{@name} failed verification; " \
          "serving #{@selected.relative_path}"
      else
        "no verified sharded copy at #{Gem::Mirror.shard_path(@name)} for #{@name}; " \
          "serving #{@selected.relative_path}"
      end
    end

    def reclaimable_duplicates
      return [] unless confirmed_sharded
      flat_candidates.select(&:verified?)
    end

    def delete_paths
      @candidates.select(&:exists?).map(&:absolute_path)
    end

    def to_h
      {
        name: @name,
        migration_state: @migration_state,
        source_layer: source_layer,
        current_source: current_source,
        current_path: absolute_path,
        migrated: migrated?,
        completion_required: needs_completion?,
        completion_reason: completion_reason,
        completion_reason_code: @completion_reason_code,
        completion_explanation: completion_explanation,
        candidates: @candidates.map(&:to_h),
        valid_candidate_paths: valid_candidate_paths,
        reclaimable_paths: reclaimable_duplicates.map(&:absolute_path)
      }
    end

    def to_str
      @name
    end
  end

  # A read-only inventory snapshot for one scan. Array compatibility preserves
  # the long-standing `existing_gems` interface.
  class Inventory < Array
    attr_reader :gems_root, :scanned_layers

    def initialize(entries, gems_root, scanned_layers)
      super(entries)
      @gems_root = gems_root
      @scanned_layers = scanned_layers
    end

    def entries
      self
    end

    def names
      map(&:name)
    end

    def confirmed_names
      select(&:complete?).map(&:name)
    end

    def confirmed
      Inventory.new(select(&:complete?), @gems_root, @scanned_layers)
    end

    def entry_for(name)
      find { |entry| entry.name == name }
    end

    def [](index, *rest)
      return entry_for(index) if index.is_a?(String)
      super(index, *rest)
    end

    def completions
      select(&:needs_completion?)
    end

    def reclaim_candidates
      flat_map(&:reclaimable_duplicates)
    end

    def to_h
      {
        gems_root: @gems_root,
        layers: @scanned_layers,
        entries: map(&:to_h)
      }
    end
  end

  # One sharded copy that must be fetched before an artifact can switch
  # layouts.
  class MigrationCompletion
    attr_reader :entry, :name, :target_relative_path, :target_path, :reason

    def initialize(entry, gems_root)
      @entry = entry
      @name = entry.name
      @target_relative_path = Gem::Mirror.shard_path(entry.name)
      @target_path = File.join(gems_root, @target_relative_path)
      @reason = entry.completion_reason
    end

    def to_h
      {
        name: @name,
        target_relative_path: @target_relative_path,
        target_path: @target_path,
        reason: @reason
      }
    end
  end

  # A plan bound to one inventory snapshot. A later scan produces a new plan.
  class MigrationPlan
    attr_reader :inventory, :desired_names

    def initialize(inventory, desired = nil)
      @inventory = inventory
      @desired_names = desired && desired.map(&:to_s)
    end

    def entries
      @inventory.entries
    end

    def entry_for(name)
      @inventory.entry_for(name)
    end
    alias for entry_for

    def completions
      @inventory.completions.map { |entry| MigrationCompletion.new(entry, @inventory.gems_root) }
    end

    def reclaim
      @inventory.reclaim_candidates
    end

    def index_removals
      return [] unless @desired_names
      entries.reject { |entry| @desired_names.include?(entry.name) }.flat_map(&:candidates)
    end

    def to_h
      {
        gems_root: @inventory.gems_root,
        desired: @desired_names,
        completions: completions.map(&:to_h),
        reclaim: reclaim.map(&:to_h),
        index_removals: index_removals.map(&:to_h)
      }
    end
  end

  MIGRATION_MARKER_DIR = '.mirror-migration'

  SPECS_FILES = [ "specs.#{Gem.marshal_version}", "prerelease_specs.#{Gem.marshal_version}", "latest_specs.#{Gem.marshal_version}" ]

  DEFAULT_URI = 'http://production.cf.rubygems.org/'
  DEFAULT_TO = File.join(Gem.user_home, '.gem', 'mirror')

  RUBY = 'ruby'

  def self.shard_path(path)
    File.join(path[0], path[0, 2], path)
  end

  def initialize(from = DEFAULT_URI, to = DEFAULT_TO, parallelism = nil, retries = nil, skiperror = nil, hashdir = false, migration_option = nil, migration: nil, verifier: nil, **options)
    explicit_migration = false
    if migration_option.is_a?(Hash)
      options = migration_option
      explicit_migration = options.has_key?(:migration) || options.has_key?(:migrate)
      migration = options.has_key?(:migration) ? options[:migration] : options[:migrate]
      verifier ||= options[:verifier]
    else
      explicit_migration = !migration_option.nil? || !migration.nil?
    end

    @from, @to, @hashdir = from, to, hashdir
    migration = migration_option if migration.nil? && !migration_option.is_a?(Hash)
    @migration = explicit_migration ? !!migration : !!hashdir
    @verifier = verifier
    @fetcher = Fetcher.new :retries => retries, :skiperror => skiperror
    @pool = Pool.new(parallelism || 10)
  end

  attr_reader :verifier

  def migration_enabled?
    @migration
  end

  def from(*args)
    File.join(@from, *args)
  end

  def hash(path)
    return path.relative_path if path.is_a?(Artifact)
    @hashdir ? self.class.shard_path(path) : path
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

  def gems
    gems = []

    SPECS_FILES.each do |sf|
      path = to(sf)
      update_specs unless File.exist?(path)

      gems += Marshal.load(File.binread(path))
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
    @gems_inventory = scan_inventory('gems', '.gem')
    @gems_inventory.confirmed
  end

  def existing_gemspecs
    @gemspec_inventory = scan_inventory("quick/Marshal.#{Gem.marshal_version}", '.rz')
    @gemspec_inventory.confirmed
  end

  def gems_to_fetch
    remote = gems
    known = existing_gems.map(&:name)
    remote.reject { |g| known.include?(g) }
  end

  def gemspecs_to_fetch
    remote = gems.map { |g| "#{g}spec.rz" }
    known = existing_gemspecs.map(&:name)
    remote.reject { |g| known.include?(g) }
  end

  def gems_to_delete
    remote = gems
    existing_gems.reject { |artifact| remote.include?(artifact.name) }
  end

  def inventory
    @gems_inventory || scan_inventory('gems', '.gem')
  end

  def migration_inventory
    @gems_inventory = scan_inventory('gems', '.gem')
  end

  def migration_plan(desired = nil)
    MigrationPlan.new(migration_inventory, desired)
  end

  def artifact(name)
    inventory.find { |entry| entry.name == name }
  end

  def artifact_path(name)
    entry = artifact(name)
    entry ? entry.path : hash(name)
  end

  def artifact_absolute_path(name)
    entry = artifact(name)
    entry ? entry.absolute_path : to('gems', hash(name))
  end

  def completion_reason_for(name)
    entry = artifact(name)
    entry && entry.completion_reason
  end

  def complete_migration(name)
    mark_sharded_verified(name, 'gems')
    @gems_inventory = scan_inventory('gems', '.gem')
    artifact(name)
  end

  def complete_migrations
    plan = migration_plan
    plan.completions.each do |completion|
      @pool.job do
        path = completion.target_path
        File.delete(path) if File.exist?(path)
        result = @fetcher.fetch(from('gems', completion.name), path)
        if result && File.file?(path)
          mark_sharded_verified(completion.name, 'gems')
        end
        yield if block_given?
      end
    end

    @pool.run_til_done
    @gems_inventory = scan_inventory('gems', '.gem')
    plan
  end

  def reclaim_duplicates
    plan = migration_plan
    plan.reclaim.each do |candidate|
      @pool.job do
        File.delete(candidate.absolute_path)
        yield if block_given?
      end
    end

    @pool.run_til_done
    @gems_inventory = scan_inventory('gems', '.gem')
    plan
  end

  def update_gems
    gems_to_fetch.each do |g|
      @pool.job do
        path = to('gems', hash(g))

        @fetcher.fetch(from('gems', g), path)
        mark_sharded_verified(g, 'gems') if @hashdir && File.file?(path)
        yield if block_given?
      end
    end

    if all_gems?
      gemspecs_to_fetch.each do |g_spec|
        @pool.job do
          path = to("quick/Marshal.#{Gem.marshal_version}", hash(g_spec))

          @fetcher.fetch(from("quick/Marshal.#{Gem.marshal_version}", g_spec), path)
          mark_sharded_verified(g_spec, "quick/Marshal.#{Gem.marshal_version}") if @hashdir && File.file?(path)
          yield if block_given?
        end
      end
    end

    @pool.run_til_done
  end

  def delete_gems
    gems_to_delete.each do |g|
      @pool.job do
        paths = g.candidates.select(&:exists?).map(&:absolute_path)
        paths = [to('gems', hash(g))] if paths.empty?

        paths.each { |path| File.delete(path) }

        File.delete(migration_marker(g.name)) rescue nil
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

  def inventory_layouts
    return [:flat, :hashed] if @migration
    @hashdir ? [:hashed] : [:flat]
  end

  def scan_inventory(segment, suffix)
    files = {}
    inventory_layouts.each do |layout|
      scan_layout(segment, suffix, layout).each do |name, candidates|
        (files[name] ||= {}).merge!(candidates)
      end
    end

    entries = files.keys.sort.map do |name|
      candidates = []
      flat = files[name][:flat]
      hashed = files[name][:hashed]

      if flat
        verified = confirm_candidate(:flat, flat, name, !hashed.nil?)
        candidates << Candidate.new(name, :flat, name, flat, verified)
      end

      if hashed
        verified = confirm_candidate(:hashed, hashed, name, !flat.nil?)
        reason = verified ? nil : :sharded_copy_not_verified
        candidates << Candidate.new(name, :hashed, hash(name), hashed, verified, reason)
      end

      selected, state, reason = select_candidate(name, candidates, flat, hashed)
      Artifact.new(name, candidates, selected, state, reason)
    end

    Inventory.new(entries, to(segment), inventory_layouts)
  end

  def scan_layout(segment, suffix, layout)
    base = to(segment)
    pattern = layout == :flat ? File.join(base, "*#{suffix}") : File.join(base, '**', "*#{suffix}")
    expected_base = File.join(base, '')

    Dir.glob(pattern, File::FNM_DOTMATCH).each_with_object({}) do |file, found|
      next unless File.file?(file)

      name = File.basename(file)
      relative = file.start_with?(expected_base) ? file[expected_base.length..-1] : file
      relative = relative.tr('\\', '/')

      if layout == :hashed
        next unless relative == hash(name).tr('\\', '/')
      end

      (found[name] ||= {})[layout] = file
    end
  end

  def select_candidate(name, candidates, flat, hashed)
    confirmed = candidates.select(&:verified?)

    if (sharded = confirmed.find(&:sharded?))
      return [sharded, flat ? :switched_duplicate : :sharded_only, flat ? :duplicate_cleanup : nil]
    end

    if (flat_candidate = confirmed.find(&:flat?))
      reason = hashed ? :sharded_copy_not_verified : :sharded_copy_missing
      return [flat_candidate, hashed ? :migration_blocked : :flat_only, reason]
    end

    if flat
      return [candidates.find(&:flat?), :incomplete, :flat_copy_not_verified]
    end

    if hashed
      return [candidates.find(&:sharded?), :incomplete, :sharded_copy_not_verified]
    end

    raise ArgumentError, "No candidate for #{name}"
  end

  def confirm_candidate(layout, path, name, duplicate)
    if @verifier
      !!@verifier.call(path, name)
    elsif layout == :flat
      true
    else
      !duplicate || sharded_verified?(name, path)
    end
  rescue StandardError
    false
  end

  def migration_marker(name)
    to(MIGRATION_MARKER_DIR, 'verified', name)
  end

  def sharded_verified?(name, path)
    marker = migration_marker(name)
    return false unless File.file?(marker)

    target, digest = File.read(marker).lines.map(&:strip)
    return false unless target == path && digest

    Digest::SHA256.file(path).hexdigest == digest
  end

  def mark_sharded_verified(name, segment = 'gems')
    path = migration_marker(name)
    target = to(segment, hash(name))
    return false unless File.file?(target)

    FileUtils.mkdir_p(File.dirname(path))
    File.write(path, "#{target}\n#{Digest::SHA256.file(target).hexdigest}\n")
    true
  end
end

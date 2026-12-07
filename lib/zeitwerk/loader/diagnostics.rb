# frozen_string_literal: true

# A diagnostics view of the constant sources that participate in a setup
# round.
#
# The view is a snapshot. It can be kept after the loader is reloaded, and it
# never evaluates source files while it is being built.
class Zeitwerk::Loader::Diagnostics
  # One physical file or directory that may provide a constant path.
  class Candidate
    #: String
    attr_reader :cpath

    # Absolute path of the file or directory.
    #
    #: String
    attr_reader :path

    #: Symbol
    attr_reader :type

    # Absolute path of the root directory that contains this candidate.
    #
    #: String
    attr_reader :root_dir

    #: Module
    attr_reader :root_namespace

    #: String
    attr_reader :root_namespace_name

    # Namespace class or module where the constant would be registered. It is
    # nil for root directories, which are sources of a root namespace rather
    # than constants registered in another namespace.
    #
    #: Module?
    attr_reader :namespace

    # Constant path of the namespace where the constant would be registered.
    #
    #: String?
    attr_reader :namespace_cpath

    #: Symbol?
    attr_reader :cname

    # One of :selected, :shadowed, :promoted, :collapsed, or :pending.
    #
    #: Symbol
    attr_reader :state

    #: Symbol?
    attr_reader :provider

    #: Zeitwerk::Loader::Diagnostics::Source?
    attr_reader :shadowed_by

    #: bool
    attr_reader :collapsed

    #: String?
    attr_reader :promoted_to

    #: bool
    attr_reader :awaiting_external

    # Position of the root directory in the setup order.
    #
    #: Integer
    attr_reader :root_order

    #: (cpath: String, path: String, type: Symbol, root_dir: String, root_namespace: Module, root_namespace_name: String, namespace: Module?, namespace_cpath: String?, cname: Symbol?, state: Symbol, provider: Symbol?, shadowed_by: Zeitwerk::Loader::Diagnostics::Source?, collapsed: bool, promoted_to: String?, awaiting_external: bool, root_order: Integer) -> void
    def initialize(cpath:, path:, type:, root_dir:, root_namespace:, root_namespace_name:, namespace:, namespace_cpath:, cname:, state:, provider:, shadowed_by:, collapsed:, promoted_to:, awaiting_external:, root_order:)
      @cpath              = cpath
      @path               = path
      @type               = type
      @root_dir           = root_dir
      @root_namespace     = root_namespace
      @root_namespace_name = root_namespace_name
      @namespace          = namespace
      @namespace_cpath    = namespace_cpath
      @cname              = cname
      @state              = state
      @provider           = provider
      @shadowed_by        = shadowed_by
      @collapsed          = collapsed
      @promoted_to        = promoted_to
      @awaiting_external  = awaiting_external
      @root_order         = root_order
      freeze
    end

    #: () -> bool
    def selected?
      state == :selected
    end

    #: () -> bool
    def shadowed?
      state == :shadowed
    end

    #: () -> bool
    def promoted?
      state == :promoted
    end

    #: () -> bool
    def collapsed?
      collapsed
    end

    #: () -> Hash[Symbol, top]
    def to_h
      {
        cpath:               cpath,
        path:                path,
        type:                type,
        root_dir:            root_dir,
        root_namespace:      root_namespace,
        root_namespace_name: root_namespace_name,
        namespace:           namespace,
        namespace_cpath:     namespace_cpath,
        cname:               cname,
        state:               state,
        provider:            provider,
        shadowed_by:         shadowed_by&.to_h,
        collapsed:           collapsed,
        promoted_to:         promoted_to,
        awaiting_external:   awaiting_external,
        root_order:          root_order
      }
    end
  end

  # The currently visible registration for a constant path.
  class Source
    #: String
    attr_reader :cpath

    # :autoload, :loaded, or :definition.
    #
    #: Symbol
    attr_reader :kind

    # Autoload path, loaded file, or location file.
    #
    #: String?
    attr_reader :path

    # Source location, when Ruby reports one.
    #
    #: String?
    attr_reader :location

    # Loader that owns the registration, if any. Raw autoloads registered
    # directly in Ruby and already-defined constants have no owner here.
    #
    #: Zeitwerk::Loader?
    attr_reader :loader

    # :self, :other_loader, or :external.
    #
    #: Symbol
    attr_reader :provider

    #: String?
    attr_reader :namespace_cpath

    #: Module?
    attr_reader :namespace

    #: Symbol?
    attr_reader :cname

    #: (cpath: String, kind: Symbol, path: String?, location: String?, loader: Zeitwerk::Loader?, provider: Symbol, namespace_cpath: String?, namespace: Module?, cname: Symbol?) -> void
    def initialize(cpath:, kind:, path:, location:, loader:, provider:, namespace_cpath:, namespace:, cname:)
      @cpath           = cpath
      @kind            = kind
      @path            = path
      @location        = location
      @loader          = loader
      @provider        = provider
      @namespace_cpath = namespace_cpath
      @namespace       = namespace
      @cname           = cname
      freeze
    end

    # Says if the constant is registered as an autoload that has not been
    # evaluated yet.
    #
    #: () -> bool
    def pending?
      kind == :autoload
    end
    alias autoload? pending?

    # Says if the pending registration does not belong to the loader that
    # produced this snapshot.
    #
    #: () -> bool
    def awaiting_external?
      pending? && provider != :self
    end

    #: () -> Hash[Symbol, top]
    def to_h
      {
        cpath:           cpath,
        kind:            kind,
        path:            path,
        location:        location,
        loader:          loader,
        provider:        provider,
        namespace_cpath: namespace_cpath,
        namespace:       namespace,
        cname:           cname,
        pending:         pending?,
        autoload:        pending?,
        awaiting_external: awaiting_external?
      }
    end
  end

  # All candidates and the visible source for one constant path.
  class Report
    #: String
    attr_reader :cpath

    #: String?
    attr_reader :namespace_cpath

    #: Module?
    attr_reader :namespace

    #: Array[Zeitwerk::Loader::Diagnostics::Candidate]
    attr_reader :candidates

    #: Zeitwerk::Loader::Diagnostics::Source?
    attr_reader :source
    alias visible source

    #: (cpath: String, namespace_cpath: String?, namespace: Module?, candidates: Array[Zeitwerk::Loader::Diagnostics::Candidate], source: Zeitwerk::Loader::Diagnostics::Source?) -> void
    def initialize(cpath:, namespace_cpath:, namespace:, candidates:, source:)
      @cpath           = cpath
      @namespace_cpath = namespace_cpath
      @namespace       = namespace
      @candidates      = candidates.freeze
      @source          = source
      freeze
    end

    # Returns the candidate whose path is the visible source, if any. The
    # visible source may be external to all the candidates, in which case this
    # method returns nil.
    #
    #: () -> Zeitwerk::Loader::Diagnostics::Candidate?
    def selected_candidate
      return unless source&.path

      candidates.find do |candidate|
        candidate.path == source.path &&
          candidate.type == (source.kind == :autoload ? source_type(source.path) : :file)
      end
    end

    #: () -> Array[Zeitwerk::Loader::Diagnostics::Candidate]
    def shadowed_candidates
      selected = selected_candidate
      candidates.reject { |candidate| candidate.equal?(selected) }
    end

    #: () -> bool
    def awaiting_external?
      source&.awaiting_external? || false
    end

    #: () -> Symbol?
    def provider
      source&.provider
    end

    #: () -> Hash[Symbol, top]
    def to_h
      {
        cpath:           cpath,
        namespace_cpath: namespace_cpath,
        namespace:       namespace,
        source:          source&.to_h,
        candidates:      candidates.map(&:to_h),
        awaiting_external: awaiting_external?
      }
    end

    private

    #: (String) -> Symbol
    def source_type(path)
      File.directory?(path) ? :directory : :file
    end
  end

  #: Zeitwerk::Loader
  attr_reader :loader

  #: Array[Hash[Symbol, top]]
  attr_reader :roots

  #: Hash[String, Zeitwerk::Loader::Diagnostics::Report]
  attr_reader :reports

  #: Array[Zeitwerk::Loader::Diagnostics::Candidate]
  attr_reader :candidates

  #: (loader: Zeitwerk::Loader, roots: Array[Hash[Symbol, top]], reports: Hash[String, Zeitwerk::Loader::Diagnostics::Report], candidates: Array[Zeitwerk::Loader::Diagnostics::Candidate]) -> void
  def initialize(loader:, roots:, reports:, candidates:)
    @loader     = loader
    @roots      = roots.freeze
    @reports    = reports.freeze
    @candidates = candidates.freeze
  end

  #: (String) -> Zeitwerk::Loader::Diagnostics::Report?
  def [](cpath)
    reports[cpath]
  end

  #: (String) -> Array[Zeitwerk::Loader::Diagnostics::Candidate]
  def candidates_for(cpath)
    report = reports[cpath]
    report ? report.candidates : []
  end

  #: (String) -> Zeitwerk::Loader::Diagnostics::Source?
  def source(cpath)
    reports[cpath]&.source
  end
  alias visible source

  #: () -> Array[Zeitwerk::Loader::Diagnostics::Report]
  def awaiting_external
    reports.values.select(&:awaiting_external?)
  end

  #: () { (String, Zeitwerk::Loader::Diagnostics::Report) -> void } -> void
  def each(&block)
    reports.each(&block)
  end

  #: () -> Hash[Symbol, top]
  def to_h
    {
      roots:      roots,
      reports:    reports.transform_values(&:to_h),
      candidates: candidates.map(&:to_h)
    }
  end
end

# The implementation is a module so that it can access the loader's internal
# tree walk and configuration directly, while keeping this file self-contained.
module Zeitwerk::Loader::DiagnosticsMethods
  # Returns a diagnostic snapshot of constant candidates and their current
  # registrations. The optional argument returns just the report for one
  # constant path.
  #
  # This method performs a read-only directory walk. It does not evaluate
  # autoloads or require candidate files.
  #
  #: (?String) -> Zeitwerk::Loader::Diagnostics | Zeitwerk::Loader::Diagnostics::Report?
  def diagnostics(cpath = nil)
    snapshot = build_diagnostics_snapshot
    cpath ? snapshot[cpath] : snapshot
  end
  alias_method :all_constant_sources, :diagnostics
  alias_method :constant_sources, :diagnostics

  private

  #: () -> Zeitwerk::Loader::Diagnostics
  def build_diagnostics_snapshot
    candidates = collect_diagnostic_candidates
    candidates_by_cpath = candidates.group_by(&:cpath)

    reports = {}
    candidates_by_cpath.each do |cpath, cpath_candidates|
      namespace_cpath, namespace = namespace_for_diagnostics(cpath, cpath_candidates)
      source = visible_source_for_diagnostics(cpath, namespace_cpath, namespace, cpath_candidates)
      reports[cpath] = build_diagnostic_report(cpath, namespace_cpath, namespace, cpath_candidates, source)
    end

    roots = []
    actual_roots.each_with_index do |(root_dir, root_namespace), order|
      roots << {
        order:             order,
        path:              root_dir,
        namespace:         root_namespace,
        namespace_name:    real_mod_name(root_namespace),
        candidates_count:  candidates.count { |candidate| candidate.root_dir == root_dir }
      }.freeze
    end

    Zeitwerk::Loader::Diagnostics.new(
      loader: self,
      roots: roots,
      reports: reports,
      candidates: candidates
    )
  end

  #: () -> Array[Zeitwerk::Loader::Diagnostics::Candidate]
  def collect_diagnostic_candidates
    candidates = []

    actual_roots.each_with_index do |(root_dir, root_namespace), root_order|
      root_namespace_name = real_mod_name(root_namespace)
      candidates << diagnostic_candidate(
        root_dir,
        root_namespace_name,
        :directory,
        root_dir,
        root_namespace,
        root_namespace_name,
        root_order,
        false
      )

      queue = [[root_dir, root_namespace_name]]

      while (dir, cpath = queue.shift)
        prefix = cpath == 'Object' ? '' : cpath + '::'

        @fs.ls(dir, collapse: false) do |basename, abspath, ftype|
          if ftype == :file
            candidate_cpath = if basename == @nsfile
              cpath
            else
              basename.delete_suffix!('.rb')
              "#{prefix}#{cname_for(basename, abspath)}"
            end

            candidates << diagnostic_candidate(
              abspath,
              candidate_cpath,
              :file,
              root_dir,
              root_namespace,
              root_namespace_name,
              root_order,
              false
            )
          elsif collapse?(abspath)
            candidates << diagnostic_candidate(
              abspath,
              cpath,
              :directory,
              root_dir,
              root_namespace,
              root_namespace_name,
              root_order,
              true
            )
            queue.unshift([abspath, cpath])
          else
            candidate_cpath = "#{prefix}#{cname_for(basename, abspath)}"
            candidates << diagnostic_candidate(
              abspath,
              candidate_cpath,
              :directory,
              root_dir,
              root_namespace,
              root_namespace_name,
              root_order,
              false
            )
            queue.push([abspath, candidate_cpath])
          end
        end
      end
    end

    candidates.freeze
  end

  #: (String, String, Symbol, String, Module, String, Integer, bool) -> Zeitwerk::Loader::Diagnostics::Candidate
  def diagnostic_candidate(path, cpath, type, root_dir, root_namespace, root_namespace_name, root_order, collapsed)
    namespace_cpath, namespace, cname = diagnostic_registration_target(cpath, root_namespace, root_namespace_name)

    unless diagnostic_promoted_paths.key?(path)
      return Zeitwerk::Loader::Diagnostics::Candidate.new(
        cpath:               cpath,
        path:                path,
        type:                type,
        root_dir:            root_dir,
        root_namespace:      root_namespace,
        root_namespace_name: root_namespace_name,
        namespace:           namespace,
        namespace_cpath:     namespace_cpath,
        cname:               cname,
        state:               collapsed ? :collapsed : :pending,
        provider:            nil,
        shadowed_by:         nil,
        collapsed:           collapsed,
        promoted_to:         nil,
        awaiting_external:   false,
        root_order:          root_order
      )
    end

    Zeitwerk::Loader::Diagnostics::Candidate.new(
      cpath:               cpath,
      path:                path,
      type:                type,
      root_dir:            root_dir,
      root_namespace:      root_namespace,
      root_namespace_name: root_namespace_name,
      namespace:           namespace,
      namespace_cpath:     namespace_cpath,
      cname:               cname,
      state:               :promoted,
      provider:            nil,
      shadowed_by:         nil,
      collapsed:           collapsed,
      promoted_to:         diagnostic_promoted_paths[path],
      awaiting_external:   false,
      root_order:          root_order
    )
  end

  #: (String, Module, String) -> [String?, Module?, Symbol?]
  def diagnostic_registration_target(cpath, root_namespace, root_namespace_name)
    if cpath == root_namespace_name
      return [nil, nil, nil]
    end

    namespace_cpath = if cpath.include?('::')
      cpath.rpartition('::').first
    else
      'Object'
    end

    namespace = diagnostic_resolve_namespace(namespace_cpath, root_namespace, root_namespace_name)
    cname = cpath.rpartition('::').last.to_sym
    [namespace_cpath, namespace, cname]
  end

  #: (String, Module, String) -> Module?
  def diagnostic_resolve_namespace(namespace_cpath, root_namespace, root_namespace_name)
    return Object if namespace_cpath == 'Object'

    segments = if root_namespace_name == 'Object'
      namespace_cpath.split('::')
    elsif namespace_cpath == root_namespace_name
      []
    else
      prefix = root_namespace_name + '::'
      return unless namespace_cpath.start_with?(prefix)
      namespace_cpath.delete_prefix(prefix).split('::')
    end

    mod = root_namespace_name == 'Object' ? Object : root_namespace

    segments.each do |segment|
      cname = segment.to_sym

      # A pending autoload belongs to an external owner or to another loader.
      # Resolving it here would evaluate source code, which diagnostics must
      # never do.
      return if mod.autoload?(cname, false)
      return unless mod.const_defined?(cname, false)

      value = mod.const_get(cname, false)
      return unless value.is_a?(Module)

      mod = value
    end

    mod
  end

  #: (String, Array[Zeitwerk::Loader::Diagnostics::Candidate]) -> [String?, Module?]
  def namespace_for_diagnostics(cpath, candidates)
    candidates.each do |candidate|
      next unless candidate.namespace_cpath

      return [candidate.namespace_cpath, candidate.namespace] if candidate.namespace
    end

    [candidates.first.namespace_cpath, candidates.first.namespace]
  end

  #: (String, String?, Module?, Array[Zeitwerk::Loader::Diagnostics::Candidate]) -> Zeitwerk::Loader::Diagnostics::Source?
  def visible_source_for_diagnostics(cpath, namespace_cpath, namespace, candidates)
    return unless namespace && namespace_cpath

    cref = Zeitwerk::Cref.new(namespace, cpath.rpartition('::').last.to_sym)

    if autoload_path = cref.autoload?
      if autoloads.key?(autoload_path)
        loader = self
        provider = :self
      elsif loader = Zeitwerk::Registry.autoloads.registered?(autoload_path)
        provider = loader == self ? :self : :other_loader
      else
        loader = nil
        provider = :external
      end

      return Zeitwerk::Loader::Diagnostics::Source.new(
        cpath:           cpath,
        kind:            :autoload,
        path:            autoload_path,
        location:        nil,
        loader:          loader,
        provider:        provider,
        namespace_cpath: namespace_cpath,
        namespace:       namespace,
        cname:           cref.cname
      )
    end

    return unless cref.defined?

    loaded_file = diagnostic_to_unload[cpath]
    if loaded_file
      return Zeitwerk::Loader::Diagnostics::Source.new(
        cpath:           cpath,
        kind:            :loaded,
        path:            loaded_file,
        location:        cref.location,
        loader:          self,
        provider:        :self,
        namespace_cpath: namespace_cpath,
        namespace:       namespace,
        cname:           cref.cname
      )
    end

    location = cref.location
    location_file = location&.rpartition(':')&.first

    Zeitwerk::Loader::Diagnostics::Source.new(
      cpath:           cpath,
      kind:            :definition,
      path:            location_file,
      location:        location,
      loader:          nil,
      provider:        :external,
      namespace_cpath: namespace_cpath,
      namespace:       namespace,
      cname:           cref.cname
    )
  end

  #: () -> Hash[String, String]
  def diagnostic_to_unload
    to_unload.each_with_object({}) do |(file, cref), files|
      files[cref.path] = file
    end
  end

  #: () -> Hash[String, String]
  def diagnostic_promoted_paths
    @promoted_namespaces
  end

  #: (String, String?, Module?, Array[Zeitwerk::Loader::Diagnostics::Candidate], Zeitwerk::Loader::Diagnostics::Source?) -> Zeitwerk::Loader::Diagnostics::Report
  def build_diagnostic_report(cpath, namespace_cpath, namespace, candidates, source)
    source_path = source&.path
    source_type = source && (source.kind == :autoload ? (@fs.dir?(source.path) ? :directory : :file) : :file)

    candidate_records = candidates.map do |candidate|
      selected = source_path && candidate.path == source_path && candidate.type == source_type
      promoted_to = diagnostic_promoted_paths[candidate.path]
      provider = source&.provider
      state = if selected
        :selected
      elsif promoted_to
        :promoted
      elsif candidate.collapsed
        :collapsed
      elsif source
        :shadowed
      else
        :pending
      end
      shadowed_by = selected ? nil : source

      Zeitwerk::Loader::Diagnostics::Candidate.new(
        cpath:               candidate.cpath,
        path:                candidate.path,
        type:                candidate.type,
        root_dir:            candidate.root_dir,
        root_namespace:      candidate.root_namespace,
        root_namespace_name: candidate.root_namespace_name,
        namespace:           candidate.namespace,
        namespace_cpath:     candidate.namespace_cpath,
        cname:               candidate.cname,
        state:               state,
        provider:            provider,
        shadowed_by:         shadowed_by,
        collapsed:           candidate.collapsed,
        promoted_to:         promoted_to,
        awaiting_external:   source&.awaiting_external? || false,
        root_order:          candidate.root_order
      )
    end

    Zeitwerk::Loader::Diagnostics::Report.new(
      cpath:           cpath,
      namespace_cpath: namespace_cpath,
      namespace:       namespace,
      candidates:      candidate_records,
      source:          source
    )
  end
end

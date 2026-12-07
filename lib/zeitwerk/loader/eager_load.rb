# frozen_string_literal: true

module Zeitwerk::Loader::EagerLoad
  # Eager loads all files in the root directories, recursively. Files do not
  # need to be in `$LOAD_PATH`, absolute file names are used.
  #
  # Ignored files are not eager loaded. You can opt-out specifically in specific
  # files and directories with `do_not_eager_load`, and that can be overridden
  # passing `force: true`.
  #
  #: (?force: boolish) -> void
  def eager_load(force: false)
    mutex.synchronize do
      break if @eager_loaded
      raise Zeitwerk::SetupRequired unless @setup

      log { 'eager load start' }

      actual_roots.each do |root_dir, root_namespace|
        actual_eager_load_dir(root_dir, root_namespace, force: force)
      end

      autoloaded_dirs.each do |autoloaded_dir|
        Zeitwerk::Registry.autoloads.unregister(autoloaded_dir)
      end
      autoloaded_dirs.clear

      @eager_loaded = true

      log { 'eager load end' }
    end
  end

  #: (String | Pathname) -> void
  def eager_load_dir(path)
    raise Zeitwerk::SetupRequired unless @setup

    abspath = File.expand_path(path)

    raise Zeitwerk::Error.new("#{abspath} is not a directory") unless @fs.dir?(abspath)

    root_namespace, paths = locate_managed_dir(abspath)

    return if root_namespace.nil?

    raise Zeitwerk::Error.new("I do not manage #{abspath}") if root_namespace == :unmanaged

    return if excluded_from_eager_load?(abspath)

    return if @eager_loaded

    namespace = root_namespace
    paths.reverse_each do |basename, dir|
      cname = cname_for(basename, dir)
      # Can happen if there are no Ruby files. This is not an error condition,
      # the directory is actually managed. Could have Ruby files later.
      return unless namespace.const_defined?(cname, false)
      namespace = namespace.const_get(cname, false)
    end

    # A shortcircuiting test depends on the invocation of this method. Please
    # keep them in sync if refactored.
    actual_eager_load_dir(abspath, namespace)
  end

  # Eager loads a given Ruby file, or all the Ruby files in a given directory
  # (recursively). This is a file system-based interface, complementary to the
  # regular eager load: it lets you load a subtree that opted out of it with
  # `do_not_eager_load` at some later point, without having to eager load the
  # rest of the project or to call `setup` again.
  #
  # Unlike `eager_load_dir`, eager load exclusions are honored only for the
  # ancestors used to reach the argument; the argument itself and its contents
  # are loaded regardless of `do_not_eager_load`. This is why the method is able
  # to activate an optional part of the project on demand. Ignored paths remain
  # impossible to load, they are out of the reach of the loader.
  #
  # Since this is a file system-based interface, eager load exclusions are
  # interpreted according to the actual physical location. In a namespace
  # spread over several physical directories, only the physical directory you
  # pass gets loaded, the others stay autoloadable.
  #
  #: (String | Pathname) -> void
  def eager_load_path(path)
    raise Zeitwerk::SetupRequired unless @setup

    abspath = File.expand_path(path)

    raise Zeitwerk::Error.new("#{abspath} does not exist") unless File.exist?(abspath)

    if @fs.dir?(abspath)
      root_namespace, ancestor_paths = locate_managed_dir(abspath, force: true)

      return if root_namespace.nil?

      raise Zeitwerk::Error.new("I do not manage #{abspath}") if root_namespace == :unmanaged

      # The target may be an eager load exclusion whose contents have not had
      # their autoloads set yet. Triggering the namespace autoloads on the way
      # down makes the loader scan those directories. This is why we descend
      # with `const_get` instead of merely checking `const_defined?`.
      namespace = root_namespace
      ancestor_paths.reverse_each do |basename, dir|
        cname = cname_for(basename, dir)
        return unless namespace.const_defined?(cname, false)
        namespace = namespace.const_get(cname, false)
      end

      actual_eager_load_dir(abspath, namespace, force: true)
    else
      raise Zeitwerk::Error.new("#{abspath} is not a Ruby file") unless @fs.rb_extension?(abspath)

      load_file(abspath)
    end
  end

  #: (Module) -> void
  def eager_load_namespace(mod)
    raise Zeitwerk::SetupRequired unless @setup

    unless mod.is_a?(Module)
      raise Zeitwerk::Error, "#{mod.inspect} is not a class or module object"
    end

    return if @eager_loaded

    mod_name = real_mod_name(mod)
    return unless mod_name

    actual_roots.each do |root_dir, root_namespace|
      if Object.equal?(mod)
        # A shortcircuiting test depends on the invocation of this method.
        # Please keep them in sync if refactored.
        actual_eager_load_dir(root_dir, root_namespace)
      elsif root_namespace.equal?(Object)
        eager_load_child_namespace(mod, mod_name, root_dir, root_namespace)
      else
        root_namespace_name = real_mod_name(root_namespace)
        if root_namespace_name.start_with?(mod_name + '::')
          actual_eager_load_dir(root_dir, root_namespace)
        elsif mod_name == root_namespace_name
          actual_eager_load_dir(root_dir, root_namespace)
        elsif mod_name.start_with?(root_namespace_name + '::')
          eager_load_child_namespace(mod, mod_name, root_dir, root_namespace)
        else
          # Unrelated constant hierarchies, do nothing.
        end
      end
    end
  end

  # Loads the given Ruby file.
  #
  # Raises if the argument is ignored, shadowed, or not managed by the receiver.
  #
  # The method is implemented as `constantize` for files, in a sense, to be able
  # to descend orderly and make sure the file is loadable.
  #
  #: (String | Pathname) -> void
  def load_file(path)
    abspath = File.expand_path(path)

    raise Zeitwerk::Error.new("#{abspath} does not exist") unless File.exist?(abspath)
    raise Zeitwerk::Error.new("#{abspath} is not a Ruby file") if !@fs.rb_extension?(abspath)
    raise Zeitwerk::Error.new("#{abspath} is ignored") if ignored_path?(abspath)

    file_basename = File.basename(abspath)
    raise Zeitwerk::Error.new("#{abspath} is ignored") if @fs.hidden?(file_basename)

    root_namespace = nil
    paths = []

    @fs.walk_up(File.dirname(abspath)) do |dir|
      raise Zeitwerk::Error.new("#{abspath} is ignored") if ignored_path?(dir)

      break if root_namespace = roots[dir]

      basename = File.basename(dir)
      raise Zeitwerk::Error.new("#{abspath} is ignored") if @fs.hidden?(basename)

      paths << [basename, dir] unless collapse?(dir)
    end

    raise Zeitwerk::Error.new("I do not manage #{abspath}") unless root_namespace

    namespace = root_namespace
    paths.reverse_each do |basename, dir|
      cname = cname_for(basename, dir)
      namespace = namespace.const_get(cname, false)
    end

    if file_basename == @nsfile
      namespace
    elsif shadowed_file?(abspath)
      raise Zeitwerk::Error.new("#{abspath} is shadowed")
    else
      cname = cname_for(file_basename.delete_suffix('.rb'), abspath)
      namespace.const_get(cname, false)
    end
  end

  # The caller is responsible for making sure `namespace` is the namespace that
  # corresponds to `dir`.
  #
  #: (String, Module, ?force: boolish) -> void
  private def actual_eager_load_dir(dir, namespace, force: false)
    honour_exclusions = !force
    return if honour_exclusions && excluded_from_eager_load?(dir)

    log { "eager load directory #{dir} start" }

    queue = [[dir, namespace]]
    while (current_dir, namespace = queue.shift)
      @fs.ls(current_dir, collapse: false) do |basename, abspath, ftype|
        next if honour_exclusions && eager_load_exclusions.member?(abspath)

        if ftype == :file
          if (cref = autoloads[abspath])
            cref.get
          end
        elsif collapse?(abspath)
          queue << [abspath, namespace]
        else
          cname = cname_for(basename, abspath)
          queue << [abspath, namespace.const_get(cname, false)]
        end
      end
    end

    log { "eager load directory #{dir} end" }
  end

  # Walks up from the given directory looking for its root namespace, collecting
  # the non-collapsed ancestor segments needed to descend back to it.
  #
  # The first element of the result is one of:
  #
  #   - The root namespace, if a managed root directory is found.
  #   - The symbol `:unmanaged`, if the walk reaches the file system without
  #     finding a managed root. The caller is expected to raise in that case.
  #   - `nil`, if an ignored path, a hidden directory, or an eager load
  #     exclusion makes the directory out of reach. The caller is expected to
  #     return silently.
  #
  # Eager load exclusions are interpreted against the actual physical locations
  # visited during the walk. By default, an excluded ancestor (including the
  # argument itself) makes the walk return early. When `force` is true, the
  # argument is allowed to be excluded, since the point of an on-demand load is
  # precisely to activate such a subtree; its ancestors still have to be
  # reachable.
  #
  #: (String, ?force: boolish) -> [Module | Symbol | nil, Array[[String, String]]]
  private def locate_managed_dir(dir, force: false)
    paths = []
    root_namespace = nil

    @fs.walk_up(dir) do |current_dir|
      return [nil, paths] if ignored_path?(current_dir)

      # With `force`, the target itself may be excluded; its ancestors may not.
      return [nil, paths] if eager_load_exclusions.member?(current_dir) && !(force && current_dir == dir)

      break if root_namespace = roots[current_dir]

      basename = File.basename(current_dir)
      return [nil, paths] if @fs.hidden?(basename)

      paths << [basename, current_dir] unless collapse?(current_dir)
    end

    [root_namespace || :unmanaged, paths]
  end

  # In order to invoke this method, the caller has to ensure `child` is a
  # strict namespace descendant of `root_namespace`.
  #
  #: (Module, String, String, Module) -> void
  private def eager_load_child_namespace(child, child_name, root_dir, root_namespace)
    suffix = child_name
    unless root_namespace.equal?(Object)
      suffix = suffix.delete_prefix(real_mod_name(root_namespace) + '::')
    end

    # These directories are at the same namespace level, there may be more if
    # we find collapsed ones. As we scan, we look for matches for the first
    # segment, and store them in `next_dirs`. If there are any, we look for
    # the next segments in those matches. Repeat.
    #
    # If we exhaust the search locating directories that match all segments,
    # we just need to eager load those ones.
    dirs = [root_dir]
    next_dirs = []

    suffix.split('::').each do |segment|
      while (dir = dirs.shift)
        @fs.ls(dir) do |basename, abspath, ftype|
          if ftype == :directory && segment == cname_for(basename, abspath).to_s
            next_dirs << abspath
          end
        end
      end

      return if next_dirs.empty?

      dirs.replace(next_dirs)
      next_dirs.clear
    end

    dirs.each do |dir|
      actual_eager_load_dir(dir, child)
    end
  end
end

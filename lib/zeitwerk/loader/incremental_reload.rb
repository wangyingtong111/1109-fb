# frozen_string_literal: true

require 'set'

module Zeitwerk::Loader::IncrementalReload
  # Reloads only the constants changed by the caller, together with the
  # constants that depend on them according to `dependencies`.
  #
  # `paths` are the absolute paths of the changed files, or their expected
  # constant paths. Every one of them has to be a regular Ruby file managed by
  # this loader that has been loaded. Directories and namespaces are not
  # supported here, the regular full reload is the safe option for them.
  #
  # `dependencies` is a map from constant path to the constant paths it
  # depends on:
  #
  #   { "Reader" => ["Schema"], "Meter" => [] }
  #
  # meaning that `Reader` has to be reloaded whenever `Schema` changes. The
  # closure is computed in reverse, so a constant is reloaded if it is one of
  # the changed constants or if it transitively depends on one of them.
  #
  # Dependencies may live in different root directories of the same loader.
  # If they form a cycle, every constant in the cycle is reloaded together;
  # there is no need for a special file order because the affected constants
  # are all removed before their autoloads are set again.
  #
  # Constants outside of that closure are left untouched. In particular, their
  # objects, `on_load` and `on_unload` callbacks, and stored references remain
  # valid.
  #
  #: (Array[String] | String, dependencies: Hash[String, Array[String]]) -> void ! Zeitwerk::Error
  private def incremental_reload(paths, dependencies)
    mutex.synchronize do
      raise ReloadingDisabledError unless reloading_enabled?
      raise SetupRequired unless @setup

      reverse_dependencies = build_reverse_dependencies(dependencies)

      affected_cpaths = Set.new
      frontier = Array(paths).map { |path| cpath_for_changed_path(path) }

      until frontier.empty?
        cpath = frontier.pop
        next unless affected_cpaths.add?(cpath)

        frontier.concat(reverse_dependencies.fetch(cpath, []))
      end

      # Only constants actually loaded have bookkeeping in `to_unload`. An
      # entry that is still waiting in `autoloads` picks up the new file
      # contents on its own when it is eventually referenced, it does not need
      # to be touched.
      affected_refs = affected_cpaths.filter_map do |cpath|
        entry = to_unload.find { |_file, cref| cref.path == cpath }
        entry&.then { |file, cref| [file, cref] }
      end

      return if affected_refs.empty?

      # Refuse before changing any state. Incremental reload can only tear down
      # individual regular files; a namespace owns descendant constants whose
      # reload requires the regular full reload machinery.
      affected_refs.each do |file, _cref|
        unless @fs.rb_extension?(file)
          raise Zeitwerk::Error,
            "incremental reload only supports regular files, #{file} is a namespace; please call reload instead"
        end
      end

      affected_files = Set.new

      affected_refs.each do |file, cref|
        unless on_unload_callbacks.empty?
          begin
            value = cref.get
          rescue ::NameError
            # The constant may have been removed by hand, or its autoload may
            # have failed. Nothing to pass to the callbacks in that case.
          else
            run_on_unload_callbacks(cref, value, file)
          end
        end

        unload_cref(cref)
        affected_files.add(file)

        to_unload.delete(file)
        autoloads.delete(file)
        Zeitwerk::Registry.autoloads.unregister(file)
      end

      unless affected_files.empty?
        # See the explanation about bootsnap in `__unload`.
        $LOADED_FEATURES.reject! { |file| affected_files.member?(file) }
      end

      # Everything affected was removed first, so redefining the autoloads does
      # not depend on the order in which the caller listed the dependencies.
      affected_refs.each do |file, cref|
        define_autoload(cref, file)
      end

      log { "incremental reload reloaded #{affected_refs.map { |_file, cref| cref.path }.inspect}" }
    end
  end

  # Inverts the caller-provided dependency map. Given
  #
  #   { "Reader" => ["Schema"] }
  #
  # it returns
  #
  #   { "Schema" => ["Reader"] }
  #
  # so the closure expansion can walk from a changed constant to everything
  # that depends on it.
  #
  #: (Hash[String, Array[String]]) -> Hash[String, Array[String]]
  private def build_reverse_dependencies(dependencies)
    reverse_dependencies = Hash.new { |hash, key| hash[key] = [] }

    dependencies.each do |cpath, deps|
      validate_manifest_cpath(cpath)
      Array(deps).each do |dep|
        validate_manifest_cpath(dep)
        reverse_dependencies[dep] << cpath
      end
    end

    reverse_dependencies
  end

  #: (String) -> void ! Zeitwerk::Error
  private def validate_manifest_cpath(cpath)
    unless cpath.is_a?(String)
      raise TypeError, 'dependency manifest entries must be constant path strings'
    end

    @cpv.validate!(cpath)
  end

  # Resolves a changed file path or a constant path given by the caller to the
  # constant path the loader expects for it.
  #
  #: (String) -> String ! Zeitwerk::Error
  private def cpath_for_changed_path(path)
    abspath = File.expand_path(path)

    if @fs.rb_extension?(abspath) || @fs.dir?(abspath)
      cpath = cpath_expected_at(abspath)
      raise Zeitwerk::Error, "I do not manage #{abspath}" unless cpath
      cpath
    else
      validate_manifest_cpath(path)
      path.delete_prefix('::')
    end
  end
end

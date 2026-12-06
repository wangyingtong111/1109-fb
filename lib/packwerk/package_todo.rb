# typed: strict
# frozen_string_literal: true

require "yaml"

module Packwerk
  class PackageTodo
    #: String
    NEW_FORMAT = "new"

    #: String
    LEGACY_FORMAT = "legacy"

    #: String
    DEFAULT_FORMAT = NEW_FORMAT

    #: type package_name = String
    #: type constant_name = String
    #: type file_path = String
    #: type violation_type = String
    #: type file_entries = Hash[file_path, Array[violation_type]]
    #: type constant_entry = Hash[String, file_entries]
    #: type entry = Hash[constant_name, constant_entry]
    #: type entries = Hash[package_name, entry]
    #: type raw_entries = Hash[package_name, Hash[constant_name, Hash[String, untyped]]]

    #: (Packwerk::Package package, String path, ?format: String) -> void
    def initialize(package, path, format: DEFAULT_FORMAT)
      @package = package
      @path = path
      @format = format
      @new_entries = {} #: entries
      @old_entries = nil #: entries?
    end

    #: (Packwerk::Reference reference, violation_type: String) -> bool
    def listed?(reference, violation_type:)
      entries_for_constant = old_entries.dig(reference.constant.package.name, reference.constant.name)
      return false unless entries_for_constant

      violation_types_for_file = entries_for_constant.fetch("files", {})[reference.relative_path]
      return false unless violation_types_for_file

      violation_types_for_file.include?(violation_type)
    end

    #: (Packwerk::Reference reference, String violation_type) -> bool
    def add_entries(reference, violation_type)
      package_violations = new_entries.fetch(reference.constant.package.name, {})
      entries_for_constant = package_violations[reference.constant.name] ||= {}
      files = entries_for_constant["files"] ||= {}
      file_entries = files[reference.relative_path.to_s] ||= []
      file_entries << violation_type

      new_entries[reference.constant.package.name] = package_violations
      listed?(reference, violation_type: violation_type)
    end

    #: (Set[String] for_files) -> bool
    def stale_violations?(for_files)
      prepare_entries_for_dump

      old_entries.any? do |package, violations|
        files = for_files + deleted_files_for(package)
        violations_for_files = package_violations_for(violations, files: files)

        # We `next false` because if we cannot find existing violations for `for_files` within
        # the `package_todo.yml` file, then there are no violations that
        # can be considered stale.
        next false if violations_for_files.empty?

        stale_violation_for_package?(package, violations: violations_for_files)
      end
    end

    #: -> void
    def dump
      if new_entries.empty?
        delete_if_exists
      else
        prepare_entries_for_dump
        message = <<~MESSAGE
          # This file contains a list of dependencies that are not part of the long term plan for the
          # '#{@package.name}' package.
          # We should generally work to reduce this list over time.
          #
          # You can regenerate this file using the following command:
          #
          # bin/packwerk update-todo
        MESSAGE
        File.open(@path, "w") do |f|
          f.write(message)
          f.write(entries_for_dump.to_yaml)
        end
      end
    end

    #: -> void
    def delete_if_exists
      File.delete(@path) if File.exist?(@path)
    end

    private

    #: entries
    attr_reader(:new_entries)

    #: (String package) -> Array[String]
    def deleted_files_for(package)
      old_files = old_entries.fetch(package, {}).values.flat_map { |violation| violation.fetch("files").keys }
      new_files = new_entries.fetch(package, {}).values.flat_map { |violation| violation.fetch("files").keys }
      old_files - new_files
    end

    #: (String package, violations: entry) -> bool
    def stale_violation_for_package?(package, violations:)
      violations.any? do |constant_name, entries_for_constant|
        entries_for_constant.fetch("files").any? do |file, violation_types|
          # If there are no NEW entries that match the old entries `for_files`,
          # new_entries is from the list of violations we get when we check this file.
          # If this list is empty, we also must have stale violations.
          new_violation_types = new_entries.dig(package, constant_name, "files", file) || []
          (violation_types - new_violation_types).any?
        end
      end
    end

    #: (entry package_violations, files: Set[String]) -> entry
    def package_violations_for(package_violations, files:)
      {}.tap do |package_violations_for_files|
        package_violations_for_files = package_violations_for_files #: as entry

        package_violations.each do |constant_name, entries_for_constant|
          files_for_constant = entries_for_constant.fetch("files").select do |file, _violation_types|
            files.include?(file)
          end
          next if files_for_constant.none?

          package_violations_for_files[constant_name] = { "files" => files_for_constant }
        end
      end
    end

    #: -> void
    def prepare_entries_for_dump
      new_entries.each do |package_name, package_violations|
        package_violations.each do |_, entries_for_constant|
          files = entries_for_constant.fetch("files")
          files.each_value do |violation_types|
            violation_types.sort!
            violation_types.uniq!
          end
          entries_for_constant["files"] = files.sort.to_h
        end
        new_entries[package_name] = package_violations.sort.to_h
      end

      @new_entries = new_entries.sort.to_h
    end

    #: -> Hash[package_name, untyped]
    def entries_for_dump
      if @format == LEGACY_FORMAT
        legacy_entries_for_dump
      else
        new_entries
      end
    end

    #: -> Hash[package_name, Hash[constant_name, Hash[String, Array[String]]]]
    def legacy_entries_for_dump
      new_entries.each_with_object({}) do |(package_name, package_violations), legacy_entries|
        legacy_entries[package_name] = package_violations.each_with_object({}) do |(constant_name, entries_for_constant), legacy_package|
          files = entries_for_constant.fetch("files")
          legacy_package[constant_name] = {
            "violations" => files.values.flatten.uniq.sort,
            "files" => files.keys.sort,
          }
        end
      end
    end

    #: -> entries
    def old_entries
      @old_entries ||= normalize_entries(load_yaml_file(@path))
    end

    #: (raw_entries raw_entries) -> entries
    def normalize_entries(raw_entries)
      raw_entries.each_with_object({}) do |(package_name, package_violations), normalized_entries|
        normalized_entries[package_name] = package_violations.each_with_object({}) do |(constant_name, entries_for_constant), normalized_package|
          normalized_package[constant_name] = { "files" => normalize_file_entries(entries_for_constant) }
        end
      end
    end

    #: (Hash[String, untyped] entries_for_constant) -> file_entries
    def normalize_file_entries(entries_for_constant)
      files = entries_for_constant["files"]

      if files.is_a?(Hash)
        files.each_with_object({}) do |(file, violation_types), normalized|
          normalized[file] = Array(violation_types)
        end
      else
        # The legacy format lists violation types and files separately.
        # Every listed file is associated with every listed violation type.
        violation_types = Array(entries_for_constant["violations"])
        Array(files).each_with_object({}) do |file, normalized|
          normalized[file] = violation_types.dup
        end
      end
    end

    #: (String path) -> raw_entries
    def load_yaml_file(path)
      File.exist?(path) && YAML.load_file(path) || {}
    rescue Psych::Exception
      {}
    end
  end
end

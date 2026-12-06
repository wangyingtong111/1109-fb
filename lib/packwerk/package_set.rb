# typed: strict
# frozen_string_literal: true

require "pathname"
require "bundler"

module Packwerk
  #: type path_spec = String | Array[String]

  # A set of {Packwerk::Package}s as well as methods to parse packages from the filesystem.
  #: [Elem = Package]
  class PackageSet
    include Enumerable

    PACKAGE_CONFIG_FILENAME = "package.yml"

    class << self
      #: (String root_path, ?package_pathspec: path_spec?) -> PackageSet
      def load_all_from(root_path, package_pathspec: nil)
        package_paths = package_paths(root_path, package_pathspec || "**")

        packages = packages_from_paths(root_path, package_paths)

        create_root_package_if_none_in(packages)

        new(packages)
      end

      # Builds a new {PackageSet} view that additionally contains the packages found at
      # `package_pathspec`. Packages already part of `package_set` are kept as-is, so the
      # returned view is an explicit, incremental update that does not re-parse any other
      # package configuration on disk.
      #
      # @param package_set [PackageSet] the view to extend
      # @param root_path [String] the project root used to resolve package paths
      # @param package_pathspec [path_spec] the location(s) of the newly introduced package(s)
      #
      # @return [PackageSet] an independent view containing the original and new packages
      #: (PackageSet package_set, String root_path, path_spec package_pathspec) -> PackageSet
      def load_from(package_set, root_path, package_pathspec)
        existing_packages = package_set.packages.values
        existing_names = existing_packages.map(&:name).to_set

        new_packages = packages_from_paths(root_path, package_paths(root_path, package_pathspec))
          .reject { |package| existing_names.include?(package.name) }

        new(existing_packages + new_packages)
      end

      #: (String root_path, Array[Pathname] package_paths) -> Array[Package]
      def packages_from_paths(root_path, package_paths)
        package_paths.map do |path|
          root_relative = path.dirname.relative_path_from(root_path)
          Package.new(name: root_relative.to_s, config: YAML.load_file(path, fallback: nil))
        end
      end

      #: (String root_path, path_spec package_pathspec, ?path_spec? exclude_pathspec) -> Array[Pathname]
      def package_paths(root_path, package_pathspec, exclude_pathspec = [])
        exclude_pathspec = Array(exclude_pathspec).dup
          .push(Bundler.bundle_path.join("**").to_s)
          .map { |glob| File.expand_path(glob) }

        glob_patterns = Array(package_pathspec).map do |pathspec|
          File.join(root_path, pathspec, PACKAGE_CONFIG_FILENAME)
        end

        Dir.glob(glob_patterns)
          .map { |path| Pathname.new(path).cleanpath }
          .reject { |path| exclude_path?(exclude_pathspec, path) }
      end

      private

      #: (Array[Package] packages) -> void
      def create_root_package_if_none_in(packages)
        return if packages.any?(&:root?)

        packages << Package.new(name: Package::ROOT_PACKAGE_NAME, config: nil)
      end

      #: (Array[String] globs, Pathname path) -> bool
      def exclude_path?(globs, path)
        globs.any? do |glob|
          path.realpath.fnmatch(glob, File::FNM_EXTGLOB)
        end
      end
    end

    #: Hash[String, Package]
    attr_reader :packages

    #: (Array[Package] packages) -> void
    def initialize(packages)
      # We want to match more specific paths first
      sorted_packages = packages.sort_by { |package| -package.name.length }
      packages = sorted_packages.each_with_object({}) { |package, hash| hash[package.name] = package }
      @packages = packages #: Hash[String, Package]
      @package_from_path = {} #: Hash[String, Package?]
    end

    # @override
    #: { (Package arg0) -> untyped } -> untyped
    def each(&blk)
      packages.values.each(&blk)
    end

    #: (String name) -> Package?
    def fetch(name)
      packages[name]
    end

    #: ((Pathname | String) file_path) -> Package
    def package_from_path(file_path)
      path_string = file_path.to_s
      @package_from_path[path_string] ||= packages.values.find { |package| package.package_path?(path_string) } #: as !nil
    end
  end
end

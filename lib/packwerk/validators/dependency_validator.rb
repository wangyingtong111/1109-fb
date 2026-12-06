# typed: strict
# frozen_string_literal: true

require "pathname"
require "yaml"

module Packwerk
  module Validators
    class DependencyValidator
      include Validator

      # Optional comparison inputs for a pre-release dependency check.
      #
      # +changed_package_paths+ identifies package.yml files touched by the
      # change under evaluation. +outdated_todo+ is a parsed package_todo.yml
      # from the baseline; it lets us tell declarations that existed before
      # from ones that are new or point elsewhere now.
      #: (PackageSet package_set, Configuration configuration, ?changed_package_paths: Array[Pathname]?, ?outdated_todo: Hash[untyped, untyped]?) -> Validator::Result
      def call(package_set, configuration, changed_package_paths: nil, outdated_todo: nil)
        results = [
          check_package_manifest_syntax(configuration),
          check_acyclic_graph(package_set, changed_package_paths: changed_package_paths, outdated_todo: outdated_todo),
          check_valid_package_dependencies(configuration),
        ]

        merge_results(results)
      end

      # @override
      #: -> Array[String]
      def permitted_keys
        [
          "enforce_dependencies",
          "dependencies",
        ]
      end

      private

      #: (Configuration configuration) -> Validator::Result
      def check_package_manifest_syntax(configuration)
        errors = []

        valid_settings = [true, false, "strict"]
        package_manifests_settings_for(configuration, "enforce_dependencies").each do |config, setting|
          next if setting.nil?

          unless valid_settings.include?(setting)
            errors << "\tInvalid 'enforce_dependencies' option: #{setting.inspect} in #{config.inspect}"
          end
        end

        package_manifests_settings_for(configuration, "dependencies").each do |config, setting|
          next if setting.nil?

          unless setting.is_a?(Array)
            errors << "\tInvalid 'dependencies' option: #{setting.inspect} in #{config.inspect}"
          end
        end

        if errors.empty?
          Validator::Result.new(ok: true)
        else
          merge_results(
            errors.map { |error| Validator::Result.new(ok: false, error_value: error) },
            separator: "\n",
            before_errors: "Malformed syntax in the following manifests:\n\n",
            after_errors: "\n",
          )
        end
      end

      #: (PackageSet package_set, ?changed_package_paths: Array[Pathname]?, ?outdated_todo: Hash[untyped, untyped]?) -> Validator::Result
      def check_acyclic_graph(package_set, changed_package_paths: nil, outdated_todo: nil)
        nodes = package_set.each_with_object({}) { |package, hash| hash[package.name] = package }
        edges = dependency_edges(nodes, package_set)
        report = CycleWitnessReport.new(package_set, nodes, edges, changed_package_paths, outdated_todo)

        return Validator::Result.new(ok: true) if report.acyclic?

        Validator::Result.new(ok: false, error_value: report.error_message)
      end

      #: (Hash[String, Package] nodes, PackageSet package_set) -> Array[CycleWitnessReport::EdgeRecord]
      def dependency_edges(nodes, package_set)
        nodes.flat_map do |from, package|
          package.dependencies.filter_map do |declared|
            target = package_set.fetch(declared)
            next unless target

            CycleWitnessReport::EdgeRecord.new(from: from, to: target.name, declared: declared)
          end
        end
      end

      #: (Configuration configuration) -> Validator::Result
      def check_valid_package_dependencies(configuration)
        packages_dependencies = package_manifests_settings_for(configuration, "dependencies")
          .delete_if { |_, deps| deps.nil? }

        packages_with_invalid_dependencies =
          packages_dependencies.each_with_object([]) do |(package, dependencies), invalid_packages|
            invalid_dependencies = if dependencies.is_a?(Array)
              dependencies.filter { |path| invalid_package_path?(configuration, path) }
            else
              []
            end
            invalid_packages << [package, invalid_dependencies] if invalid_dependencies.any?
          end

        if packages_with_invalid_dependencies.empty?
          Validator::Result.new(ok: true)
        else
          error_locations = packages_with_invalid_dependencies.map do |package, invalid_dependencies|
            package ||= configuration.root_path
            package_path = Pathname.new(package).relative_path_from(configuration.root_path)
            all_invalid_dependencies = invalid_dependencies.map { |d| "  - #{d}" }

            <<~EOS
              \t#{package_path}:
              \t#{all_invalid_dependencies.join("\n\t")}
            EOS
          end

          Validator::Result.new(
            ok: false,
            error_value: "These dependencies do not point to valid packages:\n\n#{error_locations.join("\n")}"
          )
        end
      end

      #: (Configuration configuration, untyped path) -> bool
      def invalid_package_path?(configuration, path)
        # Packages at the root can be implicitly specified as "."
        return false if path == "."

        package_path = File.join(configuration.root_path, path, PackageSet::PACKAGE_CONFIG_FILENAME)
        !File.file?(package_path)
      end

      # Convert the cycles:
      #
      #   [[a, b, c], [b, c]]
      #
      # to the string:
      #
      #   ["a -> b -> c -> a", "b -> c -> b"]
      #: (untyped cycles) -> Array[String]
      def build_cycle_strings(cycles)
        cycles.map do |cycle|
          cycle_strings = cycle.map(&:to_s)
          cycle_strings << cycle.first.to_s
          "\t- #{cycle_strings.join(" → ")}"
        end
      end

      # A declaration is the package.yml entry that actually supplies an edge.
      class Declaration
        #: String
        attr_reader :package

        #: String
        attr_reader :dependency

        #: Pathname
        attr_reader :path

        #: (String package, String dependency, Pathname path) -> void
        def initialize(package, dependency, path)
          @package = package
          @dependency = dependency
          @path = path
          @location = nil #: String?
        end

        #: -> String
        def label
          "#{package} -> #{dependency}"
        end

        #: -> String?
        def location
          @location ||= declaration_location
        end

        private

        #: -> String?
        def declaration_location
          return unless path.file?

          content = path.read
          escaped = Regexp.escape(dependency)
          pattern = /^\s*-\s*"?#{escaped}"?\s*,?\s*$/
          lines = content.lines
          line_index = lines.find_index { |line| line.match?(pattern) }
          return unless line_index

          line = line_index + 1
          column = lines[line_index].index(dependency).to_i + 1
          "#{path}:#{line}:#{column}"
        end
      end

      # The complete cycle witness report.
      class CycleWitnessReport
        #: type edge_record = EdgeRecord

        EdgeRecord = Struct.new(:from, :to, :declared, keyword_init: true)

        Cycle = Struct.new(:members, keyword_init: true) do
          #: -> String
          def canonical_name
            members.sort.join("|")
          end
        end

        Entry = Struct.new(:cycle, :path, :declarations, :change_reason, :changed_edge, keyword_init: true)

        #: (PackageSet package_set, Hash[String, Package] nodes, Array[EdgeRecord] edges, Array[Pathname]? changed_package_paths, Hash[untyped, untyped]? outdated_todo) -> void
        def initialize(package_set, nodes, edges, changed_package_paths, outdated_todo)
          @package_set = package_set
          @nodes = nodes
          @edges = edges
          @changed_package_paths = changed_package_paths
          @outdated_todo = outdated_todo
          @adjacency = adjacency(edges)
          @graph = Graph.new(@adjacency)
          @previous_adjacency = outdated_todo && outdated_adjacency
          @previous_graph = @previous_adjacency && Graph.new(@previous_adjacency)
          @previous_members = @previous_graph ? @previous_graph.cycles.map { |cycle| cycle.map(&:to_s) } : []
          @details = nil
          @unchanged = nil
        end

        #: -> bool
        def acyclic?
          @graph.acyclic?
        end

        #: -> Array[Entry]
        def details
          build_report
          @details
        end

        #: -> Array[Cycle]
        def unchanged_cycles
          build_report
          @unchanged
        end

        #: -> String
        def error_message
          details = self.details
          unchanged = unchanged_cycles

          lines = ["Expected the package dependency graph to be acyclic, but it contains circular dependencies:"]

          if details.empty?
            lines << ""
            lines << "No new or changed cycle was found in this change set."
          end

          details.each_with_index do |entry, index|
            lines << ""
            lines << "#{index + 1}. #{entry.path.join(" → ")}"
            lines << "   packages: #{entry.cycle.members.join(", ")}"
            lines << "   changed: #{entry.change_reason}"
            lines << "   declarations:"
            entry.declarations.each do |declaration|
              lines << "     - #{declaration.label}"
              lines << "       #{declaration.location}" unless declaration.location.nil?
            end
          end

          unless unchanged.empty?
            lines << ""
            lines << "Existing unchanged cycles (observed, not part of the requested change):"
            unchanged.each { |cycle| lines << "  - #{cycle.members.join(", ")}" }
          end

          lines.join("\n")
        end

        private

        #: (Array[EdgeRecord] edges) -> Hash[String, Array[String]]
        def adjacency(edges)
          adjacency = {}
          edges.each do |edge|
            (adjacency[edge.from] ||= []) << edge.to
          end
          adjacency.each_value { |targets| targets.sort_by!(&:to_s) }
          adjacency
        end

        #: -> Hash[String, Array[String]]
        def outdated_adjacency
          @nodes.each_with_object({}) do |(name, _package), adjacency|
            dependencies = outdated_dependencies(name)
            adjacency[name] = dependencies.filter_map do |declared|
              @package_set.fetch(declared)&.name
            end
          end
        end

        #: (String package_name) -> Array[String]
        def outdated_dependencies(package_name)
          path = manifest_path(package_name)
          entry = @outdated_todo[path.to_s] ||
            @outdated_todo[path.relative_path_from(@package_set.root_path).to_s]
          config = entry.is_a?(Hash) ? entry["config"] : nil
          dependencies = config.is_a?(Hash) ? config["dependencies"] : nil
          dependencies.is_a?(Array) ? dependencies : []
        end

        def build_report
          return if @details

          @details = []
          @unchanged = []

          @graph.cycles.each do |raw_members|
            members = raw_members.map(&:to_s).sort_by(&:to_s)
            path = witness_path(members)
            reason = change_reason(members, path)

            if include_as_change?(reason)
              @details << Entry.new(
                cycle: Cycle.new(members: members),
                path: path,
                declarations: declarations_for(path),
                change_reason: reason,
                changed_edge: changed_edge_on(path),
              )
            else
              @unchanged << Cycle.new(members: members)
            end
          end
        end

        #: (String reason) -> bool
        def include_as_change?(reason)
          return true if @changed_package_paths.nil? && @outdated_todo.nil?

          reason != "unchanged"
        end

        #: (Array[String] members, Array[String] path) -> String
        def change_reason(members, path)
          return "new" if @changed_package_paths.nil? && @outdated_todo.nil?

          touched = members.any? { |member| declaration_touched?(member) }
          changed = path.each_cons(2).any? { |from, to| edge_changed?(from, to) }
          return "unchanged" unless touched || changed

          existing = @previous_members.any? { |previous| previous.sort_by(&:to_s) == members.sort_by(&:to_s) }
          existing ? "changed" : "new"
        end

        #: (String from, String to) -> bool
        def edge_changed?(from, to)
          return true if declaration_touched?(from)
          return false if @previous_adjacency.nil?

          !Array(@previous_adjacency[from]).include?(to)
        end

        #: (String package_name) -> bool
        def declaration_touched?(package_name)
          return false if @changed_package_paths.nil?

          path = manifest_path(package_name)
          @changed_package_paths.any? do |changed_path|
            File.expand_path(changed_path.to_s) == path.expand_path.to_s
          end
        end

        #: (Array[String] path) -> String?
        def changed_edge_on(path)
          path.each_cons(2).find { |from, to| edge_changed?(from, to) }&.join(" -> ")
        end

        #: (Array[String] members) -> Array[String]
        def witness_path(members)
          start = members.max_by(&:to_s)
          return [start, start] if Array(@adjacency[start]).include?(start)

          find_cycle(start)
        end

        # Deterministic walk through real edges: start at the lexicographically
        # last member, then take the lexicographically first shortest path
        # back to that member.
        #: (String start) -> Array[String]
        def find_cycle(start)
          Array(@adjacency[start]).each do |first|
            next if first == start

            path = shortest_path(first, start)
            return [start] + path if path
          end

          [start, start]
        end

        #: (String from, String to) -> Array[String]?
        def shortest_path(from, to)
          queue = [[from, [from]]]
          seen = { from => true }

          until queue.empty?
            node, path = queue.shift
            Array(@adjacency[node]).each do |target|
              next if seen[target]

              if target == to
                return path + [target]
              end

              seen[target] = true
              queue << [target, path + [target]]
            end
          end

          nil
        end

        #: (Array[String] path) -> Array[Declaration]
        def declarations_for(path)
          path.each_cons(2).map do |from, to|
            edge = @edges.find { |candidate| candidate.from == from && candidate.to == to }
            Declaration.new(
              from,
              edge ? edge.declared : to,
              manifest_path(from)
            )
          end
        end

        #: (String package_name) -> Pathname
        def manifest_path(package_name)
          if package_name == Package::ROOT_PACKAGE_NAME
            @package_set.root_path.join(PackageSet::PACKAGE_CONFIG_FILENAME)
          else
            @package_set.root_path.join(package_name, PackageSet::PACKAGE_CONFIG_FILENAME)
          end
        end
      end
    end
  end
end

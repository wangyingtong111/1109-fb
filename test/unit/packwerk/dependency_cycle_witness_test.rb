# typed: true
# frozen_string_literal: true

require "minitest/autorun"
require "pathname"
require "tmpdir"

require "packwerk"

module Packwerk
  class DependencyCycleWitnessTest < Minitest::Test
    def test_reports_a_real_walkable_path_for_a_component
      with_app do |root|
        dependencies = {
          "a" => ["b", "c"],
          "b" => ["a"],
          "c" => ["a"],
        }
        write_manifests(root, dependencies)

        result = validator.call(package_set(dependencies), configuration(root))

        refute result.ok?
        path = result.error_value[/1\. (.+)$/, 1].split(" → ")
        assert_equal path.first, path.last
        path.each_cons(2) do |from, to|
          assert_includes dependencies.fetch(from), to, "#{from} -> #{to} is not a declared dependency"
        end
        refute_includes path.each_cons(2).map { |from, to| "#{from}->#{to}" }, "b->c"

        graph = Graph.new(dependencies)
        refute_predicate graph, :acyclic?
        assert_equal [["a", "b", "c"]], graph.cycles.map { |cycle| cycle.sort }.sort
      end
    end

    def test_path_and_declarations_do_not_depend_on_registration_order
      with_app do |root|
        dependencies = {
          "b" => ["a"],
          "c" => ["a"],
          "a" => ["c", "b"],
        }
        write_manifests(root, dependencies)

        first = validator.call(package_set(dependencies), configuration(root))
        reversed = validator.call(
          package_set(dependencies.to_a.reverse.to_h { |name, deps| [name, deps.reverse] }),
          configuration(root),
        )

        assert_equal first.error_value, reversed.error_value
      end
    end

    def test_existing_unchanged_cycle_is_listed_without_hiding_new_cycle
      with_app do |root|
        dependencies = {
          "a" => ["b"],
          "b" => ["a"],
          "x" => ["y"],
          "y" => ["x"],
        }
        write_manifests(root, dependencies)

        outdated_todo = {
          root.join("a", "package.yml").to_s => {"config" => {"dependencies" => []}},
          root.join("b", "package.yml").to_s => {"config" => {"dependencies" => []}},
          root.join("x", "package.yml").to_s => {"config" => {"dependencies" => ["y"]}},
          root.join("y", "package.yml").to_s => {"config" => {"dependencies" => ["x"]}},
        }
        changed_paths = [root.join("a", "package.yml"), root.join("b", "package.yml")]

        result = validator.call(
          package_set(dependencies),
          configuration(root),
          changed_package_paths: changed_paths,
          outdated_todo: outdated_todo,
        )

        refute result.ok?
        new_section, unchanged_section = result.error_value.split("Existing unchanged cycles", 2)
        assert_match(/b → a → b/, new_section)
        assert_match(%r{a/package\.yml:\d+}, new_section)
        assert_match(/x, y|y, x/, unchanged_section)
      end
    end

    def test_legacy_member_path_is_still_reported
      with_app do |root|
        dependencies = {
          "components/sales" => ["components/timeline"],
          "components/timeline" => ["components/sales"],
        }
        write_manifests(root, dependencies)

        result = validator.call(package_set(dependencies), configuration(root))

        refute result.ok?
        assert_match %r{components/timeline → components/sales → components/timeline}, result.error_value
        assert_match(/Expected the package dependency graph to be acyclic/, result.error_value)
      end
    end

    def test_acyclic_graph_passes_the_normal_check
      with_app do |root|
        dependencies = {
          "a" => ["b"],
          "b" => ["c"],
          "c" => [],
        }
        write_manifests(root, dependencies)

        result = validator.call(package_set(dependencies), configuration(root))
        assert result.ok?
      end
    end

    private

    def validator
      Validators::DependencyValidator.new
    end

    def configuration(root)
      Configuration.new({}, config_path: root.join("packwerk.yml").to_s)
    end

    def package_set(dependencies)
      packages = dependencies.map do |name, deps|
        Package.new(
          name: name,
          config: {
            "enforce_dependencies" => true,
            "dependencies" => deps,
          },
        )
      end
      PackageSet.new(packages)
    end

    def write_manifests(root, dependencies)
      dependencies.each do |name, deps|
        path = name == "." ? root.join("package.yml") : root.join(name, "package.yml")
        path.dirname.mkpath
        lines = [
          "enforce_dependencies: true",
          "dependencies:",
          *deps.map { |dependency| "  - #{dependency}" },
        ]
        path.write(lines.join("\n") + "\n")
      end
    end

    def with_app
      Dir.mktmpdir do |dir|
        yield Pathname.new(dir)
      end
    end
  end
end

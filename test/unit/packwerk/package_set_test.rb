# typed: true
# frozen_string_literal: true

require "test_helper"

module Packwerk
  class PackageSetTest < Minitest::Test
    include RailsApplicationFixtureHelper

    setup do
      setup_application_fixture
      use_template(:skeleton)
      @package_set = PackageSet.load_all_from(app_dir)
    end

    teardown do
      teardown_application_fixture
    end

    test "#package_from_path returns package instance for a known path" do
      assert_equal("components/timeline", @package_set.package_from_path("components/timeline/something.rb").name)
    end

    test "#package_from_path returns root package for an unpackaged path" do
      assert_equal(".", @package_set.package_from_path("components/unknown/something.rb").name)
    end

    test "#package_from_path returns nested packages" do
      assert_equal(
        "components/timeline/nested",
        @package_set.package_from_path("components/timeline/nested/something.rb").name
      )
    end

    test "#fetch returns a package instance for known package name" do
      assert_equal("components/timeline", @package_set.fetch("components/timeline").name)
    end

    test "#fetch returns nil for unknown package name" do
      assert_nil(@package_set.fetch("components/unknown"))
    end

    test ".package_paths supports a path wildcard" do
      package_paths = PackageSet.package_paths(".", "**")

      assert_includes(package_paths, Pathname.new("components/sales/package.yml"))
      assert_includes(package_paths, Pathname.new("package.yml"))
    end

    test ".package_paths supports a single path as a string" do
      package_paths = PackageSet.package_paths(".", "components/sales")

      assert_equal(package_paths, [Pathname.new("components/sales/package.yml")])
    end

    test ".package_paths supports many paths as an array" do
      package_paths = PackageSet.package_paths(".", ["components/sales", "."])

      assert_equal(
        package_paths,
        [
          Pathname.new("components/sales/package.yml"),
          Pathname.new("package.yml"),
        ]
      )
    end

    test ".package_paths excludes paths inside the gem directory" do
      vendor_package_path = Pathname.new("vendor/cache/gems/example/package.yml")

      package_paths = PackageSet.package_paths(".", "**")
      assert_includes(package_paths, vendor_package_path)

      Bundler.expects(:bundle_path).returns(Rails.root.join("vendor/cache/gems"))
      package_paths = PackageSet.package_paths(".", "**")
      refute_includes(package_paths, vendor_package_path)
    end

    test ".package_paths excludes paths in exclude pathspec" do
      vendor_package_path = Pathname.new("vendor/cache/gems/example/package.yml")

      package_paths = PackageSet.package_paths(".", "**")
      assert_includes(package_paths, vendor_package_path)

      package_paths = PackageSet.package_paths(".", "**", "vendor/*")
      refute_includes(package_paths, vendor_package_path)
    end

    test ".package_paths excludes paths in multiple exclude pathspecs" do
      vendor_package_path = Pathname.new("vendor/cache/gems/example/package.yml")
      sales_package_path = Pathname.new("components/sales/package.yml")

      package_paths = PackageSet.package_paths(".", "**")
      assert_includes(package_paths, vendor_package_path)
      assert_includes(package_paths, sales_package_path)

      package_paths = PackageSet.package_paths(".", "**", ["vendor/*", "components/sales/*"])
      refute_includes(package_paths, vendor_package_path)
      refute_includes(package_paths, sales_package_path)
    end

    test ".package_paths ignores empty excludes" do
      assert_equal(
        PackageSet.package_paths(".", "**"),
        PackageSet.package_paths(".", "**", [])
      )
    end

    test ".load_from returns an independent view that keeps the original package ownership" do
      original_package_set = PackageSet.load_all_from(app_dir)
      write_app_file("outer/inner/package.yml", "enforce_dependencies: true\n")

      original_package_set.package_from_path("outer/inner/a.rb")

      updated_package_set = PackageSet.load_from(original_package_set, app_dir, "outer/inner")

      assert_equal(".", original_package_set.package_from_path("outer/inner/a.rb").name)
      assert_equal(".", original_package_set.package_from_path("outer/inner/b.rb").name)
      assert_equal("outer/inner", updated_package_set.package_from_path("outer/inner/a.rb").name)
      assert_equal("outer/inner", updated_package_set.package_from_path("outer/inner/b.rb").name)
    end

    test ".load_from leaves packages already known to the original view untouched" do
      original_package_set = PackageSet.load_all_from(app_dir)
      timeline_package = original_package_set.fetch("components/timeline")
      write_app_file("outer/inner/package.yml", "enforce_dependencies: true\n")

      assert_nil(original_package_set.fetch("outer/inner"))
      updated_package_set = PackageSet.load_from(original_package_set, app_dir, "outer/inner")

      assert_same(timeline_package, updated_package_set.fetch("components/timeline"))
      assert_equal(".", updated_package_set.fetch(".").name)
      assert_equal("outer/inner", updated_package_set.fetch("outer/inner").name)
    end

    test ".load_from does not re-read packages outside of the explicit pathspec" do
      original_package_set = PackageSet.load_all_from(app_dir)
      write_app_file("outer/inner/package.yml", "enforce_dependencies: true\n")

      PackageSet.expects(:package_paths).with(app_dir, "outer/inner").once.returns(
        [Pathname.new(File.join(app_dir, "outer/inner/package.yml"))]
      )

      updated_package_set = PackageSet.load_from(original_package_set, app_dir, "outer/inner")

      assert_equal("outer/inner", updated_package_set.package_from_path("outer/inner/a.rb").name)
    end
  end
end

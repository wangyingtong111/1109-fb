# frozen_string_literal: true
require_relative 'helper'

module Psych
  class TestSource < TestCase
    def test_multiple_merges_follow_existing_precedence
      yaml = <<~YAML
        defaults1: &defaults1
          mode: same
        defaults2: &defaults2
          mode: same
        merged:
          <<: [*defaults1, *defaults2]
      YAML

      data = Psych.safe_load(yaml, aliases: true, source: true)
      location = data.source("merged", "mode")

      assert_equal "same", data.dig("merged", "mode")
      assert_equal 2, location.line
      assert_equal "defaults1", location.anchor
      refute location.direct?
    end

    def test_local_nil_keeps_its_own_line
      yaml = <<~YAML
        defaults1: &defaults1
          mode: same
        defaults2: &defaults2
          mode: same
        left:
          <<: [*defaults2, *defaults1]
        right:
          <<: [*defaults2, *defaults1]
          mode:
      YAML

      data = Psych.safe_load(yaml, aliases: true, source: true)

      assert_equal ["same", 4], [data.dig("left", "mode"), data.source_line("left", "mode")]
      assert_equal [nil, 9], [data.dig("right", "mode"), data.source_line("right", "mode")]
      assert data.source("right", "mode").direct?
    end

    def test_string_key_that_looks_like_merge_is_still_a_key
      yaml = <<~YAML
        base: &base
          mode: same
        literal:
          !!str '<<': *base
      YAML

      data = Psych.safe_load(yaml, aliases: true, source: true)

      assert_equal({ "<<" => { "mode" => "same" } }, data["literal"])
      assert_equal 4, data.source_line("literal", "<<")
    end

    def test_alias_path_reaches_the_real_definition
      yaml = <<~YAML
        base: &base
          mode: same
        one: &one
          <<: *base
        two: &two
          <<: *one
        merged:
          <<: *two
      YAML

      data = Psych.safe_load(yaml, aliases: true, source: true)
      location = data.source("merged", "mode")

      assert_equal "base", location.anchor
      assert_equal [8, 6, 4, 2], location.path.map(&:line)
      assert_equal %w[two one base], location.aliases
    end

    def test_plain_loading_still_returns_a_hash
      data = Psych.safe_load("x: 3")
      refute_respond_to data, :source
      assert_equal({ "x" => 3 }, data)

      yaml = "a: &a\n  mode: same\nb:\n  <<: *a\n"
      data = Psych.safe_load(yaml, aliases: true, source: false)
      assert_equal Hash, data.class
    end

    def test_source_option_does_not_enable_aliases
      yaml = "a: &a\n  mode: same\nb:\n  <<: *a\n"
      assert_raise(Psych::AliasesNotEnabled) do
        Psych.safe_load(yaml, source: true)
      end
    end
  end
end

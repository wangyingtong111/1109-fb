# frozen_string_literal: true
require_relative 'helper'

module Psych
  class TestCanonicalDump < TestCase
    def build_equivalent_configs
      shared_one = { 'name' => 'primary', 'port' => 8080 }

      first = {
        'service' => {
          'replicas' => 2,
          'endpoints' => [shared_one, shared_one]
        }
      }

      shared_two = { 'port' => 8080, 'name' => 'primary' }

      second = {
        'service' => {
          'endpoints' => [shared_two, shared_two],
          'replicas' => 2
        }
      }

      [first, second]
    end

    def build_aliased_config
      shared = { 'name' => 'primary', 'port' => 8080 }
      {
        'service' => {
          'replicas' => 2,
          'endpoints' => [shared, shared]
        }
      }
    end

    def build_detached_config
      left = { 'name' => 'primary', 'port' => 8080 }
      right = { 'port' => 8080, 'name' => 'primary' }
      {
        'service' => {
          'replicas' => 2,
          'endpoints' => [left, right]
        }
      }
    end

    def test_equivalent_shared_configs_emit_identical_canonical_yaml
      first, second = build_equivalent_configs

      assert_equal Psych.dump(first, sort_keys: true),
                   Psych.dump(second, sort_keys: true)
    end

    def test_canonical_output_sorts_mapping_keys_but_keeps_sequence_order
      first, = build_equivalent_configs
      yaml = Psych.dump(first, sort_keys: true)
      lines = yaml.lines

      assert_operator lines.index("  endpoints:\n"), :<, lines.index("  replicas: 2\n")
      assert_operator lines.index("    name: primary\n"), :<, lines.index("    port: 8080\n")
      assert_include lines, "  - &1\n"
      assert_include lines, "  - *1\n"
    end

    def test_default_dump_keeps_insertion_order
      first, = build_equivalent_configs
      yaml = Psych.dump(first)
      lines = yaml.lines

      assert_operator lines.index("  replicas: 2\n"), :<, lines.index("  endpoints:\n")
      assert_operator lines.index("    name: primary\n"), :<, lines.index("    port: 8080\n")
    end

    def test_alias_and_detached_copy_are_distinguished
      aliased = Psych.dump(build_aliased_config, sort_keys: true)
      detached = Psych.dump(build_detached_config, sort_keys: true)

      refute_equal aliased, detached
      assert_match(/&1/, aliased)
      assert_match(/\*1/, aliased)
      refute_match(/&/, detached)
      refute_match(/\*/, detached)
      assert_equal Psych.unsafe_load(aliased), Psych.unsafe_load(detached)
    end

    def test_canonical_yaml_round_trip_preserves_shared_paths
      yaml = Psych.dump(build_aliased_config, sort_keys: true)
      loaded = Psych.unsafe_load(yaml)
      endpoints = loaded.fetch('service').fetch('endpoints')

      assert_same endpoints.fetch(0), endpoints.fetch(1)
      assert_equal 'primary', endpoints.fetch(0).fetch('name')
    end

    def test_self_referential_structure_is_anchored_instead_of_expanded
      node = { 'kind' => 'node' }
      node['self'] = node
      config = { 'root' => node }

      yaml = Psych.dump(config, sort_keys: true)

      assert_equal 1, yaml.scan(/&(\d+)/).length
      assert_equal 1, yaml.scan(/\*(\d+)/).length
      assert_include yaml, "self: *1"
      assert_equal config, Psych.unsafe_load(yaml)
    end

    def test_repeated_canonical_exports_are_identical
      first, second = build_equivalent_configs

      3.times do
        assert_equal Psych.dump(first, sort_keys: true),
                     Psych.dump(second, sort_keys: true)
      end
    end

    def test_plain_scalar_values_are_unchanged
      values = [nil, true, false, 1, 1.5, 'text', :symbol, [1, 'two'], { 'z' => 1 }]

      values.each do |value|
        assert_equal Psych.dump(value), Psych.dump(value, sort_keys: true)
      end
    end

    def test_sort_keys_accepts_incomparable_key_types
      config = { 1 => 'integer', 'one' => 'string', :one => 'symbol', [1] => 'array' }

      yaml = nil
      assert_nothing_raised do
        yaml = Psych.dump(config, sort_keys: true)
      end
      assert_equal config, Psych.unsafe_load(yaml)
    end

    def test_safe_dump_also_supports_sort_keys
      config = { 'b' => [2, 1], 'a' => { 'd' => 4, 'c' => 3 } }

      yaml = Psych.safe_dump(config, sort_keys: true)

      assert_operator yaml.index('a:'), :<, yaml.index('b:')
      assert_operator yaml.index('c:'), :<, yaml.index('d:')
      assert_operator yaml.index('- 2'), :<, yaml.index('- 1')
      assert_equal config, Psych.safe_load(yaml)
    end
  end
end

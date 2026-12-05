# frozen_string_literal: true
require_relative 'helper'

module Psych
  class TestOverride < TestCase
    def load_yaml yaml
      Psych.safe_load yaml, aliases: true
    end

    def dump_yaml object
      Psych.safe_dump object, aliases: true
    end

    def shared_yaml
      <<~YAML
        base: &s
          left: &l
            - {v: 1}
          right: *l
        a: *s
        b: *s
        unrelated: &u
          values: [1, 2]
        also_unrelated: *u
      YAML
    end

    def shared_config
      load_yaml shared_yaml
    end

    def test_override_only_detaches_the_selected_entry
      config = shared_config

      assert_same config['base'], config['a']
      assert_same config['base'], config['b']
      assert_same config['a']['left'], config['a']['right']
      assert_same config['unrelated'], config['also_unrelated']

      report = Psych.override! config, 'a', ['left', 0, 'v'], 7

      assert_equal 7, config['a']['left'][0]['v']
      assert_same config['a']['left'], config['a']['right']
      assert_equal 1, config['b']['left'][0]['v']
      assert_same config['b']['left'], config['b']['right']
      assert_same config['base'], config['b']
      assert_same config['unrelated'], config['also_unrelated']

      assert_equal ['a'], report.changed_entries
      assert_equal %w[base b unrelated also_unrelated], report.unchanged_entries
      assert report.changed?
      assert report.entry_changed?

      reread = load_yaml(dump_yaml(config))
      assert_equal 7, reread['a']['left'][0]['v']
      assert_equal 1, reread['b']['left'][0]['v']
      assert_same reread['a']['left'], reread['a']['right']
      assert_same reread['b']['left'], reread['b']['right']
      assert_same reread['unrelated'], reread['also_unrelated']
    end

    def test_block_override_uses_the_same_copy_boundary
      config = shared_config

      report = Psych.override! config, 'a' do |entry|
        entry['left'][0]['v'] = 7
      end

      assert_equal 7, config['a']['left'][0]['v']
      assert_equal 1, config['b']['left'][0]['v']
      assert_same config['a']['left'], config['a']['right']
      assert_same config['b']['left'], config['b']['right']
      assert_equal ['a'], report.changed_entries
    end

    def test_unrelated_anchor_inside_the_entry_stays_shared
      config = load_yaml <<~YAML
        base: &s
          left: &l
            - {v: 1}
          right: *l
          meta: &m {x: 1}
        a: *s
        b: *s
        u: *m
      YAML

      assert_same config['a']['meta'], config['u']
      Psych.override! config, 'a', ['left', 0, 'v'], 7
      assert_same config['a']['meta'], config['u']
      assert_same config['a']['left'], config['a']['right']
      assert_equal 1, config['b']['left'][0]['v']

      reread = load_yaml(dump_yaml(config))
      assert_same reread['a']['meta'], reread['u']
      assert_same reread['a']['left'], reread['a']['right']
    end

    def test_nested_list_shared_with_another_entry_is_detached
      config = load_yaml <<~YAML
        source: &l
          - {v: 1}
        a:
          left: *l
          right: *l
        b:
          left: *l
          right: *l
      YAML

      report = Psych.override! config, 'a', ['left', 0, 'v'], 7

      assert_equal 7, config['a']['left'][0]['v']
      assert_same config['a']['left'], config['a']['right']
      assert_equal 1, config['b']['left'][0]['v']
      assert_same config['b']['left'], config['b']['right']
      assert_equal [], report.changed_entries
      assert_equal ['a'], report.modified_entries

      reread = load_yaml(dump_yaml(config))
      assert_equal 7, reread['a']['left'][0]['v']
      assert_equal 1, reread['b']['left'][0]['v']
      assert_same reread['a']['left'], reread['a']['right']
      assert_same reread['b']['left'], reread['b']['right']
    end

    def test_yaml_source_can_be_overridden_directly
      report = Psych.override shared_yaml, 'a', ['left', 0, 'v'], 7

      config = load_yaml report.to_yaml
      assert_equal 7, config['a']['left'][0]['v']
      assert_equal 1, config['b']['left'][0]['v']
      assert_same config['a']['left'], config['a']['right']
      assert_same config['b']['left'], config['b']['right']
    end

    def test_existing_plain_mapping_is_updated_in_place
      config = load_yaml <<~YAML
        a:
          left:
            - {v: 1, keep: true}
      YAML

      assert_kind_of Hash, config['a']
      report = Psych.override! config, 'a', ['left', 0, 'v'], 7

      assert_equal 7, config['a']['left'][0]['v']
      assert_equal true, config['a']['left'][0]['keep']
      assert_kind_of Integer, config['a']['left'][0]['v']
      assert_kind_of Hash, config['a']['left'][0]
      assert_equal [], report.changed_entries
      assert_equal ['a'], report.unchanged_entries
      assert_equal ['a'], report.modified_entries
    end

    def test_empty_list_override_is_not_a_missing_override
      config = load_yaml <<~YAML
        a:
          items:
            - one
      YAML

      report = Psych.override! config, 'a', ['items'], []
      assert_equal [], config['a']['items']
      assert_equal [], report.value

      report = Psych.override! config, 'a'
      assert_equal [], config['a']['items']
      assert_equal [], report.modified_entries
      assert_equal [], report.changed_entries

      report = Psych.override! config, 'a', value: []
      assert_equal [], config['a']
      assert_equal ['a'], report.changed_entries

      report = Psych.override! config, 'a', []
      assert_equal [], config['a']
      assert_equal ['a'], report.changed_entries

      report = Psych.override! config, 'a', 12
      assert_equal 12, config['a']
      assert_equal ['a'], report.changed_entries
    end

    def test_integer_mapping_keys_are_not_sequence_indexes
      config = load_yaml <<~YAML
        a:
          1: one
      YAML

      report = Psych.override! config, 'a', [1], 'changed'
      assert_equal 'changed', config['a'][1]
      assert_equal ['a'], report.unchanged_entries
    end
  end
end

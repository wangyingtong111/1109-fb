# frozen_string_literal: true

require_relative "helper"

module Psych
  class TestStringView < TestCase
    CONFLICT_YAML = <<~YAML
      parent: &parent
        1: parent-integer
        parent_only: parent-value
      child:
        <<: *parent
        "1": child-string
        unrelated: child-value
    YAML

    OVERRIDE_YAML = <<~YAML
      base: &base
        1: base-integer
      child: &child
        <<: *base
        "1": child-string
        unrelated: child-value
      upper:
        <<: *child
        1: upper-integer
    YAML

    SEQUENCE_YAML = <<~YAML
      items:
        - first
        - second
      rows:
        - 1: row-integer
          "1": row-string
      numeric_map:
        0: mapping-zero
        "0": string-zero
    YAML

    def setup
      @view = Psych::StringView.parse(CONFLICT_YAML, filename: "config.yml")
    end

    def line_for(yaml, fragment)
      yaml.lines.index { |line| line.include?(fragment) } + 1
    end

    def test_conflicting_string_path_reports_two_candidates
      query = @view.query("child.1")

      assert query.conflict?
      assert_equal 2, query.candidates.size
      assert_equal [1, "1"], query.candidates.map(&:key)

      integer = query.candidates.first
      string = query.candidates.last

      assert_instance_of Integer, integer.key
      assert_instance_of String, string.key
      assert_equal "Integer", integer.key_type_name
      assert_equal "String", string.key_type_name
      assert_equal "parent-integer", integer.value
      assert_equal "child-string", string.value
      assert_equal :mapping_key, integer.kind
      assert_equal :mapping_key, string.kind

      assert_equal %w[child 1], integer.path
      assert_equal %w[child 1], string.path
      assert_equal %w[parent 1], integer.source_path
      assert_equal %w[child 1], string.source_path

      assert_equal "config.yml", integer.file
      assert_equal "config.yml", string.file
      assert_equal line_for(CONFLICT_YAML, "1: parent-integer"), integer.line
      assert_equal line_for(CONFLICT_YAML, '"1": child-string'), string.line
      assert_equal "config.yml:#{integer.line}:3", integer.definition_location
      assert_equal "config.yml:#{string.line}:3", string.definition_location

      report = query.to_h
      assert_equal %w[child 1], report[:path]
      assert report[:conflict]
      assert_equal 2, report[:candidates].size
    end

    def test_non_conflicting_paths_return_values_normally
      assert_equal "child-value", @view["child", "unrelated"]
      assert_equal "child-value", @view["child.unrelated"]
      assert_equal "parent-value", @view.query("child.parent_only").value
      assert_nil @view["child.missing"]
      assert @view.has_path?("child.unrelated")
      refute @view.has_path?("child.missing")

      child = @view["child"]
      assert_equal "parent-integer", child[1]
      assert_equal "child-string", child["1"]
      assert_equal "child-value", child["unrelated"]
      assert_equal "parent-value", child["parent_only"]
    end

    def test_native_load_keeps_both_typed_keys
      native = Psych.load(CONFLICT_YAML, aliases: true)
      child = native.fetch("child")

      assert_equal "parent-integer", child.fetch(1)
      assert_equal "child-string", child.fetch("1")
      assert_equal "child-value", child.fetch("unrelated")
      assert_includes child.keys, 1
      assert_includes child.keys, "1"
    end

    def test_caller_can_choose_integer_candidate_without_mutating_view
      query = @view.query("child.1")
      integer = query.candidates.find { |candidate| candidate.key == 1 }
      native_before = Marshal.load(Marshal.dump(@view.native))

      assert_equal "parent-integer", query.choose(key: 1)
      assert_equal "parent-integer", query.choose(candidate: integer)
      assert_equal "parent-integer", @view.choose("child.1", key_type: Integer)
      assert_equal "child-string", @view.choose("child.1", key_type: String)
      assert_equal "parent-integer", @view.resolve(%w[child 1], prefer: :integer)

      assert_equal native_before, @view.native
      assert_equal 2, @view.query("child.1").candidates.size
      assert_equal "parent-integer", @view.native["child"][1]
      assert_equal "child-string", @view.native["child"]["1"]
    end

    def test_same_type_upper_override_is_normal_replacement
      view = Psych::StringView.parse(OVERRIDE_YAML, filename: "override.yml")
      query = view.query("upper.1")

      assert query.conflict?
      assert_equal [1, "1"], query.candidates.map(&:key)

      integer = query.candidates.find { |candidate| candidate.key == 1 }
      string = query.candidates.find { |candidate| candidate.key == "1" }

      assert_equal "upper-integer", integer.value
      assert_equal %w[upper 1], integer.source_path
      assert_equal line_for(OVERRIDE_YAML, "1: upper-integer"), integer.line
      assert_equal "child-string", string.value
      assert_equal line_for(OVERRIDE_YAML, '"1": child-string'), string.line
      refute_includes query.candidates.map(&:value), "base-integer"

      native = Psych.load(OVERRIDE_YAML, aliases: true)["upper"]
      assert_equal "upper-integer", native[1]
      assert_equal "child-string", native["1"]
      assert_equal "child-value", native["unrelated"]
    end

    def test_duplicate_same_typed_mapping_key_overrides_previous_entry
      yaml = <<~YAML
        1: first-integer
        1: second-integer
        "1": literal-string
      YAML

      query = Psych::StringView.parse(yaml).query("1")
      assert query.conflict?
      integer = query.candidates.find { |candidate| candidate.key == 1 }
      literal = query.candidates.find { |candidate| candidate.key == "1" }

      assert_equal "second-integer", integer.value
      assert_equal 2, integer.line
      assert_equal "literal-string", literal.value
      assert_equal 3, literal.line
    end

    def test_sequence_indices_are_not_mapping_numeric_keys
      view = Psych::StringView.parse(SEQUENCE_YAML)

      first = view.query("items.0")
      refute first.conflict?
      assert_equal :sequence_index, first.candidates.first.kind
      assert_equal 0, first.candidates.first.key
      assert_equal "first", first.value
      assert_equal %w[items 0], first.candidates.first.source_path
      assert_equal "second", view["items.1"]

      nested = view.query(%w[rows 0 1])
      assert nested.conflict?
      assert_equal [:mapping_key, :mapping_key], nested.candidates.map(&:kind)
      assert_equal ["row-integer", "row-string"], nested.candidates.map(&:value)

      numeric_map = view.query("numeric_map.0")
      assert numeric_map.conflict?
      assert_equal [0, "0"], numeric_map.candidates.map(&:key)
      assert_equal [:mapping_key, :mapping_key], numeric_map.candidates.map(&:kind)
    end

    def test_boolean_key_and_literal_boolean_string_collide
      yaml = <<~YAML
        flags:
          true: boolean-key
          "true": literal-boolean
      YAML

      query = Psych::StringView.parse(yaml).query("flags.true")
      assert query.conflict?
      assert_equal [true, "true"], query.candidates.map(&:key)
      assert_equal "boolean-key", query.choose(key: true)
      assert_equal "literal-boolean", query.choose(key: "true")
    end

    def test_fetch_reports_conflict_and_missing_paths
      error = assert_raise(Psych::StringView::ConflictError) { @view.fetch("child.1") }
      assert error.query.conflict?
      assert_equal 2, error.query.candidates.size
      assert_equal "child-value", @view.fetch("child.unrelated")
      assert_raise(KeyError) { @view.fetch("missing.path") }
    end

    def test_wrapped_ruby_hash_uses_same_string_view_rules
      hash = { 1 => "integer", "1" => "string", "ok" => "value" }
      view = Psych::StringView.new(hash)

      query = view.query("1")
      assert query.conflict?
      assert_equal "integer", query.choose(key: 1)
      assert_equal "value", view["ok"]
      assert_equal 2, query.size
      assert_equal 1, query[0].key
      assert_equal [1, "1"], query.map(&:key)
      assert_equal "integer", query[0][:value]
      assert_equal 2, query.to_h[:candidates].size

      view.choose("1", key: 1)
      assert_equal "integer", hash[1]
      assert_equal "string", hash["1"]
    end

    def test_load_file_and_module_factory
      Tempfile.create(["string-view", ".yml"]) do |file|
        file.write(CONFLICT_YAML)
        file.flush

        file_view = Psych::StringView.load_file(file.path)
        assert_equal file.path, file_view.filename
        assert_equal 2, file_view.query("child.1").candidates.size

        factory_view = Psych.string_view(CONFLICT_YAML, filename: "factory.yml")
        assert_instance_of Psych::StringView, factory_view
        assert_equal "factory.yml", factory_view.filename
        assert_kind_of Psych::StringPathView, Psych.string_path_view(CONFLICT_YAML)
        assert_kind_of Psych::StringPath, Psych.string_path(CONFLICT_YAML)
      end
    end
  end
end

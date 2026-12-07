# frozen_string_literal: true
require_relative 'helper'

module Psych
  class TestSourceEditor < TestCase
    SOURCE = <<~YAML
      # This description is kept verbatim.
      # It contains an example setting:
      #   mode: old
      description: |
        The old mode remains useful for compatibility.
        mode: old
      config:
        mode: old # version 7
        untouched: |
          keep this text
          mode: old
    YAML

    def test_update_selects_by_structure_and_preserves_the_rest
      editor = Psych.editor(SOURCE)

      expected = SOURCE.sub('  mode: old # version 7', '  mode: new # version 7')
      assert_equal expected, editor.preview(['config', 'mode'], 'new')
      assert_equal SOURCE, editor.source

      assert_equal expected, editor.update(['config', 'mode'], 'new')
      assert_equal expected, editor.source
      assert_nil editor.last_error

      loaded = Psych.load(editor.source)
      assert_equal 'new', loaded['config']['mode']
      assert_equal "The old mode remains useful for compatibility.\nmode: old\n",
                   loaded['description']
      assert_equal "keep this text\nmode: old\n", loaded['config']['untouched']
    end

    def test_preview_does_not_change_the_editor
      editor = Psych.editor(SOURCE)
      preview = editor.preview('config.mode', 'new')

      assert_equal SOURCE, editor.source
      assert_match(/mode: new # version 7/, preview)
      assert_match(/mode: old/, preview)

      assert_equal preview, editor.update('config.mode', 'new')
    end

    def test_update_preserves_crlf_and_unicode_columns
      source = "说明: 旧值 # 注释\r\n配置:\r\n  模式: 旧值 # 版本\r\n"
      expected = "说明: 旧值 # 注释\r\n配置:\r\n  模式: 新值 # 版本\r\n"
      editor = Psych.editor(source)

      assert_equal expected, editor.update(['配置', '模式'], '新值')
      assert_match(/旧值 # 注释\r\n/, editor.source.lines[0])
    end

    def test_anchor_definition_and_independent_alias_value
      source = <<~YAML
        base: &mode old # definition
        copy: *mode # alias
      YAML

      editor = Psych.editor(source)
      independent = editor.update(['copy'], 'new', independent: true)
      assert_equal <<~YAML, independent
        base: &mode old # definition
        copy: new # alias
      YAML
      assert_equal ['old', 'new'], Psych.load(independent).values

      definition = Psych.editor(source).update(['copy'], 'new')
      assert_equal <<~YAML, definition
        base: &mode new # definition
        copy: *mode # alias
      YAML
      assert_equal ['new', 'new'], Psych.load(definition, aliases: true).values
    end

    def test_independent_edit_of_a_definition_returns_a_located_reason
      source = "base: &mode old # definition\ncopy: *mode\n"
      editor = Psych.editor(source)
      error = editor.update(['base'], 'new', independent: true)

      assert_instance_of Psych::EditError, error
      assert_equal source, editor.source
      assert_equal 1, error.line
      assert_equal 7, error.column
      assert_same editor.node_at(['base']), error.node
      assert_match(/anchor used elsewhere/, error.reason)
    end

    def test_block_scalar_can_be_updated_without_losing_indicator_comment
      source = "value: | # explanation\n  old\n  keep\nnext: x\n"
      expected = "value: | # explanation\n  new\n  line\nnext: x\n"
      editor = Psych.editor(source)

      assert_equal expected, editor.update(['value'], "new\nline\n")
    end

    def test_unselected_documents_and_separators_are_untouched
      source = <<~YAML
        ---
        a: |
          mode: old
        ...
        ---
        config:
          mode: old # version
        ...
      YAML
      expected = source.sub("  mode: old # version", "  mode: new # version")
      editor = Psych.editor(source)

      assert_equal expected, editor.update(['config', 'mode'], 'new', document: 1)
      assert_equal source.lines[0..4], editor.source.lines[0..4]
    end

    def test_unsupported_target_returns_a_located_reason
      source = "config:\n  nested:\n    mode: old\n"
      editor = Psych.editor(source)
      error = editor.update(['config', 'nested'], 'new')

      assert_instance_of Psych::EditError, error
      assert_equal source, editor.source
      assert_equal 3, error.line
      assert_equal 5, error.column
      assert_match(/only scalar values/, error.reason)
      assert_same editor.node_at(['config', 'nested']), error.node
    end

    def test_collection_replacement_is_rejected
      source = "config:\n  mode: old # version\n"
      editor = Psych.editor(source)
      error = editor.update(['config', 'mode'], ['new'])

      assert_instance_of Psych::EditError, error
      assert_equal source, editor.source
      assert_match(/collection/, error.reason)
      assert_equal 2, error.line
      assert_equal 9, error.column
    end

    def test_ast_yaml_can_opt_into_original_source
      source = "# comment\nconfig:\n  mode: old # version\n  keep: value\n"
      stream = Psych.parse_stream(source)
      stream.children[0].root.children[1].children[1].value = 'new'

      assert_equal source.sub('mode: old # version', 'mode: new # version'),
                   stream.yaml(preserve: true)
      assert_equal source.sub('mode: old # version', 'mode: new # version'),
                   stream.children[0].root.yaml(preserve: true)
      assert_equal source.sub('mode: old # version', 'mode: new # version'),
                   stream.children[0].root.children[1].children[1].yaml(preserve: true)

      emitted = stream.yaml
      refute_equal source, emitted
      refute_match(/# comment/, emitted)
    end

    def test_object_loaders_still_return_objects
      source = SOURCE.sub('  mode: old # version 7', '  mode: new # version 7')
      assert_equal 'new', Psych.load(source)['config']['mode']
      assert_equal 'new', Psych.safe_load(source)['config']['mode']
    end
  end
end

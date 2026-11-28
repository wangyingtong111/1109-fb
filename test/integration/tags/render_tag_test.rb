# frozen_string_literal: true

require 'test_helper'

class RenderTagTest < Minitest::Test
  include Liquid

  def test_render_with_no_arguments
    assert_template_result(
      'rendered content',
      '{% render "source" %}',
      partials: { 'source' => 'rendered content' },
    )
  end

  def test_render_tag_looks_for_file_system_in_registers_first
    assert_template_result(
      'from register file system',
      '{% render "pick_a_source" %}',
      partials: { 'pick_a_source' => 'from register file system' },
    )
  end

  def test_render_passes_named_arguments_into_inner_scope
    assert_template_result(
      'My Product',
      '{% render "product", inner_product: outer_product %}',
      { 'outer_product' => { 'title' => 'My Product' } },
      partials: { 'product' => '{{ inner_product.title }}' },
    )
  end

  def test_render_accepts_literals_as_arguments
    assert_template_result(
      '123',
      '{% render "snippet", price: 123 %}',
      partials: { 'snippet' => '{{ price }}' },
    )
  end

  def test_render_accepts_multiple_named_arguments
    assert_template_result(
      '1 2',
      '{% render "snippet", one: 1, two: 2 %}',
      partials: { 'snippet' => '{{ one }} {{ two }}' },
    )
  end

  def test_render_does_not_inherit_parent_scope_variables
    assert_template_result(
      '',
      '{% assign outer_variable = "should not be visible" %}{% render "snippet" %}',
      partials: { 'snippet' => '{{ outer_variable }}' },
    )
  end

  def test_render_does_not_inherit_variable_with_same_name_as_snippet
    assert_template_result(
      '',
      "{% assign snippet = 'should not be visible' %}{% render 'snippet' %}",
      partials: { 'snippet' => '{{ snippet }}' },
    )
  end

  def test_render_does_not_mutate_parent_scope
    assert_template_result(
      '',
      "{% render 'snippet' %}{{ inner }}",
      partials: { 'snippet' => '{% assign inner = 1 %}' },
    )
  end

  def test_nested_render_tag
    assert_template_result(
      'one two',
      "{% render 'one' %}",
      partials: {
        'one' => "one {% render 'two' %}",
        'two' => 'two',
      },
    )
  end

  def test_recursively_rendered_template_does_not_produce_endless_loop
    env = Liquid::Environment.build(
      file_system: StubFileSystem.new('loop' => '{% render "loop" %}'),
    )

    assert_raises(Liquid::StackLevelError) do
      Template.parse('{% render "loop" %}', environment: env).render!
    end
  end

  def test_sub_contexts_count_towards_the_same_recursion_limit
    env = Liquid::Environment.build(
      file_system: StubFileSystem.new('loop_render' => '{% render "loop_render" %}'),
    )

    assert_raises(Liquid::StackLevelError) do
      Template.parse('{% render "loop_render" %}', environment: env).render!
    end
  end

  def test_dynamically_choosen_templates_are_not_allowed
    assert_syntax_error("{% assign name = 'snippet' %}{% render name %}")
  end

  def test_strict2_parsing_errors
    with_error_modes(:lax, :strict) do
      assert_template_result(
        'hello value1 value2',
        '{% render "snippet" !!! arg1: "value1" ~~~ arg2: "value2" %}',
        partials: { 'snippet' => 'hello {{ arg1 }} {{ arg2 }}' },
      )
    end

    with_error_modes(:strict2) do
      assert_syntax_error(
        '{% render "snippet" !!! arg1: "value1" ~~~ arg2: "value2" %}',
      )
      assert_syntax_error(
        '{% render "snippet" | filter %}',
      )
    end
  end

  def test_optional_commas
    partials = { 'snippet' => 'hello {{ arg1 }} {{ arg2 }}' }
    assert_template_result('hello value1 value2', '{% render "snippet", arg1: "value1", arg2: "value2" %}', partials: partials)
    assert_template_result('hello value1 value2', '{% render "snippet"  arg1: "value1", arg2: "value2" %}', partials: partials)
    assert_template_result('hello value1 value2', '{% render "snippet"  arg1: "value1"  arg2: "value2" %}', partials: partials)
  end

  def test_render_tag_caches_second_read_of_same_partial
    file_system = StubFileSystem.new('snippet' => 'echo')
    assert_equal(
      'echoecho',
      Template.parse('{% render "snippet" %}{% render "snippet" %}')
      .render!({}, registers: { file_system: file_system }),
    )
    assert_equal(1, file_system.file_read_count)
  end

  def test_render_tag_doesnt_cache_partials_across_renders
    file_system = StubFileSystem.new('snippet' => 'my message')

    assert_equal(
      'my message',
      Template.parse('{% include "snippet" %}').render!({}, registers: { file_system: file_system }),
    )
    assert_equal(1, file_system.file_read_count)

    assert_equal(
      'my message',
      Template.parse('{% include "snippet" %}').render!({}, registers: { file_system: file_system }),
    )
    assert_equal(2, file_system.file_read_count)
  end

  def test_render_tag_within_if_statement
    assert_template_result(
      'my message',
      '{% if true %}{% render "snippet" %}{% endif %}',
      partials: { 'snippet' => 'my message' },
    )
  end

  def test_break_through_render
    options = { partials: { 'break' => '{% break %}' } }
    assert_template_result('1', '{% for i in (1..3) %}{{ i }}{% break %}{{ i }}{% endfor %}', **options)
    assert_template_result('112233', '{% for i in (1..3) %}{{ i }}{% render "break" %}{{ i }}{% endfor %}', **options)
  end

  def test_increment_is_isolated_between_renders
    assert_template_result(
      '010',
      '{% increment port %}{% increment port %}{% render "incr" %}',
      partials: { 'incr' => '{% increment port %}' },
    )
  end

  def test_decrement_is_isolated_between_renders
    assert_template_result(
      '-1-2-1',
      '{% decrement port %}{% decrement port %}{% render "decr" %}',
      partials: { 'decr' => '{% decrement port %}' },
    )
  end

  def test_includes_will_not_render_inside_render_tag
    assert_template_result(
      'Liquid error (test_include line 1): include usage is not allowed in this context',
      '{% render "test_include" %}',
      render_errors: true,
      partials: {
        'foo' => 'bar',
        'test_include' => '{% include "foo" %}',
      },
    )
  end

  def test_includes_will_not_render_inside_nested_sibling_tags
    assert_template_result(
      "Liquid error (test_include line 1): include usage is not allowed in this context" \
        "Liquid error (nested_render_with_sibling_include line 1): include usage is not allowed in this context",
      '{% render "nested_render_with_sibling_include" %}',
      partials: {
        'foo' => 'bar',
        'nested_render_with_sibling_include' => '{% render "test_include" %}{% include "foo" %}',
        'test_include' => '{% include "foo" %}',
      },
      render_errors: true,
    )
  end

  def test_render_tag_with
    assert_template_result(
      "Product: Draft 151cm ",
      "{% render 'product' with products[0] %}",
      { "products" => [{ 'title' => 'Draft 151cm' }, { 'title' => 'Element 155cm' }] },
      partials: {
        'product' => "Product: {{ product.title }} ",
        'product_alias' => "Product: {{ product.title }} ",
      },
    )
  end

  def test_render_tag_with_alias
    assert_template_result(
      "Product: Draft 151cm ",
      "{% render 'product_alias' with products[0] as product %}",
      { "products" => [{ 'title' => 'Draft 151cm' }, { 'title' => 'Element 155cm' }] },
      partials: {
        'product' => "Product: {{ product.title }} ",
        'product_alias' => "Product: {{ product.title }} ",
      },
    )
  end

  def test_render_tag_for_alias
    assert_template_result(
      "Product: Draft 151cm Product: Element 155cm ",
      "{% render 'product_alias' for products as product %}",
      { "products" => [{ 'title' => 'Draft 151cm' }, { 'title' => 'Element 155cm' }] },
      partials: {
        'product' => "Product: {{ product.title }} ",
        'product_alias' => "Product: {{ product.title }} ",
      },
    )
  end

  def test_render_tag_for
    assert_template_result(
      "Product: Draft 151cm Product: Element 155cm ",
      "{% render 'product' for products %}",
      { "products" => [{ 'title' => 'Draft 151cm' }, { 'title' => 'Element 155cm' }] },
      partials: {
        'product' => "Product: {{ product.title }} ",
        'product_alias' => "Product: {{ product.title }} ",
      },
    )
  end

  def test_render_tag_forloop
    assert_template_result(
      "Product: Draft 151cm first  index:1 Product: Element 155cm  last index:2 ",
      "{% render 'product' for products %}",
      { "products" => [{ 'title' => 'Draft 151cm' }, { 'title' => 'Element 155cm' }] },
      partials: {
        'product' => "Product: {{ product.title }} {% if forloop.first %}first{% endif %} {% if forloop.last %}last{% endif %} index:{{ forloop.index }} ",
      },
    )
  end

  def test_render_tag_for_drop
    assert_template_result(
      "123",
      "{% render 'loop' for loop as value %}",
      { "loop" => TestEnumerable.new },
      partials: {
        'loop' => "{{ value.foo }}",
      },
    )
  end

  def test_render_tag_with_drop
    assert_template_result(
      "TestEnumerable",
      "{% render 'loop' with loop as value %}",
      { "loop" => TestEnumerable.new },
      partials: {
        'loop' => "{{ value }}",
      },
    )
  end

  def test_render_tag_renders_error_with_template_name
    assert_template_result(
      'Liquid error (foo line 1): standard error',
      "{% render 'foo' with errors %}",
      { 'errors' => ErrorDrop.new },
      partials: { 'foo' => '{{ foo.standard_error }}' },
      render_errors: true,
    )
  end

  def test_render_tag_renders_error_with_template_name_from_template_factory
    assert_template_result(
      'Liquid error (some/path/foo line 1): standard error',
      "{% render 'foo' with errors %}",
      { 'errors' => ErrorDrop.new },
      partials: { 'foo' => '{{ foo.standard_error }}' },
      template_factory: StubTemplateFactory.new,
      render_errors: true,
    )
  end

  def test_render_with_invalid_expression
    template = '{% render "snippet" with foo=>bar %}'

    with_error_modes(:lax, :strict) do
      refute_nil(Template.parse(template))
    end

    with_error_modes(:strict2) do
      error = assert_raises(Liquid::SyntaxError) { Template.parse(template) }
      assert_match(/Unexpected character =/, error.message)
    end
  end

  def test_render_attribute_with_invalid_expression
    template = '{% render "snippet", key: foo=>bar %}'

    with_error_modes(:lax, :strict) do
      refute_nil(Template.parse(template))
    end

    with_error_modes(:strict2) do
      error = assert_raises(Liquid::SyntaxError) { Template.parse(template) }
      assert_match(/Unexpected character =/, error.message)
    end
  end

  def test_render_for_without_inheritance_keeps_parentloop_nil
    assert_template_result(
      '1. 2. ',
      '{% render "group" for groups %}',
      { 'groups' => [{ 'items' => [1, 2] }] },
      partials: {
        'group' => '{% render "item" for group.items %}',
        'item'  => '{{ forloop.index }}.{{ forloop.parentloop }} ',
      },
    )
  end

  def test_render_for_inherits_enclosing_forloop_chain
    partials = {
      'group' => '{% render "item" for group.items inherit_forloop %}',
      'item'  => '{{ forloop.parentloop.index }}.{{ forloop.index }} ',
    }

    assert_template_result(
      '1.1 1.2 2.1 ',
      '{% render "group" for groups %}',
      { 'groups' => [{ 'items' => [1, 2] }, { 'items' => [1] }] },
      partials: partials,
    )
  end

  def test_render_for_inherits_three_level_position_chain
    partials = {
      'group' => '{% render "item" for group.items inherit_forloop %}',
      'item'  => 'A{{ forloop.parentloop.index }}-{{ forloop.index }}' \
                 '{% render "note" for item.notes inherit_forloop %}',
      'note'  => '(g{{ forloop.parentloop.parentloop.index }}-i{{ forloop.parentloop.index }}-n{{ forloop.index }})',
    }

    assert_template_result(
      'A1-1(g1-i1-n1)(g1-i1-n2)A1-2(g1-i2-n1)A2-1(g2-i1-n1)(g2-i1-n2)A2-2(g2-i2-n1)A2-3(g2-i3-n1)',
      '{% render "group" for groups %}',
      {
        'groups' => [
          {
            'items' => [
              { 'notes' => %w[a b] },
              { 'notes' => %w[c] },
            ],
          },
          {
            'items' => [
              { 'notes' => %w[a b] },
              { 'notes' => %w[c] },
              { 'notes' => %w[e] },
            ],
          },
        ],
      },
      partials: partials,
    )
  end

  def test_render_for_inherits_native_for_loop_position
    partials = {
      'group' => 'G{{ forloop.index }}:{% render "item" for group.items inherit_forloop %}',
      'item'  => '{{ forloop.parentloop.index }}.{{ forloop.index }} ',
    }

    assert_template_result(
      'G1:1.1 1.2 G2:2.1 ',
      '{% for group in groups %}{% render "group" with group inherit_forloop %}{% endfor %}',
      { 'groups' => [{ 'items' => [1, 2] }, { 'items' => [1] }] },
      partials: partials,
    )
  end

  def test_render_for_inheritance_accepts_attribute_and_alias_forms
    item_partial = '{{ forloop.parentloop.index }}.{{ forloop.index }} '
    assigns = { 'groups' => [{ 'items' => [1] }] }

    assert_template_result(
      '1.1 ',
      '{% render "group" for groups %}',
      assigns,
      partials: {
        'group' => '{% render "item" for group.items, inherit_forloop: true %}',
        'item'  => item_partial,
      },
    )

    assert_template_result(
      '1.1 ',
      '{% render "group" for groups %}',
      assigns,
      partials: {
        'group' => '{% render "item" for group.items inherit_forloop: true %}',
        'item'  => item_partial,
      },
    )

    assert_template_result(
      '1.1 ',
      '{% render "group" for groups %}',
      assigns,
      partials: {
        'group' => '{% render "item" for group.items inherit %}',
        'item'  => item_partial,
      },
    )

    assert_template_result(
      '.1 ',
      '{% render "group" for groups %}',
      assigns,
      partials: {
        'group' => '{% render "item" for group.items, inherit_forloop: false %}',
        'item'  => item_partial,
      },
    )
  end

  def test_render_for_inheritance_flag_can_be_dynamic
    item_partial = '{{ forloop.parentloop.index }}.{{ forloop.index }} '

    assert_template_result(
      '1.1 ',
      '{% render "group" for groups, inherited: true %}',
      { 'groups' => [{ 'items' => [1] }] },
      partials: {
        'group' => '{% render "item" for group.items inherit_forloop: inherited %}',
        'item'  => item_partial,
      },
    )

    assert_template_result(
      '.1 ',
      '{% render "group" for groups, inherited: false %}',
      { 'groups' => [{ 'items' => [1] }] },
      partials: {
        'group' => '{% render "item" for group.items inherit_forloop: inherited %}',
        'item'  => item_partial,
      },
    )
  end

  def test_break_in_inner_render_for_does_not_advance_parent_loops
    partials = {
      'note'  => 'n{{ forloop.index }}{% if forloop.first %}{% break %}{% endif %}X',
      'item'  => '{i={{ forloop.index }}}{% render "note" for item.notes inherit_forloop %}' \
                 '{i={{ forloop.index }},last={{ forloop.last }}}',
      'group' => 'G{{ forloop.index }}{% render "item" for group.items inherit_forloop %}',
    }

    assert_template_result(
      'G1{i=1}n1{i=1,last=false}{i=2}n1{i=2,last=true}G2{i=1}n1{i=1,last=true}',
      '{% render "group" for groups %}',
      {
        'groups' => [
          { 'items' => [{ 'notes' => %w[a b] }, { 'notes' => %w[c d] }] },
          { 'items' => [{ 'notes' => %w[e] }] },
        ],
      },
      partials: partials,
    )
  end

  def test_assigning_forloop_in_render_partial_does_not_mutate_parent_loop
    partials = {
      'reassigner' => '{% assign forloop = 999 %}local={{ forloop }};',
      'item'       => '{% render "reassigner" for item.notes %}' \
                      'i={{ forloop.index }}(parent={{ forloop.parentloop.index }})',
      'group'      => '{% render "item" for group.items inherit_forloop %}',
    }

    assert_template_result(
      'local=999;i=1(parent=1)local=999;local=999;i=2(parent=1)',
      '{% render "group" for groups %}',
      { 'groups' => [{ 'items' => [{ 'notes' => [1] }, { 'notes' => [1, 2] }] }] },
      partials: partials,
    )
  end

  def test_non_inheriting_sibling_using_same_template_only_sees_own_loop
    partials = {
      'item'  => '{{ forloop.index }}/{{ forloop.parentloop }} ',
      'group' => '[{% render "item" for group.items inherit_forloop %}|' \
                 '{% render "item" for group.items %}]',
    }

    assert_template_result(
      '[1/Liquid::ForloopDrop 2/Liquid::ForloopDrop |1/ 2/ ]',
      '{% render "group" for groups %}',
      { 'groups' => [{ 'items' => [1, 2] }] },
      partials: partials,
    )
  end

  def test_outer_native_for_resumes_after_inheriting_render
    partials = {
      'item'  => '{% render "note" for item.notes inherit_forloop %}',
      'note'  => 'n{{ forloop.parentloop.parentloop.index }}.{{ forloop.parentloop.index }}.{{ forloop.index }} ',
      'group' => '{% render "item" for group.items inherit_forloop %}',
    }

    assert_template_result(
      'g1(first=true,last=false)|n1.1.1 n1.2.1 g2(first=false,last=true)|n2.1.1 ',
      '{% for group in groups %}' \
        'g{{ forloop.index }}(first={{ forloop.first }},last={{ forloop.last }})|' \
        '{% render "group" with group inherit_forloop %}' \
        '{% endfor %}',
      {
        'groups' => [
          { 'items' => [{ 'notes' => [1] }, { 'notes' => [1] }] },
          { 'items' => [{ 'notes' => [1] }] },
        ],
      },
      partials: partials,
    )
  end

  def test_inheritance_with_no_enclosing_loop_leaves_parentloop_nil
    assert_template_result(
      '1. 2. ',
      '{% render "item" for items inherit_forloop %}',
      { 'items' => [1, 2] },
      partials: { 'item' => '{{ forloop.index }}.{{ forloop.parentloop }} ' },
    )
  end

  def test_inheritance_flag_on_non_loop_render_is_ignored
    assert_template_result(
      'fl=;',
      '{% render "item" with value inherit_forloop %}',
      { 'value' => 1 },
      partials: { 'item' => 'fl={{ forloop }};' },
    )
  end
end

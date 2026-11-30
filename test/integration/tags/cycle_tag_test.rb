# frozen_string_literal: true

require 'test_helper'

class CycleTagTest < Minitest::Test
  def test_simple_cycle_inside_for_loop
    template = <<~LIQUID
      {%- for i in (1..3) -%}
        {%- cycle '1', '2', '3' -%}
      {%- endfor -%}
    LIQUID

    assert_template_result("123", template)
  end

  def test_cycle_with_variables_inside_for_loop
    template = <<~LIQUID
      {%- assign a = 1 -%}
      {%- assign b = 2 -%}
      {%- assign c = 3 -%}
      {%- for i in (1..3) -%}
        {% cycle a, b, c %}
      {%- endfor -%}
    LIQUID

    assert_template_result("123", template)
  end

  def test_cycle_named_groups_string
    template = <<~LIQUID
      {%- for i in (1..3) -%}
        {%- cycle 'placeholder1': 1, 2, 3 -%}
        {%- cycle 'placeholder2': 1, 2, 3 -%}
      {%- endfor -%}
    LIQUID

    assert_template_result("112233", template)
  end

  def test_cycle_named_groups_vlookup
    template = <<~LIQUID
      {%- assign placeholder1 = 'placeholder1' -%}
      {%- assign placeholder2 = 'placeholder2' -%}
      {%- for i in (1..3) -%}
        {%- cycle placeholder1: 1, 2, 3 -%}
        {%- cycle placeholder2: 1, 2, 3 -%}
      {%- endfor -%}
    LIQUID

    assert_template_result("112233", template)
  end

  def test_unnamed_cycle_have_independent_counters_when_used_with_lookups
    template = <<~LIQUID
      {%- assign a = "1" -%}
      {%- for i in (1..3) -%}
        {%- cycle a, "2" -%}
        {%- cycle a, "2" -%}
      {%- endfor -%}
    LIQUID

    assert_template_result("112211", template)
  end

  def test_unnamed_cycle_dependent_counter_when_used_with_literal_values
    template = <<~LIQUID
      {%- cycle "1", "2" -%}
      {%- cycle "1", "2" -%}
      {%- cycle "1", "2" -%}
    LIQUID

    assert_template_result("121", template)
  end

  def test_optional_trailing_comma
    template = <<~LIQUID
      {%- cycle "1", "2", -%}
      {%- cycle "1", "2", -%}
      {%- cycle "1", "2", -%}
      {%- cycle "1", -%}
    LIQUID

    assert_template_result("1211", template)
  end

  def test_cycle_tag_without_arguments
    error = assert_raises(Liquid::SyntaxError) do
      Template.parse("{% cycle %}")
    end

    assert_match(/Syntax Error in 'cycle' - Valid syntax: cycle \[name :\] var/, error.message)
  end

  def test_cycle_tag_with_error_mode
    # QuotedFragment is more permissive than what Parser#expression allows.
    template1 = "{% assign 5 = 'b' %}{% cycle .5, .4 %}"
    template2 = "{% cycle .5: 'a', 'b' %}"

    with_error_modes(:lax, :strict) do
      assert_template_result("b", template1)
      assert_template_result("a", template2)
    end

    with_error_modes(:strict2) do
      error1 = assert_raises(Liquid::SyntaxError) { Template.parse(template1) }
      error2 = assert_raises(Liquid::SyntaxError) { Template.parse(template2) }

      assert_match(/Liquid syntax error:/, error1.message)
      assert_match(/Liquid syntax error: \[:dot, "."\] is not a valid expression/, error2.message)
    end
  end

  def test_cycle_with_trailing_elements
    assignments = "{% assign a = 'A' %}{% assign n = 'N' %}"

    template1 = "#{assignments}{% cycle       'a'  'b', 'c' %}"
    template2 = "#{assignments}{% cycle name: 'a'  'b', 'c' %}"
    template3 = "#{assignments}{% cycle name: 'a', 'b'  'c' %}"
    template4 = "#{assignments}{% cycle n  e: 'a', 'b', 'c' %}"
    template5 = "#{assignments}{% cycle n  e  'a', 'b', 'c' %}"

    with_error_modes(:lax, :strict) do
      assert_template_result("a", template1)
      assert_template_result("a", template2)
      assert_template_result("a", template3)
      assert_template_result("N", template4)
      assert_template_result("N", template5)
    end

    with_error_modes(:strict2) do
      error1 = assert_raises(Liquid::SyntaxError) { Template.parse(template1) }
      error2 = assert_raises(Liquid::SyntaxError) { Template.parse(template2) }
      error3 = assert_raises(Liquid::SyntaxError) { Template.parse(template3) }
      error4 = assert_raises(Liquid::SyntaxError) { Template.parse(template4) }
      error5 = assert_raises(Liquid::SyntaxError) { Template.parse(template5) }

      expected_error = /Expected end_of_string but found/

      assert_match(expected_error, error1.message)
      assert_match(expected_error, error2.message)
      assert_match(expected_error, error3.message)
      assert_match(expected_error, error4.message)
      assert_match(expected_error, error5.message)
    end
  end

  def test_cycle_name_with_invalid_expression
    template = <<~LIQUID
      {% for i in (1..3) %}
        {% cycle foo=>bar: "a", "b" %}
      {% endfor %}
    LIQUID

    with_error_modes(:lax, :strict) do
      refute_nil(Template.parse(template))
    end

    with_error_modes(:strict2) do
      error = assert_raises(Liquid::SyntaxError) { Template.parse(template) }
      assert_match(/Unexpected character =/, error.message)
    end
  end

  def test_cycle_variable_with_invalid_expression
    template = <<~LIQUID
      {% for i in (1..3) %}
        {% cycle foo=>bar, "a", "b" %}
      {% endfor %}
    LIQUID

    with_error_modes(:lax, :strict) do
      refute_nil(Template.parse(template))
    end

    with_error_modes(:strict2) do
      error = assert_raises(Liquid::SyntaxError) { Template.parse(template) }
      assert_match(/Unexpected character =/, error.message)
    end
  end

  def test_named_cycle_scope_resets_for_each_group
    template = "{% for group in groups %}{% for item in group %}{% cycle 'shade': 'light', 'dark', scope: group %}{% endfor %}|{% endfor %}"

    with_error_modes(:lax, :strict, :strict2) do
      assert_template_result(
        "light|lightdarklight|",
        template,
        { "groups" => [["A"], ["B1", "B2", "B3"]] },
      )
    end
  end

  def test_unnamed_cycle_scope_resets_for_each_group
    template = "{% for group in groups %}{% for item in group %}{% cycle 'light', 'dark', scope: group %}{% endfor %}|{% endfor %}"

    assert_template_result(
      "light|lightdarklight|",
      template,
      { "groups" => [["A"], ["B1", "B2", "B3"]] },
    )
  end

  def test_cycle_scope_accepts_group_alias_without_a_leading_comma
    template = "{% for group in groups %}{% for item in group %}{% cycle 'shade': 'light', 'dark' group: group, %}{% endfor %}|{% endfor %}"

    assert_template_result(
      "light|lightdarklight|",
      template,
      { "groups" => [["A"], ["B1", "B2", "B3"]] },
    )
  end

  def test_cycle_scope_distinguishes_equal_group_instances
    template = "{% for group in groups %}{% for item in group %}{% cycle 'shade': 'light', 'dark', scope: group %}{% endfor %}|{% endfor %}"

    assert_template_result(
      "light|light|",
      template,
      { "groups" => [["A"], ["A"]] },
    )
  end

  def test_named_cycles_remain_independent_with_the_same_scope
    template = "{% for group in groups %}{% for item in group %}{% cycle 'left': 'L1', 'L2', scope: group %}{% cycle 'right': 'R1', 'R2', scope: group %},{% endfor %}|{% endfor %}"

    assert_template_result(
      "L1R1,|L1R1,L2R2,|",
      template,
      { "groups" => [["A"], ["B1", "B2"]] },
    )
  end

  def test_unscoped_named_cycle_keeps_cross_group_continuity
    template = "{% for group in groups %}{% for item in group %}{% cycle 'shade': 'light', 'dark' %}{% endfor %}|{% endfor %}"

    assert_template_result(
      "light|darklight|",
      template,
      { "groups" => [["A"], ["B1", "B2"]] },
    )
  end

  def test_scoped_cycle_is_not_affected_by_a_same_named_cycle_in_a_partial
    template = [
      "{% for department in departments %}{% for material in department.materials %}",
      "{% cycle 'shade': 'light', 'dark', scope: department.name %}",
      "{% if material.child %}({% include 'child' with material %}){% endif %}",
      "{% unless forloop.last %},{% endunless %}{% endfor %}|{% endfor %}",
    ].join
    partials = {
      "child" => "{% cycle 'shade': 'child-light', 'child-dark', scope: child %}",
    }
    departments = [
      { "name" => "A", "materials" => [{ "child" => false }] },
      { "name" => "B", "materials" => [{ "child" => false }, { "child" => true }, { "child" => false }] },
    ]

    assert_template_result(
      "light|light,dark(child-light),light|",
      template,
      { "departments" => departments },
      partials: partials,
    )
  end

  def test_scoped_cycle_preserves_continue_and_break_boundaries
    template = "{% for group in groups %}{% for item in group.items %}{% if item.skip %}{% continue %}{% endif %}{% cycle 'shade': 'light', 'dark', scope: group.name %}{% if item.stop %}{% break %}{% endif %}{% endfor %}|{% endfor %}"
    groups = [
      { "name" => "A", "items" => [{ "skip" => true }, {}, {}] },
      { "name" => "B", "items" => [{ "stop" => true }, {}] },
    ]

    assert_template_result("lightdark|light|", template, { "groups" => groups })
  end

  def test_scoped_cycle_state_belongs_to_each_render
    template = Template.parse("{% for item in items %}{% cycle 'shade': 'light', 'dark', scope: group %}{% break %}{% endfor %}")

    assert_equal("light", template.render("items" => [1], "group" => "A"))
    assert_equal("light", template.render("items" => [1], "group" => "A"))
  end

  def test_scoped_cycle_state_does_not_leak_after_an_exception
    template = Template.parse("{% for item in items %}{% cycle 'shade': 'light', 'dark', scope: group %}{% if item.fail %}{{ 1 | divided_by: 0 }}{% endif %}{% endfor %}")
    context = Context.build(
      environments: { "items" => [{ "fail" => true }], "group" => "A" },
      rethrow_errors: true,
    )

    assert_raises(Liquid::ZeroDivisionError) { template.render(context) }
    assert_equal("light", template.render("items" => [{ "fail" => false }], "group" => "A"))
  end

  def test_materials_table_cycle_scopes_stripes_by_department
    template = [
      '<table>{% for department in departments %}<tbody data-department="{{ department.name }}">',
      "{% for material in department.materials %}",
      '<tr class="{% cycle \'row\': \'light\', \'dark\', scope: department.id %}"><td>{{ material }}</td></tr>',
      "{% endfor %}</tbody>{% endfor %}</table>",
    ].join
    departments = [
      { "id" => 1, "name" => "A", "materials" => ["A1"] },
      { "id" => 2, "name" => "B", "materials" => ["B1", "B2", "B3"] },
    ]

    assert_template_result(
      '<table><tbody data-department="A"><tr class="light"><td>A1</td></tr></tbody><tbody data-department="B"><tr class="light"><td>B1</td></tr><tr class="dark"><td>B2</td></tr><tr class="light"><td>B3</td></tr></tbody></table>',
      template,
      { "departments" => departments },
    )
  end
end

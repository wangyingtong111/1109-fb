# frozen_string_literal: true

require 'test_helper'

class FragmentRenderTest < Minitest::Test
  include Liquid

  def render_fragments(source, assigns = {}, partials: nil, line_numbers: false)
    environment = Liquid::Environment.build(file_system: StubFileSystem.new(partials || {}))
    template = Liquid::Template.parse(source, environment: environment, line_numbers: line_numbers)
    template.render_fragments(assigns)
  end

  def test_render_fragments_returns_text_identical_to_render
    source = 'Tasks: {{ tasks }} | Status: {{ status }}'
    assigns = { 'tasks' => ['A|B', 'C'], 'status' => 'ok' }

    template = Liquid::Template.parse(source)
    result = template.render_fragments(assigns)

    assert_kind_of(FragmentRenderResult, result)
    assert_equal(template.render(assigns), result.output)
    assert_equal('Tasks: A|BC | Status: ok', result.output)
  end

  def test_plain_render_remains_string_only_and_unaffected
    template = Liquid::Template.parse('{{ tasks }}')
    output = template.render('tasks' => ['A|B', 'C'])

    assert_instance_of(String, output)
    assert_equal('A|BC', output)
  end

  def test_array_value_keeps_structure_and_separator_elements
    result = render_fragments('{{ tasks }}', { 'tasks' => ['A|B', 'C'] })

    assert_equal(['tasks'], result.paths)
    assert_equal(['A|B', 'C'], result.value('tasks'))
    assert_equal('array', result.fragment('tasks').type)
  end

  def test_sibling_scalar_output_is_a_separate_fragment
    result = render_fragments('{{ tasks }}::{{ status }}',
      { 'tasks' => ['A|B', 'C'], 'status' => 'queued' })

    assert_equal(['tasks', 'status'], result.paths)
    assert_equal(['A|B', 'C'], result.value('tasks'))
    assert_equal('queued', result.value('status'))
  end

  def test_successful_empty_array_is_present_and_distinct_from_missing
    result = render_fragments('list={{ items }}', { 'items' => [] })

    assert(result.produced?('items'))
    assert_equal([], result.value('items'))
    assert_equal('array', result.fragment('items').type)
    refute(result.produced?('never_output'))
  end

  def test_missing_fragment_raises_instead_of_defaulting_from_blank_text
    result = render_fragments('{{ items }}', { 'items' => [] })

    error = assert_raises(FragmentNotFound) { result.value('items.first') }
    assert_equal('items.first', error.path)
    assert_nil(result.fragment('items.first'))
  end

  def test_nil_output_is_a_produced_fragment
    result = render_fragments('v={{ maybe }}', {})

    assert(result.produced?('maybe'))
    assert_nil(result.value('maybe'))
    assert_equal('nil', result.fragment('maybe').type)
    assert_equal('', result.fragment('maybe').text)
  end

  def test_each_fragment_records_the_text_appended_to_the_buffer
    result = render_fragments('a={{ word }}b', { 'word' => 'X' })

    fragment = result.fragment('word')
    assert_equal('X', fragment.text)
    assert_equal('a=Xb', result.output)
  end

  def test_capture_intermediates_are_not_delivered_fragments
    source = '{% capture inner %}{{ tasks }}-{{ status }}{% endcapture %}' \
             'OUT:{{ inner }}|TASK:{{ tasks }}'
    result = render_fragments(source, { 'tasks' => ['A|B', 'C'], 'status' => 'ok' })

    assert_equal(['inner', 'tasks'], result.paths)
    assert_equal('A|BC-ok', result.value('inner'))
    assert_equal(['A|B', 'C'], result.value('tasks'))
  end

  def test_render_partial_fragments_are_scoped_under_the_snippet
    result = render_fragments(
      "{% render 'snippet', tasks: tasks %}::{{ status }}",
      { 'tasks' => ['A|B', 'C'], 'status' => 'ok' },
      partials: { 'snippet' => 'P[{{ tasks }}]' },
    )

    assert_equal(['snippet.tasks', 'status'], result.paths)
    assert_equal(['A|B', 'C'], result.value('snippet.tasks'))
    assert_equal('ok', result.value('status'))
    assert_equal('P[A|BC]::ok', result.output)
  end

  def test_repeated_partial_renders_get_unique_paths_and_identical_structure
    result = render_fragments(
      "{% render 'snippet', tasks: tasks %}{% render 'snippet', tasks: tasks %}",
      { 'tasks' => ['A|B', 'C'] },
      partials: { 'snippet' => '{{ tasks }}' },
    )

    assert_equal(['snippet.tasks', 'snippet#1.tasks'], result.paths)
    assert_equal(['A|B', 'C'], result.value('snippet.tasks'))
    assert_equal(['A|B', 'C'], result.value('snippet#1.tasks'))
    assert_equal('A|BCA|BC', result.output)
  end

  def test_same_output_rendered_twice_keeps_stable_structure_per_occurrence
    template = Liquid::Template.parse('{{ tasks }}/{{ tasks }}')
    assigns = { 'tasks' => ['A|B', 'C'] }
    result = template.render_fragments(assigns)

    assert_equal(['tasks', 'tasks#1'], result.paths)
    result.paths.each { |path| assert_equal(['A|B', 'C'], result.value(path)) }
    assert_equal(template.render(assigns), result.output)
  end

  def test_failed_output_records_an_error_fragment_but_keeps_text_render
    source = "a={{ 1 | divided_by: 0 }} b={{ status }}"
    result = render_fragments(source, { 'status' => 'ok' }, line_numbers: true)

    failed = result.fragment(result.paths.first)
    assert_equal('error', failed.type)
    assert_kind_of(Liquid::ZeroDivisionError, failed.error)
    assert_equal(1, failed.line_number)
    assert_equal('status', result.paths.last)
    assert_includes(result.output, 'Liquid error')
    assert_includes(result.output, 'b=ok')
  end

  def test_unknown_variable_is_reported_with_path_and_type_without_breaking_body
    result = render_fragments('x={{ missing }}y={{ status }}z', { 'status' => 'ok' })

    fragment = result.fragment('missing')
    assert_equal('missing', fragment.path)
    assert_equal('nil', fragment.type)
    assert_nil(fragment.value)
    assert_equal('x=y=okz', result.output)
  end

  def test_render_fragments_accepts_a_context_like_render
    template = Liquid::Template.parse('{{ name }}')
    context = Liquid::Context.new('name' => 'bob')
    result = template.render_fragments(context)

    assert_equal('bob', result.output)
    assert_equal('bob', result.value('name'))
  end

  def test_filters_apply_to_value_and_text
    template = Liquid::Template.parse('{{ name | upcase }}')
    result = template.render_fragments({ 'name' => 'bob' })

    assert_equal('BOB', result.value('name'))
    assert_equal('BOB', result.fragment('name').text)
  end

  def test_nested_value_path_uses_lookup_key
    result = render_fragments('{{ user.name }}', { 'user' => { 'name' => 'ada' } })

    assert_equal(['user.name'], result.paths)
    assert_equal('ada', result.value('user.name'))
  end

  def test_blank_template_returns_empty_result_without_fragments
    result = Liquid::Template.parse('').render_fragments({})

    assert_equal('', result.output)
    assert_equal([], result.paths)
  end

  def test_render_fragments_bang_rethrows_render_errors
    template = Liquid::Template.parse('{{ 1 | divided_by: 0 }}')

    assert_raises(Liquid::ZeroDivisionError) do
      template.render_fragments!({})
    end
  end

  def test_render_fragments_accepts_a_callers_output_buffer
    template = Liquid::Template.parse('{{ name }}')
    buffer = +'prefix:'
    result = template.render_fragments({ 'name' => 'bob' }, output: buffer)

    assert_equal('prefix:bob', result.output)
    assert_same(buffer, result.output)
  end

  def test_result_implements_string_conversion
    result = render_fragments('hi {{ name }}', { 'name' => 'x' })

    assert_equal('hi x', result.to_s)
    assert_equal('hi x', result.to_str)
    assert_equal('hi x', '' + result)
  end
end

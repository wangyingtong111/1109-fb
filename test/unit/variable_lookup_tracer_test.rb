# frozen_string_literal: true

require 'test_helper'
require 'liquid/variable_lookup_tracer'

class VariableLookupTracerTest < Minitest::Test
  include Liquid

  # --- run-time recording -------------------------------------------------

  def test_records_only_the_branch_that_actually_runs
    template = Template.parse('{% if cond %}{{ docs[chosen] }}{% else %}{{ fallback }}{% endif %}')
    tracer = VariableLookupTracer.new

    output = template.render(
      { 'cond' => true, 'chosen' => 'B', 'docs' => { 'B' => 'doc-B' }, 'fallback' => 'fb' },
      variable_lookup_tracer: tracer,
    )

    assert_equal('doc-B', output)
    assert_includes(tracer.events.map(&:path), %w[docs B])
    refute_includes(tracer.events.map(&:path), ['fallback'])

    docs_event = tracer.events.find { |event| event.path == %w[docs B] }
    assert_equal(%w[docs B], docs_event.path)
    assert_equal([:static, :dynamic], docs_event.steps.map(&:kind))
    assert(docs_event.steps.all?(&:found?))
    assert_equal('doc-B', docs_event.steps.last.value)
  end

  def test_missing_nested_key_is_located_without_flagging_the_root
    template = Template.parse('{{ docs[chosen] }}')
    tracer = VariableLookupTracer.new

    template.render({ 'chosen' => 'B', 'docs' => { 'A' => 'a' } }, variable_lookup_tracer: tracer)

    event = tracer.events.find { |e| e.path == %w[docs B] }
    assert(event.missing?)
    assert_equal('B', event.missing_step.key)
    root_step = event.steps.first
    assert_equal('docs', root_step.key)
    assert(root_step.found?, 'the docs root must still be reported as present')
    refute_nil(root_step.value)
  end

  def test_missing_root_is_reported_at_the_base_segment
    template = Template.parse('{{ docs[chosen] }}')
    tracer = VariableLookupTracer.new

    template.render({ 'chosen' => 'B' }, variable_lookup_tracer: tracer)

    event = tracer.events.find(&:missing?)
    # Resolution stops at the missing base, mirroring the untraced engine.
    assert_equal(['docs'], event.path)
    assert_equal('docs', event.missing_step.key)
  end

  def test_distinguishes_explicit_nil_from_default_missing
    template = Template.parse('{{ explicit }}|{{ absent }}')
    tracer = VariableLookupTracer.new

    template.render({ 'explicit' => nil }, variable_lookup_tracer: tracer)

    explicit = tracer.events.find { |e| e.path == ['explicit'] }
    absent = tracer.events.find { |e| e.path == ['absent'] }

    refute(explicit.missing?)
    assert(explicit.steps.first.explicit_nil?)
    assert(absent.missing?)
    refute(absent.steps.first.explicit_nil?)
  end

  def test_strict_variables_still_raises_and_records
    template = Template.parse('{{ docs[chosen] }}')
    tracer = VariableLookupTracer.new

    output = template.render(
      { 'chosen' => 'B', 'docs' => { 'A' => 'a' } },
      strict_variables: true, variable_lookup_tracer: tracer,
    )

    assert_equal('', output)
    assert_match(/undefined variable B/, template.errors.first.message)
    event = tracer.events.find(&:missing?)
    assert_equal('B', event.missing_step.key)
  end

  def test_strict_missing_base_records_before_raising
    tracer = VariableLookupTracer.new
    assert_raises(UndefinedVariable) do
      Template.parse('{{ root.x }}').render!({}, strict_variables: true, variable_lookup_tracer: tracer)
    end
    assert_equal(['root'], tracer.events.first.path)
    assert_equal('root', tracer.events.first.missing_step.key)
  end

  def test_command_methods_are_recorded_as_commands
    tracer = VariableLookupTracer.new
    Template.parse('{{ items.size }}|{{ items.first }}').render(
      { 'items' => [1, 2, 3] }, variable_lookup_tracer: tracer,
    )

    size_event = tracer.events.find { |e| e.path == ['items', 'size'] }
    first_event = tracer.events.find { |e| e.path == ['items', 'first'] }
    assert_equal(:command, size_event.steps.last.kind)
    assert_equal(:command, first_event.steps.last.kind)
    assert_equal(3, size_event.steps.last.value)
    assert_equal(1, first_event.steps.last.value)
  end

  def test_traced_output_matches_untraced_output
    source = '{{ a.b }}|{{ list.first }}|{{ missing.here }}'
    assigns = { 'a' => { 'b' => 'x' }, 'list' => [9, 8] }

    baseline = Template.parse(source).render(assigns)
    tracer = VariableLookupTracer.new
    traced = Template.parse(source).render(assigns, variable_lookup_tracer: tracer)

    assert_equal(baseline, traced)
  end

  def test_render_tag_propagates_tracer_into_isolated_context
    file_system = StubFileSystem.new('snippet' => 'inner {{ value }}')
    environment = Liquid::Environment.build(file_system: file_system)
    template = Template.parse("{% render 'snippet', value: outer %}", environment: environment)
    tracer = VariableLookupTracer.new

    template.render({ 'outer' => 'ok' }, variable_lookup_tracer: tracer)

    inner = tracer.events.find { |e| e.path == ['value'] }
    refute_nil(inner)
    assert_equal('snippet', inner.template_name)
  end

  def test_no_tracer_leaves_context_without_recorder
    context = Context.build
    assert_nil(context.variable_lookup_tracer)
  end

  # --- static analysis ----------------------------------------------------

  def test_static_candidates_list_both_branches
    template = Template.parse('{% if cond %}{{ docs[chosen] }}{% else %}{{ fallback }}{% endif %}')

    paths = VariableLookupTracer.static_candidates(template).map(&:path)

    assert_includes(paths, ['cond'])
    assert_includes(paths, ['docs', VariableLookupTracer::StaticCandidate::DYNAMIC])
    assert_includes(paths, ['chosen'])
    assert_includes(paths, ['fallback'])
  end

  def test_static_analysis_does_not_render_or_evaluate
    source = '{% if boom %}{{ docs[chosen] }}{% endif %}'
    template = Template.parse(source)

    # No assigns and no render call: static analysis must still succeed and
    # must not resolve `chosen` to a concrete key.
    paths = VariableLookupTracer.static_candidates(template).map(&:path)
    assert_includes(paths, ['boom'])
    assert_includes(paths, ['docs', VariableLookupTracer::StaticCandidate::DYNAMIC])
    assert_includes(paths, ['chosen'])
  end

  def test_static_candidates_are_deduplicated
    template = Template.parse('{{ a }}{{ a }}{{ a.b }}')
    paths = VariableLookupTracer.static_candidates(template).map(&:path)
    assert_equal([['a'], ['a', 'b']], paths)
  end

  def test_static_candidates_cover_loops_conditions_and_assigns
    source = <<~LIQUID
      {% assign total = cart.total %}
      {% for item in cart.items %}{{ item.name }}{% endfor %}
      {% if user.active %}A{% else %}B{% endif %}
    LIQUID
    paths = VariableLookupTracer.static_candidates(Template.parse(source)).map(&:path)

    assert_includes(paths, ['cart', 'total'])
    assert_includes(paths, ['cart', 'items'])
    assert_includes(paths, ['item', 'name'])
    assert_includes(paths, ['user', 'active'])
  end
end

# frozen_string_literal: true

require 'test_helper'

class RenderCallOptionsTest < Minitest::Test
  include Liquid

  PARTIALS = {
    'ticket_snippet' => 'ticket:{{ ticket_id }}',
    'outer_snippet' => "outer:{{ outer_missing }}|{% render 'inner_snippet', inner_var: inner_var %}",
    'inner_snippet' => 'inner:{{ inner_var }}',
  }.freeze

  def environment
    Liquid::Environment.build(file_system: StubFileSystem.new(PARTIALS))
  end

  def context(assigns = {}, env = environment)
    Liquid::Context.new(assigns, {}, {}, false, nil, {}, env)
  end

  def test_strict_preview_raises_a_locatable_error_from_inside_the_snippet
    template = Template.parse('before {% render "ticket_snippet" %} after', environment: environment, line_numbers: true)
    ctx = context

    error = assert_raises(Liquid::UndefinedVariable) do
      template.render!(ctx, strict_variables: true)
    end

    assert_equal(1, error.line_number)
    assert_equal('ticket_snippet', error.template_name)
    assert_match(/undefined variable ticket_id/, error.message)
  end

  def test_strict_option_does_not_leak_onto_the_reused_context_after_a_raise
    template = Template.parse('{% render "ticket_snippet" %}', environment: environment)
    ctx = context

    assert_raises(Liquid::UndefinedVariable) do
      template.render!(ctx, strict_variables: true)
    end

    refute(ctx.strict_variables)
    assert_empty(template.errors)
    assert_empty(ctx.errors)
  end

  def test_business_render_after_a_failed_preview_collects_its_own_missing_value_hint
    template = Template.parse('before {% render "ticket_snippet" %} after', environment: environment)
    ctx = context

    assert_raises(Liquid::UndefinedVariable) do
      template.render!(ctx, strict_variables: true)
    end

    strict_output = template.render(ctx, strict_variables: true)
    assert_equal('before ticket: after', strict_output)
    assert_equal(1, template.errors.count)
    assert_instance_of(Liquid::UndefinedVariable, template.errors.first)
    refute(ctx.strict_variables)

    normal_output = template.render(ctx)
    assert_equal('before ticket: after', normal_output)
    assert_empty(template.errors)
  end

  def test_filling_the_input_lets_the_same_template_and_context_render_normally
    env = environment
    template = Template.parse('{% render "ticket_snippet", ticket_id: ticket_id %}', environment: env)
    missing_context = context({}, env)
    filled_context = context({ 'ticket_id' => 'T-42' }, env)

    assert_raises(Liquid::UndefinedVariable) do
      template.render!(missing_context, strict_variables: true)
    end

    assert_equal('ticket:T-42', template.render(filled_context))
    assert_equal('ticket:T-42', template.render!(filled_context, strict_variables: true))
    refute(filled_context.strict_variables)
    assert_empty(template.errors)
  end

  def test_strict_render_inside_a_fragment_restores_the_outer_options
    # The outer snippet receives the value it forwards to the nested snippet.
    outer_template = Template.parse('{% render "outer_snippet", inner_var: inner_var %}', environment: environment, line_numbers: true)
    ctx = context({ 'inner_var' => 'yes' })

    assert_raises(Liquid::UndefinedVariable) do
      outer_template.render!(ctx, strict_variables: true)
    end

    refute(ctx.strict_variables)
    assert_empty(outer_template.errors)

    output = outer_template.render(ctx)
    assert_equal('outer:|inner:yes', output)
    assert_empty(outer_template.errors)
  end

  def test_interleaved_previews_with_shared_template_keep_contexts_isolated
    template = Template.parse('{{ person }}:{{ ticket_id }}', environment: environment)
    alice = context({ 'person' => 'alice' })
    bob = context({ 'person' => 'bob', 'ticket_id' => 'B-1' })

    assert_raises(Liquid::UndefinedVariable) do
      template.render!(alice, strict_variables: true)
    end

    assert_equal('bob:B-1', template.render!(bob, strict_variables: true))
    assert_equal('alice:', template.render(alice))

    refute(alice.strict_variables)
    refute(bob.strict_variables)
    assert_empty(template.errors)
  end

  def test_strict_mode_enabled_explicitly_on_the_context_keeps_working
    env = environment
    ctx = context({ 'present' => 1 }, env)
    ctx.strict_variables = true
    template = Template.parse('{{ present }} {{ missing }}', environment: env)

    output = template.render(ctx)

    assert_equal('1 ', output)
    assert_equal(1, template.errors.count)
    assert_instance_of(Liquid::UndefinedVariable, template.errors.first)
    assert(ctx.strict_variables)
  end

  def test_explicitly_turning_strictness_off_for_one_call_is_restored_afterwards
    env = environment
    ctx = context({ 'present' => 1 }, env)
    ctx.strict_variables = true
    template = Template.parse('{{ present }} {{ missing }}', environment: env)

    output = template.render(ctx, strict_variables: false)

    assert_equal('1 ', output)
    assert_empty(template.errors)
    assert(ctx.strict_variables)
  end

  def test_render_bang_rethrow_only_applies_to_its_own_call
    template = Template.parse('{{ missing }}', environment: environment)
    ctx = context

    assert_raises(Liquid::UndefinedVariable) do
      template.render!(ctx, strict_variables: true)
    end

    output = template.render(ctx)
    assert_equal('', output)
    assert_empty(template.errors)
  end

  def test_strict_and_normal_renders_interleaved_on_one_context_keep_errors_isolated
    template = Template.parse('{{ a }} {{ b }}', environment: environment)
    ctx = context({ 'a' => 1 })

    strict_output = template.render(ctx, strict_variables: true)
    assert_equal('1 ', strict_output)
    assert_equal(1, template.errors.count)

    normal_output = template.render(ctx)
    assert_equal('1 ', normal_output)
    assert_empty(template.errors)

    second_strict_output = template.render(ctx, strict_variables: true)
    assert_equal('1 ', second_strict_output)
    assert_equal(1, template.errors.count)
    refute(ctx.strict_variables)
  end
end

# frozen_string_literal: true

require 'test_helper'

class CaptureSafeTest < Minitest::Test
  include Liquid

  class BoomDrop < Liquid::Drop
    def explode
      raise Liquid::StandardError, 'boom'
    end
  end

  # Mirrors the critical-templates-01 probe: the capture sits inside a single
  # for iteration, produces a prefix and then the body hits a `break`.
  def break_template(safe_selector: nil)
    capture_markup = safe_selector ? "capture memo #{safe_selector}" : 'capture memo'
    "{% for x in (1..1) %}{% #{capture_markup} %}prefix{% break %}{% endcapture %}{% endfor %}{{ memo }}"
  end

  def complete_template(safe_selector: nil)
    capture_markup = safe_selector ? "capture memo #{safe_selector}" : 'capture memo'
    "{% for x in (1..1) %}{% #{capture_markup} %}prefixdone{% endcapture %}{% endfor %}{{ memo }}"
  end

  def render_template(source, assigns = {})
    template = Liquid::Template.parse(source)
    output = template.render(assigns)
    [output, template]
  end

  def latest_report(template)
    template.registers[:capture_reports]&.last
  end

  def test_legacy_capture_keeps_old_partial_behavior_without_selection
    output, = render_template(break_template, 'memo' => 'approved')
    assert_equal('prefix', output)
  end

  def test_legacy_capture_publishes_complete_body
    output, = render_template(complete_template, 'memo' => 'approved')
    assert_equal('prefixdone', output)
  end

  def test_safe_tag_keeps_previous_approved_value_on_break
    output, template = render_template(break_template(safe_selector: 'safe'), 'memo' => 'approved')

    assert_equal('approved', output)

    report = latest_report(template)
    assert_kind_of(Liquid::CaptureReport, report)
    assert_equal('memo', report.name)
    assert_predicate(report, :failed?)
    assert_equal(:interrupted, report.reason)
    assert_equal(:failed, report.status)
    assert_equal('prefix', report.content)
    assert_equal('approved', report.previous)
    refute(report.published?)
    assert_predicate(report, :interrupted?)

    assert_equal(:failed, template.registers[:capture_status]['memo'])
    assert_empty(template.errors)
  end

  def test_safe_tag_publishes_complete_body_and_reports_completion
    output, template = render_template(complete_template(safe_selector: 'safe'), 'memo' => 'approved')

    assert_equal('prefixdone', output)

    report = latest_report(template)
    assert_predicate(report, :completed?)
    assert_equal(:completed, report.reason)
    assert_equal('prefixdone', report.content)
    assert_equal('approved', report.previous)
    assert(report.published?)
    assert_equal(:completed, template.registers[:capture_status]['memo'])
  end

  def test_safe_selector_aliases_are_accepted
    %w[flow_safe flow-safe transactional atomic].each do |selector|
      output, template = render_template(break_template(safe_selector: selector), 'memo' => 'approved')
      assert_equal('approved', output, "selector #{selector} should preserve approved")
      assert_predicate(latest_report(template), :failed?, "selector #{selector} should report failure")
    end
  end

  def test_safe_capture_preserves_previous_value_on_continue_interrupt
    source = <<~LIQUID.strip
      {% for item in (1..2) %}
        {% capture memo safe %}prefix{% continue %}{% endcapture %}
      {% endfor %}{{ memo }}
    LIQUID
    output, template = render_template(source, 'memo' => 'approved')

    assert_equal('approved', output)
    reports = template.registers[:capture_reports]
    assert_equal(2, reports.length)
    assert(reports.all? { |report| report.failed? && report.interrupted? })
    assert_equal({ 'memo' => :failed }, template.registers[:capture_status])
  end

  def test_register_policy_enables_safe_capture_for_plain_templates
    template = Liquid::Template.parse(break_template)
    output = template.render({ 'memo' => 'approved' }, registers: { flow_safe_capture: true })

    assert_equal('approved', output)
    report = latest_report(template)
    assert_predicate(report, :failed?)
    assert_equal(:interrupted, report.reason)
    assert_equal('prefix', report.content)
    assert_equal('approved', report.previous)
  end

  def test_capture_mode_register_selects_safe_convention
    template = Liquid::Template.parse(break_template)
    output = template.render({ 'memo' => 'approved' }, registers: { capture_mode: :safe })
    assert_equal('approved', output)
    assert_predicate(latest_report(template), :failed?)
  end

  def test_render_option_policy_key_selects_safe_convention
    template = Liquid::Template.parse(break_template)
    output = template.render({ 'memo' => 'approved' }, flow_safe_capture: true)
    assert_equal('approved', output)
    assert_predicate(latest_report(template), :failed?)
  end

  def test_legacy_tag_selector_overrides_render_wide_safe_policy
    template = Liquid::Template.parse(break_template(safe_selector: 'legacy'))
    output = template.render({ 'memo' => 'approved' }, registers: { flow_safe_capture: true })

    # The explicit legacy tag keeps the old capture output contract.
    assert_equal('prefix', output)
    assert_nil(template.registers[:capture_reports])
  end

  def test_complete_empty_safe_capture_publishes_empty_string
    source = '{% capture memo safe %}{% endcapture %}[{{ memo }}]'
    output, template = render_template(source, 'memo' => 'approved')

    assert_equal('[]', output)
    report = latest_report(template)
    assert_predicate(report, :completed?)
    assert_equal('', report.content)
    assert_equal('approved', report.previous)
    assert(report.published?)
    assert_equal(:completed, template.registers[:capture_status]['memo'])
  end

  def test_safe_capture_preserves_previous_value_on_runtime_error
    source = '{% capture memo safe %}prefix{{ boom.explode }}suffix{% endcapture %}memo=[{{ memo }}]'
    template = Liquid::Template.parse(source)
    output = template.render({ 'memo' => 'approved', 'boom' => BoomDrop.new })

    assert_equal('memo=[approved]', output)

    report = latest_report(template)
    assert_predicate(report, :failed?)
    assert_equal(:error, report.reason)
    assert_predicate(report, :error?)
    assert_includes(report.errors.first.message, 'boom')
    assert(report.content.start_with?('prefix'))
    assert(report.content.include?('boom'))
    assert(report.content.end_with?('suffix'))
    assert_equal('approved', report.previous)
    refute(report.published?)

    # Error counting keeps flowing through the normal Liquid error channel.
    assert_equal(1, template.errors.length)
    assert_instance_of(Liquid::StandardError, template.errors.first)
    assert_equal(:failed, template.registers[:capture_status]['memo'])
  end

  def test_each_nested_capture_reports_its_own_round_separately
    source = <<~LIQUID.strip
      {% for x in (1..1) %}
        {% capture outer safe %}outer-prefix
          {% capture inner safe %}inner-prefix{% break %}{% endcapture %}
        {% endcapture %}
      {% endfor %}outer=[{{ outer }}] inner=[{{ inner }}]
    LIQUID
    output, template = render_template(source, { 'outer' => 'outer-old', 'inner' => 'inner-old' })

    assert_equal('outer=[outer-old] inner=[inner-old]', output)

    reports = template.registers[:capture_reports]
    assert_equal(%w[inner outer], reports.map(&:name))

    inner = reports.find { |report| report.name == 'inner' }
    outer = reports.find { |report| report.name == 'outer' }

    assert_predicate(inner, :failed?)
    assert_equal('inner-prefix', inner.content)
    assert_equal('inner-old', inner.previous)

    assert_predicate(outer, :failed?)
    assert_equal('outer-prefix', outer.content.strip)
    assert_equal('outer-old', outer.previous)
  end

  def test_safe_capture_keeps_bytes_based_assign_score_limits
    template = Liquid::Template.parse('{% capture foo safe %}すごい{% endcapture %}')
    template.render!
    assert_equal(9, template.resource_limits.assign_score)
  end

  def test_safe_capture_temp_buffer_still_hits_assign_score_limit
    template = Liquid::Template.parse('{% capture memo safe %}0123456789{% endcapture %}')
    template.instance_variable_set(:@resource_limits, Liquid::ResourceLimits.new(assign_score_limit: 4))

    assert_raises(Liquid::MemoryError) do
      template.render!('memo' => 'approved')
    end
  end

  def test_safe_capture_works_through_context_registers
    template = Liquid::Template.parse(break_template(safe_selector: 'safe'))
    registers = Liquid::Registers.new
    context = Liquid::Context.build(
      static_environments: { 'memo' => 'approved' },
      registers: registers,
    )
    output = template.render(context)

    assert_equal('approved', output)
    assert_predicate(registers.static[:capture_reports].last, :failed?)
  end

  def test_headline_acceptance_case_with_assert_template_result
    assert_template_result(
      'approved',
      break_template(safe_selector: 'safe'),
      { 'memo' => 'approved' },
    )
  end
end

# frozen_string_literal: true

require 'test_helper'

class RunReceiptTest < Minitest::Test
  include Liquid

  module StampFilter
    class << self
      attr_accessor :counter
    end

    def stamp(_input)
      StampFilter.counter += 1
    end
  end

  module BoomFilter
    def boom(input)
      raise Liquid::ArgumentError, "rejected #{input}"
    end
  end

  module NeverUsedFilter
    def never_used(input)
      input
    end
  end

  def setup
    StampFilter.counter = 0
  end

  def test_render_without_option_records_nothing
    template = Template.parse("{{ 'post' | stamp }}", environment: environment)

    assert_equal("1", template.render)
    assert_nil(template.receipt)
    assert_equal(1, StampFilter.counter)
  end

  def test_receipt_records_real_input_and_filter_arguments
    template = Template.parse("{{ post.title | replace: 'a', 'b' | upcase }}")

    assert_equal("BBNBNB", template.render({ 'post' => { 'title' => 'banana' } }, receipt: true))

    receipt = template.receipt
    replace, upcase = receipt.invocations

    assert_equal("replace", replace.filter_name)
    assert_equal("banana", replace.input)
    assert_equal(["a", "b"], replace.arguments)
    assert_equal("bbnbnb", replace.output)

    assert_equal("upcase", upcase.filter_name)
    assert_equal("bbnbnb", upcase.input)
    assert_equal("BBNBNB", upcase.output)
  end

  def test_receipt_does_not_reinvoke_filters
    template = Template.parse("{{ 'post' | stamp }}", environment: environment)

    assert_equal("1", template.render({}, receipt: true))

    receipt = template.receipt
    assert_equal(1, receipt.invocations.first.output)
    assert_equal(1, receipt.call_count('stamp'))
    assert_equal(1, StampFilter.counter)

    assert_same(receipt, template.receipt)
    assert_same(receipt, template.receipt)
    assert_equal(1, StampFilter.counter)
  end

  def test_independent_render_gets_next_number_and_new_receipt
    template = Template.parse("{{ 'post' | stamp }}", environment: environment)

    assert_equal("1", template.render({}, receipt: true))
    first_receipt = template.receipt

    assert_equal("2", template.render({}, receipt: true))
    refute_same(first_receipt, template.receipt)
    assert_equal(2, template.receipt.invocations.first.output)
  end

  def test_two_segments_do_not_shift_the_first_output
    template = Template.parse("{{ 'a' | stamp }} {{ 'b' | stamp }}", environment: environment)

    assert_equal("1 2", template.render({}, receipt: true))
    assert_equal(2, template.receipt.call_count('stamp'))
    assert_equal(1, template.receipt.variables[0].output)
    assert_equal(2, template.receipt.variables[1].output)
  end

  def test_earlier_stage_value_survives_a_later_filter_failure
    template = Template.parse("{{ 'post' | stamp | boom | upcase }}", environment: environment)
    template.render({}, receipt: true)

    receipt = template.receipt
    assert_equal(1, receipt.invocations[0].output)
    assert(receipt.invocations[1].failed?)
    assert_equal(1, receipt.invocations[1].input)

    trace = receipt.variables.first
    assert_equal([:executed, :failed, :skipped], trace.steps.map(&:status))
    assert(trace.failed?)

    error_record = receipt.errors.first
    assert_match("rejected 1", error_record.error.message)
    assert_equal(1, error_record.value)
  end

  def test_subtemplate_error_carries_source_path_and_value
    file_system = StubFileSystem.new('snippets/card' => "{{ post | boom }}")
    sub_environment = Liquid::Environment.build(file_system: file_system) do |env|
      env.register_filter(BoomFilter)
    end
    template = Template.parse("{% include 'snippets/card' %}", environment: sub_environment)
    registers = Liquid::Registers.new(file_system: file_system)
    context = Liquid::Context.build(
      static_environments: { 'post' => 'hello' },
      registers: registers,
      environment: sub_environment,
    )

    template.render(context, receipt: true)

    error_record = template.receipt.errors.first
    assert_equal('snippets/card', error_record.template_name)
    assert_equal('hello', error_record.value)
  end

  def test_unrelated_fields_are_not_invoked_for_the_receipt
    calls = 0
    spy = -> { calls += 1 }
    template = Template.parse("{{ 'post' | stamp }}", environment: environment)

    template.render({ 'unrelated' => spy }, receipt: true)
    template.receipt.invocations
    template.receipt.unused_filters

    assert_equal(0, calls)
  end

  def test_registered_but_never_run_filter_is_locatable
    template = Template.parse("{{ 'post' | stamp }}", environment: environment)
    template.render({}, receipt: true)

    receipt = template.receipt
    assert(receipt.invoked?('stamp'))
    assert_includes(receipt.registered_filters, 'never_used')
    assert_includes(receipt.unused_filters, 'never_used')
    refute_includes(receipt.unused_filters, 'stamp')
  end

  def test_business_fields_remain_readable_with_receipt
    template = Template.parse("{{ shop.name }}: {{ 'post' | stamp }}", environment: environment)

    assert_equal("shopify: 1", template.render({ 'shop' => { 'name' => 'shopify' } }, receipt: true))
  end

  def test_receipt_available_with_rethrowing_render
    template = Template.parse("{{ 'post' | stamp }}", environment: environment)

    assert_equal("1", template.render!({}, receipt: true))
    assert_equal(1, template.receipt.call_count('stamp'))
  end

  private

  def environment
    @environment ||= Liquid::Environment.build do |env|
      env.register_filter(StampFilter)
      env.register_filter(BoomFilter)
      env.register_filter(NeverUsedFilter)
    end
  end
end

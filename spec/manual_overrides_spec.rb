require 'spec_helper'
require 'dentaku'

RSpec.describe 'manual overrides in batch calculations' do
  let(:calculator) { Dentaku::Calculator.new.store(base: 3) }

  it 'keeps the original formula and restores it after the override is removed' do
    solver = calculator.batch(area: 'base * 2', total: 'area + 1')

    first = solver.solve_with_reasons(overrides: { area: 0 }, reasons: { area: 'supervisor' })
    expect(first[:area]).to include(value: 0, source: :manual, reason: 'supervisor', formula: 'base * 2')
    expect(first[:total]).to include(value: 1, status: :success)
    expect(first.flat[:area].dependencies).to be_empty

    solver.clear_override(:area, reason: 'note withdrawn')
    second = solver.solve_with_reasons

    expect(second[:area]).to include(value: 6, source: :formula, formula: 'base * 2')
    expect(second[:area].override_removed?).to be true
    expect(second[:area].previous_override[:previous_value]).to eq(0)
    expect(second[:total]).to include(value: 7, status: :success)
    expect(second[:total].dependencies).to include(:area)
  end

  it 'does not fall back to the old manual value when the restored input is missing' do
    solver = calculator.batch(area: 'base * 2', total: 'area + 1', independent: '3')
    solver.solve_with_reasons(overrides: { area: 0 })

    calculator.clear
    solver.clear_override(:area)
    result = solver.solve_with_reasons

    expect(result[:area]).to include(value: :undefined, status: :failure)
    expect(result[:area].override_removed?).to be true
    expect(result[:total]).to include(value: :undefined, status: :blocked, blocked_by: [:area])
    expect(result[:independent]).to include(value: 3, status: :success)
  end

  it 'allows an unoverridden trial from the same formula table without sharing state' do
    original = calculator.batch(area: 'base * 2', total: 'area + 1')
    overridden = original.fork(area: 0)
    plain = original.without_overrides

    expect(overridden.solve_with_reasons[:total].value).to eq(1)
    expect(plain.solve_with_reasons[:total].value).to eq(7)
    expect(overridden.solve_with_reasons[:total].value).to eq(1)
    expect(original.formulas).to eq(area: 'base * 2', total: 'area + 1')
  end

  it 'does not reevaluate confirmed independent rows when an override is removed' do
    calls = 0
    calculator.add_function(:register_device, :numeric, ->(value) { calls += 1; value })
    solver = calculator.batch(area: 'base * 2', total: 'area + 1', equipment: 'REGISTER_DEVICE(7)')

    solver.solve_with_reasons(overrides: { area: 0 })
    expect(calls).to eq(1)

    solver.clear_override(:area)
    result = solver.solve_with_reasons

    expect(result[:total].value).to eq(7)
    expect(result[:equipment].value).to eq(7)
    expect(calls).to eq(1)
  end

  it 'rechecks a guard that did not use the overridden row in the previous round' do
    calculator.store(force: false)
    solver = calculator.batch(area: 'base * 2', total: 'IF(force, area + 1, 0)')

    before = solver.solve_with_reasons(overrides: { area: 0 })
    expect(before[:total]).to include(value: 0, status: :success)
    expect(before[:total].dependencies).to eq(['force'])

    calculator.store(force: true)
    solver.clear_override(:area)
    after = solver.solve_with_reasons

    expect(after[:total]).to include(value: 7, status: :success)
    expect(after[:total].dependencies).to include(:area)
  end

  it 'does not execute an untriggered provider while invalidating a row' do
    calls = 0
    calculator.store(use_provider: false)
    calculator.add_function(:lookup, :numeric, ->(value) { calls += 1; value })
    solver = calculator.batch(
      area: 'base * 2',
      guarded: 'IF(use_provider, LOOKUP(area), 0)'
    )

    solver.solve_with_reasons(overrides: { area: 0 })
    solver.clear_override(:area)
    result = solver.solve_with_reasons

    expect(result[:guarded].value).to eq(0)
    expect(calls).to eq(0)
  end
end

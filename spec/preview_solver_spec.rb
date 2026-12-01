require 'spec_helper'
require 'dentaku'
require 'dentaku/calculator'
require 'dentaku/preview_solver'

RSpec.describe Dentaku::PreviewSolver do
  let(:calculator) { Dentaku::Calculator.new }
  let(:lookups) { [] }

  before do
    calls = lookups
    calculator.add_function(:lookup, :numeric, -> { calls << :lookup; 42 }, volatile: true)
  end

  let(:formulas) do
    {
      standard: 10,
      manual: "LOOKUP()",
      total: "IF(force, manual, standard)"
    }
  end

  it 'previews a single target without touching untaken branches' do
    result = calculator.preview(formulas, targets: [:total], context: { force: false })
    expect(result.values).to eq(total: 10)
    expect(result[:total]).to eq(10)
    expect(lookups).to be_empty
    expect(result.trace).to eq(total: [:standard])
    expect(result.explain(:total)).to eq("total = 10 (via standard)")
  end

  it 'adopts the manual branch once the operator forces it' do
    first = calculator.preview(formulas, targets: [:total], context: { force: false })
    expect(first.values).to eq(total: 10)
    expect(lookups).to be_empty

    second = calculator.preview(formulas, targets: [:total], context: { force: true })
    expect(second.values).to eq(total: 42)
    expect(second.trace).to eq(total: [:manual])
    expect(second.explain(:total)).to eq("total = 42 (via manual)")
    expect(lookups.length).to eq(1)
  end

  it 'leaves unevaluated formulas out of the result' do
    result = calculator.preview(formulas, targets: [:total], context: { force: false })
    expect(result.values.keys).to eq([:total])
    expect(result.to_h).to eq(total: 10)
  end

  it 'reuses a shared provider within one run' do
    shared = { manual: "LOOKUP()", a: "manual + 1", b: "manual * 2" }
    result = calculator.preview(shared, targets: [:a, :b])
    expect(result.values).to eq(a: 43, b: 84)
    expect(lookups.length).to eq(1)
    expect(result.trace).to eq(a: [:manual], b: [:manual])
  end

  it 'points out which guard field was not provided' do
    expect {
      calculator.preview!(formulas, targets: [:total])
    }.to raise_error(Dentaku::UnboundVariableError, /force/)
  end

  it 'reports unbound targets without filling the table' do
    handled = []
    result = calculator.preview(formulas, targets: [:total]) { |ex| handled << ex }
    expect(result.values).to eq({})
    expect(result.errors[:total]).to be_a(Dentaku::UnboundVariableError)
    expect(result.errors[:total].unbound_variables).to eq(["force"])
    expect(result.errors[:total].assigned_to).to eq(:total)
    expect(handled).to eq([result.errors[:total]])
  end

  it 'starts every run with a fresh memo' do
    calls = 0
    provider = -> { calls += 1; 7 }
    formulas = { total: "seed + 1" }
    first = calculator.preview(formulas, targets: [:total], context: { seed: provider })
    second = calculator.preview(formulas, targets: [:total], context: { seed: provider })
    expect(first.values).to eq(total: 8)
    expect(second.values).to eq(total: 8)
    expect(calls).to eq(2)
  end

  it 'forgets the previous run error handler' do
    handled = []
    calculator.preview({ total: "missing + 1" }, targets: [:total]) { |ex| handled << ex }
    expect(handled.length).to eq(1)

    result = calculator.preview({ total: "missing + 1" }, targets: [:total])
    expect(handled.length).to eq(1)
    expect(result.errors.keys).to eq([:total])
  end

  it 'resolves targets straight from the given inputs' do
    result = calculator.preview({ total: "seed * 2" }, targets: [:total, :seed], context: { seed: 5 })
    expect(result.values).to eq(total: 10, seed: 5)
    expect(result.trace).to eq(total: [], seed: [])
    expect(result.explain(:seed)).to eq("seed = 5 (directly from the given inputs)")
  end

  it 'records the taken path through chained formulas' do
    chained = { c: "1", b: "c + 1", a: "b + 1", unused: "LOOKUP()" }
    result = calculator.preview(chained, targets: [:a])
    expect(result.values).to eq(a: 3)
    expect(result.trace).to eq(a: [:b, :c])
    expect(lookups).to be_empty
  end

  it 'raises on circular references reached during a run' do
    expect {
      calculator.preview!({ a: "b + 1", b: "a + 1" }, targets: [:a])
    }.to raise_error(TSort::Cyclic)
  end

  it 'ignores cycles on branches that are not taken' do
    formulas = { a: "b + 1", b: "a + 1", total: "IF(flag, a, 1)" }
    result = calculator.preview(formulas, targets: [:total], context: { flag: false })
    expect(result.values).to eq(total: 1)
  end

  it 'honors values stored on the calculator' do
    calculator.store(force: true)
    result = calculator.preview(formulas, targets: [:total])
    expect(result.values).to eq(total: 42)
    expect(lookups.length).to eq(1)
  end
end

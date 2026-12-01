require 'spec_helper'
require 'dentaku'

RSpec.describe Dentaku::Calculator do
  let(:calculator) { Dentaku::Calculator.new }

  describe '#solve_with_reasons' do
    it 'keeps direct failures, their replacement values, and their root causes' do
      calculator.store(base: 10, fee: 4)
      results = calculator.solve_with_reasons(
        cost: 'base / units',
        tax: 'cost * 2',
        grand: 'tax + fee',
        independent: '3',
        units: 0
      ) { 0 }

      expect(results[:cost][:status]).to eq(:failure)
      expect(results[:cost][:value]).to eq(0)
      expect(results[:tax][:status]).to eq(:blocked)
      expect(results[:grand][:status]).to eq(:blocked)
      expect(results[:grand][:value]).to eq(:undefined)
      expect(results[:grand][:blocked_by]).to eq([:cost])
      expect(results[:grand][:causes].first.path).to eq([:grand, :tax, :cost])
      expect(results[:independent]).to include(status: :success, value: 3)
    end

    it 'does not trace a dependency that the selected guard branch skips' do
      calculator.store(base: 10, fee: 4)
      results = calculator.solve_with_reasons(
        cost: 'base / units',
        tax: 'IF(uses_cost, cost * 2, 0)',
        grand: 'tax + fee',
        uses_cost: false,
        units: 0
      ) { 0 }

      expect(results[:tax]).to include(status: :success, value: 0)
      expect(results[:grand]).to include(status: :success, value: 4)
    end

    it 'retains every root failure behind a blocked result' do
      calculator.store(base: 10, fee_base: 8)
      results = calculator.solve_with_reasons(
        cost: 'base / units',
        tax: 'cost * 2',
        fee: 'fee_base / fee_units',
        grand: 'tax + fee',
        units: 0,
        fee_units: 0
      ) { 0 }

      expect(results[:grand][:blocked_by]).to contain_exactly(:cost, :fee)
    end

    it 'reports cycles by their business keys' do
      results = calculator.solve_with_reasons(
        rows: {
          a: 'rows.b + 1',
          b: 'rows.a + 1'
        }
      )

      expect(results[:"rows.a"][:status]).to eq(:failure)
      expect(results[:"rows.a"][:cycle]).to eq([:"rows.a", :"rows.b"])
      expect(results[:rows][:b][:cycle]).to eq([:"rows.a", :"rows.b"])
    end

    it 'treats real zeroes as successful upstream values' do
      results = calculator.solve_with_reasons(zero: '0', one: 'zero + 1')

      expect(results[:zero]).to include(status: :success, value: 0)
      expect(results[:one]).to include(status: :success, value: 1)
    end

    it 'leaves ordinary solve callback substitution unchanged' do
      calculator.store(base: 10, fee: 4)
      results = calculator.solve(
        cost: 'base / units',
        tax: 'cost * 2',
        grand: 'tax + fee',
        units: 0
      ) { 0 }

      expect(results).to include(cost: 0, tax: 0, grand: 4)
    end
  end
end

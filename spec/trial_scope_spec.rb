require 'spec_helper'
require 'dentaku'

describe Dentaku::Calculator do
  describe 'transactional trial scopes' do
    # Mirrors the critical dentaku-06 acceptance timeline: a stored baseline,
    # a temporary override, a business function that registers a value for
    # a later row, and a failure after that registration.
    def probe_run(nested)
      calculator = described_class.new
      calculator.store(base: 2)
      calculator.store(denom: 0)
      calculator.add_function(:stamp, :numeric, ->(value) { calculator.store(stamp: 9); value })
      expression = nested ? 'STAMP(base) + (9 / denom)' : 'base+1'

      begin
        calculator.evaluate!(expression, base: 8)
      rescue StandardError
        # the failed call only yields a placeholder to the caller; state is
        # always confirmed through normal formula reads afterwards
      end

      [calculator.evaluate!('base'), calculator.memory.key?('stamp')]
    end

    it 'keeps the baseline after a flat temporary evaluation' do
      expect(probe_run(false)).to eq([2, false])
    end

    it 'isolates values a function registered before a later failure' do
      expect(probe_run(true)).to eq([2, false])
    end

    it 'rolls back temporary input overrides after a successful evaluation' do
      calculator = described_class.new.store(base: 2)
      expect(calculator.evaluate!('base + 1', base: 8)).to eq(9)
      expect(calculator.evaluate!('base')).to eq(2)
      expect(calculator.memory.keys).to eq(%w[base])
    end

    it 'rolls back function-registered keys when evaluation fails' do
      calculator = described_class.new
      calculator.store(base: 2, denom: 0)
      calculator.add_function(:stamp, :numeric, ->(value) { calculator.store(stamp: 9); value })

      expect { calculator.evaluate!('STAMP(base) + (9 / denom)', base: 8) }
        .to raise_error(Dentaku::ZeroDivisionError)

      expect(calculator.evaluate!('base')).to eq(2)
      expect(calculator.memory.key?('stamp')).to be(false)
      expect(calculator.memory.keys).to eq(%w[base denom])
    end

    it 'completes on the second run once the missing input is supplied' do
      calculator = described_class.new
      calculator.store(base: 2)
      calculator.add_function(:stamp, :numeric, ->(value) { calculator.store(stamp: 9); value })

      expect { calculator.evaluate!('STAMP(base) + fee', base: 8) }
        .to raise_error(Dentaku::UnboundVariableError)
      expect(calculator.evaluate!('base')).to eq(2)
      expect(calculator.memory.key?('stamp')).to be(false)

      expect(calculator.evaluate!('STAMP(base) + fee', base: 8, fee: 5)).to eq(13)
      expect(calculator.evaluate!('base')).to eq(2)
      expect(calculator.memory.key?('stamp')).to be(false)
    end

    it 'keeps the permanent store entry as the persistent business API' do
      calculator = described_class.new
      calculator.store(base: 2)
      calculator.store('namespace.key' => 7)

      expect(calculator.memory['base']).to eq(2)
      expect(calculator.memory['namespace.key']).to eq(7)
      expect(calculator.evaluate!('namespace.key')).to eq(7)
    end

    describe '#trial' do
      it 'gives the trial an independent input and visibility scope' do
        calculator = described_class.new.store(base: 2)
        result = calculator.trial(base: 8) do |scope|
          scope.evaluate!('base + 1')
        end

        expect(result).to eq(9)
        expect(calculator.evaluate!('base')).to eq(2)
      end

      it 'lets function-registered values serve a later row inside the trial ' \
         'and exports only explicitly selected data' do
        calculator = described_class.new.store(base: 2)
        calculator.add_function(:stamp, :numeric, ->(value) { calculator.store(stamp: 9); value })

        exported = calculator.trial(base: 8, denom: 3) do |scope|
          total = scope.evaluate!('STAMP(base) + (9 / denom)')
          scope.store(total: total)
          scope.store(stamp_echo: scope.evaluate!('stamp'))
          scope.export(:base, :stamp, :total, :stamp_echo)
        end

        expect(exported).to eq(base: 8, stamp: 9, total: 11, stamp_echo: 9)
        expect(calculator.evaluate!('base')).to eq(2)
        expect(calculator.memory.keys.sort).to eq(%w[base])
      end

      it 'builds the submitted result from the call-time selection' do
        calculator = described_class.new.store(base: 2)
        calculator.add_function(:stamp, :numeric, ->(value) { calculator.store(stamp: 9); value })

        selected = calculator.trial({ base: 8, denom: 3 }, select: %i[base stamp total]) do |scope|
          scope.store(total: scope.evaluate!('STAMP(base) + (9 / denom)'))
        end

        expect(selected).to eq(base: 8, stamp: 9, total: 11)
        expect(calculator.memory.keys).to eq(%w[base])
      end

      it 'rolls the whole trial back when the block fails' do
        calculator = described_class.new
        calculator.store(base: 2, denom: 0)
        calculator.add_function(:stamp, :numeric, ->(value) { calculator.store(stamp: 9); value })

        expect {
          calculator.trial(base: 8) { |scope| scope.evaluate!('STAMP(base) + (9 / denom)') }
        }.to raise_error(Dentaku::ZeroDivisionError)

        expect(calculator.evaluate!('base')).to eq(2)
        expect(calculator.memory.key?('stamp')).to be(false)
      end

      it 'supports nested trials while preserving the outer temporary records' do
        calculator = described_class.new.store(base: 2)

        exported = calculator.trial(base: 8) do |outer|
          outer.store(outer_note: 'outer-temp')

          expect {
            outer.trial(base: 9) { |inner| inner.evaluate!('missing_inner_value') }
          }.to raise_error(Dentaku::UnboundVariableError)

          expect(outer.evaluate!('base')).to eq(8)
          expect(outer.evaluate!('outer_note')).to eq('outer-temp')
          expect(calculator.memory.key?('inner_stuff')).to be(false)

          outer.export(:base, :outer_note)
        end

        expect(exported).to eq(base: 8, outer_note: 'outer-temp')
        expect(calculator.evaluate!('base')).to eq(2)
        expect(calculator.memory.keys).to eq(%w[base])
      end

      it 'isolates a successful nested trial from its parent' do
        calculator = described_class.new.store(base: 2)

        value = calculator.trial(base: 8) do |outer|
          outer.store(outer_tmp: 10)
          inner = outer.trial(base: 9) { |inner_scope| inner_scope.evaluate!('base + 1') }
          expect(inner).to eq(10)
          expect(outer.evaluate!('base')).to eq(8)
          outer.evaluate!('outer_tmp')
        end

        expect(value).to eq(10)
        expect(calculator.memory.keys).to eq(%w[base])
      end

      it 'reads namespaced business values through normal formulas' do
        calculator = described_class.new
        calculator.store(quote: { base: 2, rate: 0.5 })

        expect(calculator.evaluate!('quote.base')).to eq(2)
        expect(calculator.evaluate!('quote.rate')).to eq(0.5)
        expect(calculator.evaluate!('quote')).to eq(base: 2, rate: 0.5)

        exported = calculator.trial do |scope|
          scope.export('quote.base', 'quote.rate', 'quote')
        end

        expect(exported).to eq(
          'quote.base' => 2,
          'quote.rate' => 0.5,
          'quote' => { base: 2, rate: 0.5 }
        )
        expect(calculator.evaluate!('quote.base')).to eq(2)
      end
    end

    describe 'Dentaku.trial' do
      it 'works through the module-level calculator and rolls back' do
        module_calculator = Dentaku.calculator.value
        module_calculator.clear
        module_calculator.store(base: 2)
        exported = Dentaku.trial(base: 5) { |scope| scope.export(:base) }
        expect(exported).to eq(base: 5)
        expect(module_calculator.evaluate!('base')).to eq(2)
        module_calculator.clear
      end
    end
  end
end

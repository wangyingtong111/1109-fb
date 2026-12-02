require 'spec_helper'
require 'dentaku'
require 'dentaku/calculator'

describe Dentaku::Calculator do
  describe 'versioned functions' do
    let(:calculator) { described_class.new(cache_ast: true) }

    before do
      calculator.add_function_version(:level, :numeric, ->(x) { x + 1 }, version: 1)
    end

    it 'evaluates a formula against its first rule version' do
      expect(calculator.evaluate('LEVEL(2)')).to eq(3)
    end

    it 'keeps the old binding reachable after a new rule is published' do
      calculator.ast('LEVEL(2)')
      calculator.update_function(:level, :numeric, ->(x) { x + 4 }, version: 2)

      expect(calculator.evaluate('LEVEL(2)')).to eq(6)
      expect(calculator.replay!('LEVEL(2)', {}, rule_version: 1)).to eq(3)
    end

    it 'feeds fresh inputs through a replayed rule' do
      calculator.update_function(:level, :numeric, ->(x) { x + 4 }, version: 2)

      expect(calculator.replay!('LEVEL(n)', { n: 10 }, rule_version: 1)).to eq(11)
      expect(calculator.evaluate('LEVEL(n)', n: 10)).to eq(14)
    end

    it 'returns a receipt that distinguishes the related versions' do
      calculator.ast('LEVEL(2)')
      receipt = calculator.update_function(:level, :numeric, ->(x) { x + 4 }, version: 2)

      expect(receipt.name).to eq('level')
      expect(receipt.previous_version).to eq(1)
      expect(receipt.version).to eq(2)
      expect(receipt.current_version).to eq(2)
      expect(receipt).to be_changed
      expect(receipt.affected).to eq(['LEVEL(2)'])
      expect(receipt.to_h).to include(
        name: 'level', previous_version: 1, version: 2, affected: ['LEVEL(2)']
      )
    end

    it 'only reports formulas that reference the changed function' do
      calculator.add_function_version(:other, :numeric, ->(x) { x }, version: 1)
      calculator.ast('LEVEL(2)')
      calculator.ast('OTHER(7)')
      calculator.ast('1 + 2')

      receipt = calculator.update_function(:level, :numeric, ->(x) { x + 4 }, version: 2)

      expect(receipt.affected).to eq(['LEVEL(2)'])
      expect(calculator.evaluate('OTHER(7)')).to eq(7)
    end

    it 'assigns increasing versions automatically' do
      first = calculator.update_function(:level, :numeric, ->(x) { x + 4 })
      second = calculator.update_function(:level, :numeric, ->(x) { x + 10 })

      expect([first.version, second.version]).to eq([2, 3])
      expect(second.previous_version).to eq(2)
      expect(calculator.function_versions(:level)).to eq([1, 2, 3])
    end

    it 'replays a compound formula with the function combination of its rule' do
      calculator.add_function_version(:tax, :numeric, ->(x) { x * 2 }, version: 1)
      calculator.ast('LEVEL(2) + TAX(3)')
      calculator.update_function(:level, :numeric, ->(x) { x + 4 }, version: 2)

      expect(calculator.evaluate('LEVEL(2) + TAX(3)')).to eq(12)
      expect(calculator.replay!('LEVEL(2) + TAX(3)', {}, rule_version: 1)).to eq(9)
    end

    it 'does not evict the old snapshot when a new version fails to parse' do
      calculator.ast('LEVEL(2)')
      original = calculator.ast_cache['LEVEL(2)']

      expect {
        calculator.update_function(:level, :numeric, ->(x, y) { x + y }, version: 2)
      }.to raise_error(Dentaku::ParseError)

      expect(calculator.function_version(:level)).to eq(1)
      expect(calculator.ast_cache['LEVEL(2)']).to eq(original)
      expect(calculator.evaluate('LEVEL(2)')).to eq(3)
    end

    it 'leaves unrelated formulas cached when the parameter shape is unchanged' do
      calculator.ast('LEVEL(2)')
      calculator.ast('1 + 1')
      calculator.update_function(:level, :numeric, ->(x) { x + 4 }, version: 2)

      expect(calculator.ast_cache.keys).to match_array(['LEVEL(2)', '1 + 1'])
      expect(calculator.evaluate('1 + 1')).to eq(2)
    end

    it 'works without supplying old rules when only the current version matters' do
      plain = described_class.new
      plain.add_function(:level, :numeric, ->(x) { x + 4 })

      expect(plain.evaluate('LEVEL(2)')).to eq(6)
      expect(plain.evaluate('SQRT(16) + ABS(-3)')).to eq(7.0)
    end

    it 'keeps built-in math functions available on a pinned rule' do
      calculator.rule_version = 1
      expect(calculator.evaluate('SQRT(16)')).to eq(4.0)
    end

    it 'can open an old workbook pinned to a rule boundary' do
      calculator.update_function(:level, :numeric, ->(x) { x + 4 }, version: 2)

      old_app = described_class.new(rule_version: 1)
      old_app.add_function_version(:level, :numeric, ->(x) { x + 1 }, version: 1)
      old_app.add_function_version(:level, :numeric, ->(x) { x + 4 }, version: 2)

      expect(old_app.evaluate('LEVEL(2)')).to eq(3)
    end

    it 'restores the active rule after a replay' do
      calculator.update_function(:level, :numeric, ->(x) { x + 4 }, version: 2)
      calculator.replay!('LEVEL(2)', {}, rule_version: 1)

      expect(calculator.rule_version).to be_nil
      expect(calculator.evaluate('LEVEL(2)')).to eq(6)
    end

    it 'keeps global functions on their original path' do
      described_class.add_function(:global_rate, :numeric, ->(x) { x * 10 })
      expect(described_class.new.evaluate('GLOBAL_RATE(3)')).to eq(30)
    end
  end
end
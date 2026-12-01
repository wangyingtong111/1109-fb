RSpec.describe ActiveInteraction::DualInput do
  let(:grouped_input) do
    ActiveInteraction::GroupedInput.new('1' => 2025)
  end

  describe '.new' do
    it 'stores both representations' do
      dual_input = described_class.new('2025-03-02', grouped_input)

      expect(dual_input.value).to eql '2025-03-02'
      expect(dual_input.grouped_input).to eql grouped_input
    end
  end

  describe '#[]' do
    it 'delegates to the grouped input' do
      dual_input = described_class.new('2025-03-02', grouped_input)

      expect(dual_input['1']).to be 2025
      expect(dual_input['2']).to be_nil
    end
  end

  describe '#<=>' do
    it 'is equal when both representations match' do
      left = described_class.new('2025-03-02', grouped_input)
      right = described_class.new('2025-03-02',
        ActiveInteraction::GroupedInput.new('1' => 2025))

      expect(left).to eq right
    end

    it 'is not equal to a different dual input' do
      left = described_class.new('2025-03-02', grouped_input)
      right = described_class.new('2025-03-03', grouped_input)

      expect(left).to_not eq right
    end

    it 'returns nil for another type' do
      dual_input = described_class.new('2025-03-02', grouped_input)

      expect(dual_input <=> grouped_input).to be_nil
    end
  end
end

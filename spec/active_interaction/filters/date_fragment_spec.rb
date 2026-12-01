RSpec.describe ActiveInteraction::AbstractDateTimeFilter::Fragment do
  describe '#to_s' do
    it 'renders an input fragment plainly' do
      fragment = described_class.new(:day, '3', :input)

      expect(fragment.to_s).to eql 'day=3'
    end

    it 'marks fragments inherited from the base' do
      fragment = described_class.new(:day, 31, :base)

      expect(fragment.to_s).to eql 'day=31 (from base)'
    end

    it 'marks missing fragments' do
      fragment = described_class.new(:day, nil, :missing)

      expect(fragment.to_s).to eql 'day (missing)'
    end
  end

  describe '#[]' do
    it 'exposes the attributes by name' do
      fragment = described_class.new(:month, '2', :input)

      expect(fragment[:name]).to be :month
      expect(fragment[:value]).to eql '2'
      expect(fragment[:source]).to be :input
    end
  end

  describe '#==' do
    it 'is equal for matching fragments' do
      left = described_class.new(:day, 31, :base)
      right = described_class.new(:day, 31, :base)

      expect(left).to eq right
    end

    it 'is not equal when the source differs' do
      left = described_class.new(:day, 31, :base)
      right = described_class.new(:day, 31, :input)

      expect(left).to_not eq right
    end
  end
end

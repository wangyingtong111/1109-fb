# frozen_string_literal: true

RSpec.describe Grape::Exceptions::ConflictingPresent do
  describe '#message' do
    subject { described_class.new([%i[summary count]]).message }

    it { is_expected.to include 'summary.count' }
  end

  describe '#paths' do
    subject { described_class.new([%i[summary count], %i[summary items]]).paths }

    it { is_expected.to eq [%i[summary count], %i[summary items]] }
  end

  it 'names the response root as a whole when the conflict is there' do
    expect(described_class.new([[]]).message).to include '(root)'
  end

  it 'is also available under the PresentConflict name' do
    expect(Grape::Exceptions::PresentConflict).to be described_class
  end
end

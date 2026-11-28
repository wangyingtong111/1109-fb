require 'spec_helper'

describe 'state-specific permitted inspection' do
  let(:review) do
    StateSpecificPermittedInspectionExample.new.tap do |record|
      record.approved = true
      record.aasm.current_state = :filed
    end
  end

  it 'uses the requested state without changing the current state or firing callbacks' do
    events = review.aasm.events(:state => :draft, :permitted => true)

    expect(events.map(&:name)).to eq([:submit])
    expect(review.aasm.current_state).to eq(:filed)
    expect(review.submitted_count).to be_nil
  end

  it 'evaluates guards against the real record' do
    review.approved = false

    expect(review.aasm.events(:state => :draft, :permitted => true)).to be_empty
  end

  it 'uses the requested state for permitted states' do
    expect(review.aasm.states(:state => :draft, :permitted => true).map(&:name)).to eq([:filed])
  end

  it 'keeps the existing behavior when state is not provided' do
    expect(review.aasm.events(:permitted => true).map(&:name)).not_to include(:submit)
  end
end

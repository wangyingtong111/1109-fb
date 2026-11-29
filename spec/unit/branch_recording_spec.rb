require 'spec_helper'

describe 'branch recording' do
  let(:review) { ReviewCase.new }

  it 'exposes the optional branch on transitions' do
    event = ReviewCase.aasm.state_machine.events[:approve]
    expect(event.transitions.map(&:branch)).to eq([:manual_signature, :auto_evidence])
  end

  it 'defaults the branch to nil' do
    event = SimpleExample.aasm.state_machine.events[:fill_out]
    expect(event.transitions.map(&:branch)).to all(be_nil)
  end

  context 'without a manual signature but with supplementary evidence' do
    before do
      review.signed = false
      review.supplementary_evidence = true
    end

    it 'still reaches the same final state' do
      review.approve
      expect(review.aasm.current_state).to eq(:filed)
    end

    it 'marks the actually taken evidence branch on the receipt' do
      review.approve
      expect(review.aasm.last_branch).to eq(:auto_evidence)
    end

    it 'logs only the actions of the taken branch' do
      review.approve
      expect(review.log).to eq([:auto_evidence])
    end

    it 'keeps the receipt without re-running the guards' do
      review.approve
      review.supplementary_evidence = false
      expect(review.aasm.last_branch).to eq(:auto_evidence)
    end
  end

  context 'with a valid manual signature' do
    before do
      review.signed = true
      review.supplementary_evidence = true
    end

    it 'marks the manual signature branch on the receipt' do
      review.approve
      expect(review.aasm.last_branch).to eq(:manual_signature)
    end

    it 'logs only the actions of the taken branch' do
      review.approve
      expect(review.log).to eq([:manual_signature])
    end
  end

  context 'when the next event takes the other branch' do
    it 'records the other branch' do
      review.supplementary_evidence = true
      review.approve
      expect(review.aasm.last_branch).to eq(:auto_evidence)

      review.signed = true
      review.supplementary_evidence = false
      review.archive
      expect(review.aasm.last_branch).to eq(:manual_signature)
      expect(review.log).to eq([:auto_evidence, :manual_signature])
    end
  end

  context 'when the event cannot fire' do
    it 'handles true/false as before and records no branch' do
      expect(review.approve).to be_falsey
      expect(review.aasm.current_state).to eq(:pending)
      expect(review.aasm.last_branch).to be_nil
      expect(review.log).to be_empty
    end

    it 'keeps the previous receipt' do
      review.signed = true
      review.approve
      review.signed = false
      expect(review.archive).to be_falsey
      expect(review.aasm.last_branch).to eq(:manual_signature)
    end
  end

  it 'returns true on success as before' do
    review.signed = true
    expect(review.approve).to eq(true)
  end

  it 'records the branch for bang events as well' do
    review.supplementary_evidence = true
    review.approve!
    expect(review.aasm.last_branch).to eq(:auto_evidence)
  end

  it 'does not record a branch when only test-firing' do
    review.signed = true
    expect(review.may_approve?).to be true
    expect(review.aasm.last_branch).to be_nil
  end
end

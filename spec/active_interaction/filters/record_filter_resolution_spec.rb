class RecordResolutionTerm
  attr_reader :id

  def initialize(id)
    @id = id
  end

  class << self
    def lookup(id)
      RecordResolutionDirectory.lookup(id)
    end

    def lookup_other(id)
      RecordResolutionDirectory.lookup_other(id)
    end
  end
end

class RecordResolutionLate < StandardError; end
class RecordResolutionRejected < StandardError; end

class RecordResolutionDirectory
  class << self
    attr_accessor :available

    def lookup(id)
      calls[id] += 1

      case id
      when 'ok'
        RecordResolutionTerm.new(id)
      when 'missing'
        nil
      when 'late'
        raise RecordResolutionLate unless available

        RecordResolutionTerm.new(id)
      when 'reject'
        raise RecordResolutionRejected
      else
        raise ArgumentError, 'not a record reference'
      end
    end

    def lookup_other(id)
      calls["other:#{id}"] += 1
      RecordResolutionTerm.new(id)
    end

    def calls
      @calls ||= Hash.new(0)
    end

    def reset!
      @calls = Hash.new(0)
      self.available = false
    end
  end
end

RSpec.describe ActiveInteraction::RecordFilter, :filter do
  before { RecordResolutionDirectory.reset! }

  let(:errors) do
    {
      RecordResolutionLate => :temporarily_unavailable,
      RecordResolutionRejected => :ineligible
    }
  end

  def record_filter(name, extra_options = {})
    described_class.new(
      name,
      {
        class: RecordResolutionTerm,
        finder: :lookup,
        errors: errors
      }.merge(extra_options)
    )
  end

  context 'with a correct record instance' do
    let(:term) { RecordResolutionTerm.new('ok') }

    it 'does not look the instance up again' do
      result = record_filter(:term).process(term, nil)

      expect(result.value).to be(term)
      expect(RecordResolutionDirectory.calls).to be_empty
    end
  end

  context 'with a nil value' do
    it 'follows the normal default policy' do
      default = RecordResolutionTerm.new('default')
      result = record_filter(:term, default: default).process(nil, nil)

      expect(result.value).to be(default)
      expect(result.errors).to be_empty
      expect(RecordResolutionDirectory.calls).to be_empty
    end
  end

  context 'with a finder that returns nil' do
    it 'can classify an explicit not-found result' do
      result = record_filter(:term, not_found: :not_found).process('missing', nil)

      expect(result.value).to eq('missing')
      expect(result.errors.first.type).to be(:not_found)
    end
  end

  context 'with a finder that raises' do
    it 'maps a declared exception to its business error type' do
      result = record_filter(:term).process('reject', nil)

      expect(result.errors.first.type).to be(:ineligible)
    end

    it 'does not turn an ordinary bad value into a temporary error' do
      result = record_filter(:term).process('typo', nil)

      expect(result.errors.first.type).to be(:invalid_type)
    end

    it 'can pass an explicitly unhandled exception to the caller' do
      filter = record_filter(:term, propagate: true)

      expect do
        filter.process('typo', nil)
      end.to raise_error ArgumentError
    end
  end

  context 'with two role fields in one run' do
    let(:interaction_class) do
      Class.new(ActiveInteraction::Base) do
        record :primary,
          class: RecordResolutionTerm,
          finder: :lookup,
          errors: {
            RecordResolutionLate => :temporarily_unavailable,
            RecordResolutionRejected => :ineligible
          }

        record :secondary,
          class: RecordResolutionTerm,
          finder: :lookup,
          errors: {
            RecordResolutionLate => :temporarily_unavailable,
            RecordResolutionRejected => :ineligible
          }

        def execute
          [primary, secondary]
        end
      end
    end

    it 'shares one confirmed lookup for the same directory and conditions' do
      outcome = interaction_class.run(primary: 'ok', secondary: 'ok')

      expect(outcome).to be_valid
      expect(outcome.result.map(&:id)).to eq(%w[ok ok])
      expect(outcome.result[0]).to be(outcome.result[1])
      expect(RecordResolutionDirectory.calls['ok']).to be(1)
    end

    it 'keeps missing input and unavailable lookup separate' do
      outcome = interaction_class.run(primary: 'late')

      expect(outcome.errors.details[:primary].first[:error])
        .to be(:temporarily_unavailable)
      expect(outcome.errors.details[:secondary].first[:error]).to be(:missing)
    end

    it 'does not run execute after a classified failure' do
      outcome = interaction_class.run(primary: 'reject')

      expect(outcome).to be_invalid
      expect(outcome.result).to be_nil
    end

    it 'retries only the temporarily unavailable lookup' do
      RecordResolutionDirectory.calls.clear
      RecordResolutionDirectory.available = true
      confirmed = RecordResolutionTerm.new('ok')

      outcome = interaction_class.run(primary: confirmed, secondary: 'late')

      expect(outcome).to be_valid
      expect(outcome.result.first).to be(confirmed)
      expect(RecordResolutionDirectory.calls['late']).to be(1)
      expect(RecordResolutionDirectory.calls).not_to have_key('ok')
    end
  end

  context 'with two sources that use the same literal id' do
    let(:interaction_class) do
      Class.new(ActiveInteraction::Base) do
        record :primary,
          class: RecordResolutionTerm,
          finder: :lookup

        record :secondary,
          class: RecordResolutionTerm,
          finder: :lookup_other

        def execute
          [primary, secondary]
        end
      end
    end

    it 'does not share cache entries across directories' do
      outcome = interaction_class.run(primary: 'ok', secondary: 'ok')

      expect(outcome).to be_valid
      expect(RecordResolutionDirectory.calls['ok']).to be(1)
      expect(RecordResolutionDirectory.calls['other:ok']).to be(1)
    end
  end

  context 'with the same directory but different business conditions' do
    let(:interaction_class) do
      Class.new(ActiveInteraction::Base) do
        record :primary,
          class: RecordResolutionTerm,
          finder: :lookup,
          condition: :published

        record :secondary,
          class: RecordResolutionTerm,
          finder: :lookup,
          condition: :draft

        def execute
          [primary, secondary]
        end
      end
    end

    it 'does not share a result across different conditions' do
      outcome = interaction_class.run(primary: 'ok', secondary: 'ok')

      expect(outcome).to be_valid
      expect(RecordResolutionDirectory.calls['ok']).to be(2)
    end
  end
end

class RecordResolutionArrayInteraction < ActiveInteraction::Base
  array :roles, index_errors: true do
    hash do
      record :term,
        class: RecordResolutionTerm,
        finder: :lookup,
        errors: {
          RecordResolutionLate => :temporarily_unavailable,
          RecordResolutionRejected => :ineligible
        }
    end
  end

  def execute
    roles
  end
end

RSpec.describe RecordResolutionArrayInteraction do
  before { RecordResolutionDirectory.reset! }

  it 'keeps partial results and reports both bad rows independently' do
    outcome = described_class.run(
      roles: [
        { term: 'ok' },
        { term: 'late' },
        { term: 'reject' }
      ]
    )

    expect(outcome).to be_invalid
    expect(outcome.inputs[:roles].first[:term]).to be_a(RecordResolutionTerm)
    expect(outcome.inputs[:roles][1][:term]).to eq('late')
    expect(outcome.inputs[:roles][2][:term]).to eq('reject')
    expect(outcome.errors.details.keys.sort)
      .to eq([:'roles[1].term', :'roles[2].term'])
    expect(outcome.errors.details[:'roles[1].term'].first[:error])
      .to be(:temporarily_unavailable)
    expect(outcome.errors.details[:'roles[2].term'].first[:error])
      .to be(:ineligible)
  end
end

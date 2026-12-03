# frozen_string_literal: true

RSpec.describe ActiveInteraction::Confirmable do
  # In-memory business objects used to verify precheck/confirm timing.
  class ConfirmableOffice # rubocop:disable Lint/ConstantDefinitionInBlock
    @all = {}

    class << self
      def register(area, status)
        @all[area] = new(area, status)
      end

      def find_by(area:)
        @all[area]
      end
    end

    attr_reader :area
    attr_accessor :status

    def initialize(area, status)
      @area = area
      @status = status
    end

    def accepting?
      status == :accepting
    end
  end

  class ConfirmableEntry # rubocop:disable Lint/ConstantDefinitionInBlock
    @records = []

    class << self
      attr_reader :records

      def create!(area:)
        new(area).tap { |entry| @records << entry }
      end
    end

    attr_reader :area

    def initialize(area)
      @area = area
    end
  end

  subject(:interaction_class) do
    Class.new(ActiveInteraction::Base) do
      string :area

      precheck_condition :area do
        office = ConfirmableOffice.find_by(area: area)
        errors.add(:area, :not_accepting) unless office&.accepting?
        { office_status: office&.status }
      end

      def execute
        ConfirmableEntry.create!(area: area)
      end
    end
  end

  before do
    ConfirmableOffice.register('west', :accepting)
    ConfirmableEntry.records.clear
  end

  describe '.precheck_condition' do
    it 'registers a condition' do
      expect(interaction_class.precheck_conditions.keys).to eq [:area]
    end

    it 'requires a block' do
      expect { interaction_class.precheck_condition(:other) }
        .to raise_error(ArgumentError)
    end

    it 'is inherited by subclasses' do
      subclass = Class.new(interaction_class)
      expect(subclass.precheck_conditions.keys).to eq [:area]
    end
  end

  describe '.precheck' do
    it 'registers a pending precheck without executing' do
      precheck = interaction_class.precheck(area: 'west')

      expect(precheck).to be_valid
      expect(precheck.token).to be_a(String)
      expect(precheck).to be_pending
      expect(ConfirmableEntry.records).to be_empty
    end

    it 'captures the condition context' do
      precheck = interaction_class.precheck(area: 'west')

      expect(precheck.context).to eq(area: { office_status: :accepting })
    end

    it 'rejects invalid inputs without registering a token' do
      precheck = interaction_class.precheck({})

      expect(precheck).to_not be_valid
      expect(precheck.token).to be_nil
      expect(precheck.status).to eq :rejected
    end

    it 'rejects failing conditions without registering a token' do
      precheck = interaction_class.precheck(area: 'nowhere')

      expect(precheck).to_not be_valid
      expect(precheck.token).to be_nil
      expect(precheck.errors.attribute_names).to eq [:area]
    end

    it 'does not leak leftover errors into another submission' do
      interaction_class.precheck(area: 'nowhere')
      precheck = interaction_class.precheck(area: 'west')

      expect(precheck.errors).to be_empty
      expect(precheck.context).to eq(area: { office_status: :accepting })
    end
  end

  describe '.confirm' do
    let!(:precheck) { interaction_class.precheck(area: 'west') }

    it 'executes and returns a receipt' do
      confirmation = interaction_class.confirm(precheck.token)

      expect(confirmation).to be_valid
      expect(confirmation.status).to eq :executed
      expect(confirmation.receipt.result).to eq ConfirmableEntry.records.first
      expect(ConfirmableEntry.records.map(&:area)).to eq ['west']
    end

    it 'rejects a stale choice without executing and names the condition' do
      ConfirmableOffice.find_by(area: 'west').status = :paused
      confirmation = interaction_class.confirm(precheck.token)

      expect(confirmation).to_not be_valid
      expect(confirmation.status).to eq :stale
      expect(confirmation.stale_conditions).to eq [:area]
      expect(confirmation.errors.attribute_names).to eq [:area]
      expect(ConfirmableEntry.records).to be_empty
      expect(precheck).to be_pending
    end

    it 'executes only once for repeated confirmations' do
      first = interaction_class.confirm(precheck.token)
      second = interaction_class.confirm(precheck.token)

      expect(second).to be_valid
      expect(second.status).to eq :already_confirmed
      expect(second.receipt).to be first.receipt
      expect(ConfirmableEntry.records.size).to eq 1
    end

    it 'keeps the last confirmation context on the receipt' do
      ConfirmableOffice.find_by(area: 'west').status = :paused
      interaction_class.confirm(precheck.token)
      ConfirmableOffice.find_by(area: 'west').status = :accepting
      confirmation = interaction_class.confirm(precheck.token)

      expect(confirmation.receipt.context).to eq(area: { office_status: :accepting })
    end

    it 'returns a clear result for an unknown token' do
      confirmation = interaction_class.confirm('no-such-token')

      expect(confirmation).to_not be_valid
      expect(confirmation.status).to eq :unknown_token
      expect(confirmation.errors.full_messages).to eq ['precheck not found']
    end

    it 'returns a clear result for a nil token' do
      expect(interaction_class.confirm(nil).status).to eq :unknown_token
    end

    it 'rejects a cancelled precheck' do
      precheck.cancel
      confirmation = interaction_class.confirm(precheck.token)

      expect(confirmation).to_not be_valid
      expect(confirmation.status).to eq :cancelled
      expect(confirmation.errors.full_messages).to eq ['precheck was cancelled']
    end

    it 'allows new inputs to be prechecked right after a cancel' do
      precheck.cancel
      other = interaction_class.precheck(area: 'west')

      expect(other).to be_valid
      expect(other).to be_pending
    end
  end

  describe '.find_precheck' do
    it 'distinguishes pending credentials from completed requests' do
      pending = interaction_class.precheck(area: 'west')
      completed = interaction_class.precheck(area: 'west')
      interaction_class.confirm(completed.token)

      expect(interaction_class.find_precheck(pending.token).status).to eq :pending
      expect(interaction_class.find_precheck(completed.token).status).to eq :completed
      expect(interaction_class.find_precheck('nope')).to be_nil
    end
  end

  describe '.run!' do
    it 'still runs directly' do
      expect(interaction_class.run!(area: 'west').area).to eq 'west'
    end
  end
end

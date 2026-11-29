require 'spec_helper'

describe 'state historical aliases' do
  describe AASM::Core::State do
    it 'exposes the declared aliases as symbols' do
      state = AASM::Core::State.new(:closed, Object, AASM::StateMachine.new(:default), :aliases => ['archived'])
      expect(state.aliases).to eq([:archived])
    end

    it 'defaults to an empty list of aliases' do
      state = AASM::Core::State.new(:closed, Object, AASM::StateMachine.new(:default))
      expect(state.aliases).to eq([])
    end
  end

  describe AASM::StateMachine do
    let(:machine) do
      AASM::StateMachine.new(:default).tap do |sm|
        sm.add_state(:open, Object, :initial => true)
        sm.add_state(:closed, Object, :aliases => [:archived])
      end
    end

    it 'maps an historical alias to its canonical state name' do
      expect(machine.canonical_state_name('archived')).to eq(:closed)
      expect(machine.canonical_state_name(:archived)).to eq(:closed)
    end

    it 'keeps canonical names and unknown values unchanged' do
      expect(machine.canonical_state_name('closed')).to eq(:closed)
      expect(machine.canonical_state_name('mystery')).to eq('mystery')
      expect(machine.canonical_state_name(nil)).to be_nil
    end

    it 'lists canonical and alias values for lookups' do
      expect(machine.lookup_values_for(:closed)).to eq(['closed', 'archived'])
      expect(machine.lookup_values_for(:mystery)).to eq(['mystery'])
    end
  end

  describe 'the read contract' do
    # Column-backed object exercising the shared Persistence::Base read path.
    let(:record_class) do
      Class.new do
        include AASM::Persistence::Base

        attr_accessor :status
        def initialize(status = nil)
          @status = status
        end
        def new_record?
          false
        end

        dsl = AASM::Base.new(self, :default, AASM::StateMachine.new(:default), :column => :status)
        dsl.state :open, :initial => true
        dsl.state :closed, :aliases => [:archived]
        const_set(:DSL, dsl)

        def self.aasm(name = :default)
          DSL
        end

        def aasm(name = :default)
          AASM::InstanceBase.new(self, name)
        end
      end
    end

    it 'resolves a legacy alias through current_state and the predicate' do
      record = record_class.new('archived')
      expect(record.aasm.current_state).to eq(:closed)
      expect(record.closed?).to eq(true)
      expect(record.open?).to eq(false)
    end

    it 'keeps the raw persisted value visible without writing back' do
      record = record_class.new('archived')
      expect(record.aasm_raw_state).to eq('archived')
      expect(record.aasm_unknown_state?).to eq(false)
      record.aasm.current_state
      expect(record.status).to eq('archived')
    end

    it 'still surfaces undefined values so they can be reported' do
      record = record_class.new('mystery')
      expect(record.aasm.current_state).to eq(:mystery)
      expect(record.aasm_unknown_state?).to eq(true)
      expect(record.closed?).to eq(false)
      expect(record.aasm_raw_state).to eq('mystery')
    end

    it 'reads canonical values unchanged' do
      record = record_class.new('closed')
      expect(record.aasm.current_state).to eq(:closed)
      expect(record.closed?).to eq(true)
    end
  end

  describe 'writing' do
    it 'only ever writes the canonical state name' do
      example = StateWithAliasesExample.new
      example.close!
      expect(example.aasm.current_state).to eq(:closed)
      expect(example.aasm_raw_state).to eq(:closed)
    end
  end
end

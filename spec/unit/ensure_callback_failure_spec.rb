require 'spec_helper'

describe 'ensure callback failures' do
  it 'keeps the primary error and exposes the cleanup failure with its phase' do
    model_class = Class.new do
      include AASM

      aasm do
        state :pending, initial: true
        state :approved

        event :approve do
          before { raise ArgumentError, 'invalid-terms' }
          public_send(:ensure) { raise RuntimeError, 'cleanup-failed' }
          transitions from: :pending, to: :approved
        end
      end
    end

    model = model_class.new

    expect { model.approve }.to raise_error(ArgumentError, 'invalid-terms') do |error|
      expect(error.cause).to be_a(RuntimeError)
      expect(error.cause.message).to eq('cleanup-failed')
      expect(error.cause.phase).to eq(:ensure)
      expect(error.error_messages).to eq(['invalid-terms', 'cleanup-failed'])
    end

    expect(model.aasm.current_state).to eq(:pending)
  end

  it 'raises the cleanup failure when the event itself succeeded' do
    model_class = Class.new do
      include AASM

      aasm do
        state :pending, initial: true
        state :approved

        event :approve do
          public_send(:ensure) { raise RuntimeError, 'cleanup-only' }
          transitions from: :pending, to: :approved
        end
      end
    end

    model = model_class.new

    expect { model.approve }.to raise_error(RuntimeError, 'cleanup-only') do |error|
      expect(error.cause).to be_nil
      expect(error.phase).to eq(:ensure)
    end

    expect(model.aasm.current_state).to eq(:approved)
  end

  it 'runs all cleanup callbacks and records their failures in declaration order' do
    model_class = Class.new do
      include AASM

      attr_reader :cleanup_log

      def initialize
        @cleanup_log = []
      end

      aasm do
        state :pending, initial: true
        state :approved

        event :approve do
          before { raise ArgumentError, 'invalid-terms' }
          public_send(:ensure) { cleanup_log << :first; raise RuntimeError, 'cleanup-1' }
          public_send(:ensure) { cleanup_log << :second; raise RuntimeError, 'cleanup-2' }
          transitions from: :pending, to: :approved
        end
      end
    end

    model = model_class.new

    expect { model.approve }.to raise_error(ArgumentError, 'invalid-terms') do |error|
      expect(model.cleanup_log).to eq([:first, :second])
      expect(error.error_messages).to eq(['invalid-terms', 'cleanup-1', 'cleanup-2'])
      expect(error.cause.message).to eq('cleanup-1')
      expect(error.cause.cause.message).to eq('cleanup-2')
    end
  end

  it 'keeps the existing error callback handling behavior' do
    model_class = Class.new do
      include AASM

      attr_reader :handled_error

      aasm do
        state :pending, initial: true
        state :approved

        event :approve, error: ->(error) { @handled_error = error } do
          before { raise ArgumentError, 'handled' }
          transitions from: :pending, to: :approved
        end
      end
    end

    model = model_class.new

    expect(model.approve).to be false
    expect(model.handled_error.message).to eq('handled')
    expect(model.aasm.current_state).to eq(:pending)
  end
end

# frozen_string_literal: true

require 'spec_helper'

RSpec.describe ActiveInteraction::Inputs::Contract do
  let(:trace) do
    Class.new(ActiveInteraction::Base) do
      integer :units, default: 1

      def execute
        [units, inputs.given?(:units)]
      end
    end
  end

  it 'propagates a parent default under the child name without marking it given' do
    child = trace
    parent = Class.new(ActiveInteraction::Base) do
      integer :quantity, default: 5

      define_method(:execute) { compose(child) }
    end

    expect(parent.run!).to eq [5, false]
  end

  it 'marks an explicit parent value as given after renaming' do
    child = trace
    parent = Class.new(ActiveInteraction::Base) do
      integer :quantity, default: 5

      define_method(:execute) { compose(child) }
    end

    expect(parent.run!(quantity: 5)).to eq [5, true]
  end

  it 'supports an explicit remap contract' do
    child = trace
    parent = Class.new(ActiveInteraction::Base) do
      integer :quantity, default: 5

      define_method(:execute) { compose(child, inputs.remap(units: :quantity)) }
    end

    expect(parent.run!).to eq [5, false]
    expect(parent.run!(quantity: 5)).to eq [5, true]
  end

  it 'keeps an explicit clear as a submitted input' do
    child = trace
    parent = Class.new(ActiveInteraction::Base) do
      integer :quantity, default: 5

      define_method(:execute) { compose(child, inputs.remap(units: :quantity)) }
    end

    expect(parent.run!(quantity: nil)).to eq [5, true]
    expect(parent.run!(quantity: '')).to eq [5, true]
  end

  it 'does not let undeclared fields report as given' do
    child = Class.new(ActiveInteraction::Base) do
      integer :units, default: 1

      def execute
        [units, inputs.given?(:discarded)]
      end
    end
    parent = Class.new(ActiveInteraction::Base) do
      integer :quantity, default: 5

      define_method(:execute) { compose(child, units: quantity, discarded: true) }
    end

    expect(parent.run!).to eq [5, false]
  end

  it 'follows renaming for values extracted from array rows' do
    child = trace
    parent = Class.new(ActiveInteraction::Base) do
      array :rows do
        hash do
          integer :quantity, default: 5
          string :memo
        end
      end

      define_method(:execute) do
        compose(child, inputs.contract(:rows, 0, mapping: { units: :quantity }))
      end
    end

    expect(parent.run!(rows: [{ memo: 'x' }])).to eq [5, false]
    expect(parent.run!(rows: [{ quantity: 5, memo: 'x' }])).to eq [5, true]
  end

  it 'builds contracts repeatedly without mutating parent state or re-running defaults' do
    child = trace
    calls = []
    parent = Class.new(ActiveInteraction::Base) do
      integer :quantity, default: -> { calls << :called; 5 }

      define_method(:execute) do
        before = inputs.to_h.dup
        [
          compose(child),
          compose(child),
          inputs.given?(:quantity),
          inputs.to_h == before
        ]
      end
    end

    expect(parent.run!).to eq [[5, false], [5, false], false, true]
    expect(calls).to eq [:called]
  end

  it 'lets the child use its own defaults for unrelated fields' do
    child = Class.new(ActiveInteraction::Base) do
      integer :units, default: 1
      string :memo, default: 'child'

      def execute
        [units, inputs.given?(:units), memo]
      end
    end
    parent = Class.new(ActiveInteraction::Base) do
      integer :quantity, default: 5

      define_method(:execute) { compose(child, inputs.remap(units: :quantity)) }
    end

    expect(parent.run!).to eq [5, false, 'child']
  end

  it 'accepts a Contract directly and exposes the top-level alias' do
    expect(trace.run!(described_class.new({ units: 5 }, {}))).to eq [5, false]
    expect(trace.run!(described_class.new({ units: 5 }, units: true))).to eq [5, true]
    expect(ActiveInteraction::Contract).to eq described_class
  end
end

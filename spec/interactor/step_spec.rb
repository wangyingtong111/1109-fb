module Interactor
  describe Step do
    let(:interactor) {
      Class.new.tap { |klass| def klass.name; "ChargeCard"; end }
    }

    describe "#initialize" do
      it "derives a declaration name from the interactor class" do
        step = Step.new(interactor)

        expect(step.name).to eq(:ChargeCard)
        expect(step.interactor).to eq(interactor)
        expect(step.requires).to eq([])
        expect(step).not_to be_conditional
      end

      it "accepts an explicit name, condition and dependencies" do
        step = Step.new(interactor, name: :charge, if: ->(ctx) { ctx.ok },
          requires: [:order, :customer])

        expect(step.name).to eq(:charge)
        expect(step.requires).to eq([:order, :customer])
        expect(step).to be_conditional
      end
    end

    describe "#condition_met?" do
      it "is always met when no condition is given" do
        step = Step.new(interactor)

        expect(step.condition_met?(Context.new)).to eq(true)
      end

      it "evaluates the condition against the context" do
        truthy = Step.new(interactor, if: ->(ctx) { ctx.enabled })
        falsey = Step.new(interactor, if: ->(ctx) { ctx.enabled })

        expect(truthy.condition_met?(Context.new(enabled: true))).to eq(true)
        expect(falsey.condition_met?(Context.new(enabled: false))).to eq(false)
      end
    end
  end
end

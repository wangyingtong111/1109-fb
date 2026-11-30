module Interactor
  describe Organizer do
    include_examples :lint

    let(:organizer) { Class.new.send(:include, Organizer) }

    def build_interactor(name)
      Class.new.send(:include, Interactor).tap do |interactor|
        interactor.define_singleton_method(:name) { name }
      end
    end

    describe ".organize" do
      let(:interactor2) { build_interactor("InteractorTwo") }
      let(:interactor3) { build_interactor("InteractorThree") }

      it "sets interactors given class arguments" do
        expect {
          organizer.organize(interactor2, interactor3)
        }.to change {
          organizer.organized.map(&:interactor)
        }.from([]).to([interactor2, interactor3])
      end

      it "sets interactors given an array of classes" do
        expect {
          organizer.organize([interactor2, interactor3])
        }.to change {
          organizer.organized.map(&:interactor)
        }.from([]).to([interactor2, interactor3])
      end

      it "wraps each interactor in a Step" do
        organizer.organize(interactor2)

        expect(organizer.organized).to all(be_a(Step))
      end
    end

    describe ".step" do
      let(:interactor2) { build_interactor("InteractorTwo") }

      it "declares a named step with a condition and dependencies" do
        organizer.step(interactor2, name: :custom, requires: :other,
          if: ->(ctx) { ctx.ok? })

        declared = organizer.organized.last
        expect(declared).to be_a(Step)
        expect(declared.name).to eq(:custom)
        expect(declared.interactor).to eq(interactor2)
        expect(declared.requires).to eq([:other])
        expect(declared).to be_conditional
      end

      it "derives a name from the interactor class" do
        organizer.step(interactor2)

        expect(organizer.organized.last.name).to eq(:InteractorTwo)
      end
    end

    describe ".organized" do
      it "is empty by default" do
        expect(organizer.organized).to eq([])
      end
    end

    describe "#call" do
      let(:context) { Interactor::Context.new(log: []) }

      it "invokes each step in order with the context" do
        first = build_interactor("First")
        first.class_eval do
          define_method(:call) { context.log << :first }
        end
        second = build_interactor("Second")
        second.class_eval do
          define_method(:call) { context.log << :second }
        end
        organizer.step(first, name: :first)
        organizer.step(second, name: :second)

        organizer.call(context)

        expect(context.log).to eq([:first, :second])
        expect(context.step_order).to eq([:first, :second])
        expect(context.step_status(:first)).to eq(:success)
        expect(context.step_status(:second)).to eq(:success)
      end

      it "validates the flow before invoking any interactor" do
        safe = build_interactor("Safe")
        safe.class_eval do
          define_method(:call) { context.business_ran = true }
        end
        organizer.step(safe, name: :alpha, requires: :missing)

        expect {
          organizer.call(context)
        }.to raise_error(MissingDependency)
        expect(context.business_ran).to be_nil
      end
    end
  end
end

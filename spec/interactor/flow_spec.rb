module Interactor
  describe "Organizer steps, conditions and dependencies" do
    def build_interactor(name, &block)
      Class.new.send(:include, Interactor).tap do |interactor|
        interactor.define_singleton_method(:name) { name }
        interactor.class_eval(&block) if block
      end
    end

    # Build an interactor that records its invocation and rollback.
    def recording_interactor(name)
      build_interactor(name) do
        define_method(:call) { context.log << name }
        define_method(:rollback) { context.log << :"rb_#{name}" }
      end
    end

    let(:context) { Interactor::Context.new(log: []) }

    describe "legacy lists" do
      it "runs in declaration order and rolls back in reverse order" do
        one = recording_interactor(:one)
        two = recording_interactor(:two)
        three = recording_interactor(:three)
        organizer = Class.new.send(:include, Organizer)
        organizer.organize(one, two, three)

        organizer.call(context)

        expect(context.log).to eq([:one, :two, :three])
        expect(context.step_order).to eq([:one, :two, :three])
        expect(context.step_results.keys).to eq([:one, :two, :three])
      end

      it "allows the same class to appear more than once" do
        repeated = recording_interactor(:repeated)
        organizer = Class.new.send(:include, Organizer)
        organizer.organize(repeated, repeated)

        organizer.call(context)

        expect(context.log).to eq([:repeated, :repeated])
        expect(organizer.organized.map(&:name)).to eq([:repeated, :repeated_2])
      end
    end

    describe "conditions and dependencies" do
      let(:register_guarantee) { recording_interactor(:RegisterGuarantee) }
      let(:calculate_limit) { recording_interactor(:CalculateLimit) }
      let(:rate_applicant) { recording_interactor(:RateApplicant) }

      let(:organizer) {
        Class.new.send(:include, Organizer).tap do |org|
          org.step register_guarantee, name: :guarantee,
            if: ->(ctx) { ctx.guarantee_enabled }
          org.step calculate_limit, name: :limit, requires: :guarantee
          org.step rate_applicant, name: :rating
        end
      }

      it "skips registration and the dependent limit but keeps normal rating" do
        context.guarantee_enabled = false
        context.guarantee = :stale_legacy_value

        organizer.call(context)

        expect(context.log).to eq([:RateApplicant])
        expect(context.step_status(:guarantee)).to eq(:skipped_condition)
        expect(context.step_status(:limit)).to eq(:skipped_dependency)
        expect(context.step_status(:rating)).to eq(:success)
        expect(context.step_order).to eq([:rating])
      end

      it "does not infer success from a same-named context field" do
        context.guarantee_enabled = false
        context.guarantee = :present_anyway

        organizer.call(context)

        expect(context.step_status(:limit)).to eq(:skipped_dependency)
      end

      it "runs the full chain when the condition is met" do
        context.guarantee_enabled = true

        organizer.call(context)

        expect(context.log).to eq(
          [:RegisterGuarantee, :CalculateLimit, :RateApplicant]
        )
        expect(context.step_order).to eq([:guarantee, :limit, :rating])
        %i[guarantee limit rating].each do |name|
          expect(context.step_status(name)).to eq(:success)
        end
      end

      it "distinguishes the same class declared under two names" do
        guarantee = recording_interactor(:Guarantee)
        limit = recording_interactor(:Limit)
        org = Class.new.send(:include, Organizer)
        org.step guarantee, name: :g1, if: ->(ctx) { false }
        org.step guarantee, name: :g2
        org.step limit, name: :limit, requires: :g2

        org.call(context)

        expect(context.step_status(:g1)).to eq(:skipped_condition)
        expect(context.step_status(:g2)).to eq(:success)
        expect(context.step_status(:limit)).to eq(:success)
        expect(context.log).to eq([:Guarantee, :Limit])
      end

      it "skips a dependent when it requires a condition-skipped step" do
        context.guarantee_enabled = false

        organizer.call(context)

        expect(context.step_skipped_for_dependency?(:limit)).to eq(true)
        expect(context.step_succeeded?(:rating)).to eq(true)
      end
    end

    describe "failures and rollback" do
      it "records an actual failure and keeps the existing fail-fast policy" do
        rating = recording_interactor(:Rating)
        boom = build_interactor(:Boom) do
          define_method(:call) do
            context.log << :Boom
            context.fail!(error: "boom")
          end
          define_method(:rollback) { context.log << :rb_Boom }
        end
        unrelated = recording_interactor(:Unrelated)
        organizer = Class.new.send(:include, Organizer)
        organizer.step rating, name: :rating
        organizer.step boom, name: :boom
        organizer.step unrelated, name: :unrelated

        expect {
          organizer.call!(context)
        }.to raise_error(Failure)

        expect(context.step_status(:rating)).to eq(:success)
        expect(context.step_status(:boom)).to eq(:failed)
        expect(context.step_status(:unrelated)).to be_nil
        expect(context.step_order).to eq([:rating, :boom])
        expect(context.log).to eq([:Rating, :Boom, :rb_Rating])
        expect(context).to be_failure
      end

      it "rolls back only completed steps in reverse order" do
        one = recording_interactor(:One)
        two = recording_interactor(:Two)
        boom = build_interactor(:Boom) do
          define_method(:call) { context.fail! }
        end
        organizer = Class.new.send(:include, Organizer)
        organizer.organize(one, two, boom)

        expect { organizer.call!(context) }.to raise_error(Failure)

        expect(context.log).to eq([:One, :Two, :rb_Two, :rb_One])
      end
    end

    describe "flow validation" do
      let(:interactor) {
        build_interactor(:Safe) do
          define_method(:call) { context.business_ran = true }
        end
      }

      it "names the step and missing dependency without running business work" do
        organizer = Class.new.send(:include, Organizer)
        organizer.step interactor, name: :alpha, requires: :ghost

        expect {
          organizer.call(context)
        }.to raise_error(MissingDependency, /:alpha.*:ghost/)
        expect(context.business_ran).to be_nil
      end

      it "names every declaration participating in a cycle" do
        organizer = Class.new.send(:include, Organizer)
        organizer.step interactor, name: :one, requires: :three
        organizer.step interactor, name: :two, requires: :one
        organizer.step interactor, name: :three, requires: :two

        expect {
          organizer.call(context)
        }.to raise_error(CircularDependency, /:one.*:three.*:two.*:one/)
        expect(context.business_ran).to be_nil
      end

      it "rejects duplicate explicit declaration names" do
        organizer = Class.new.send(:include, Organizer)
        organizer.step interactor, name: :dup
        organizer.step interactor, name: :dup

        expect {
          organizer.call(context)
        }.to raise_error(DuplicateDeclaration, /:dup/)
      end

      it "orders dependencies ahead of their dependents" do
        first = recording_interactor(:First)
        second = recording_interactor(:Second)
        organizer = Class.new.send(:include, Organizer)
        organizer.step first, name: :first, requires: :second
        organizer.step second, name: :second

        organizer.call(context)

        expect(context.step_order).to eq([:second, :first])
      end
    end
  end
end

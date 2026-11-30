module Interactor
  describe Deferred do
    def build_interactor(&block)
      Class.new.tap do |interactor|
        interactor.send(:include, Interactor)
        interactor.class_eval(&block) if block
      end
    end

    def build_organizer(interactors, &block)
      Class.new.tap do |organizer|
        organizer.send(:include, Interactor::Organizer)
        organizer.organize(interactors)
        organizer.class_eval(&block) if block
      end
    end

    let(:code_step) {
      build_interactor do
        after do
          context.code = "A7"
          context.events << :after
        end

        after_commit do
          context.events << :inner_confirmation
        end
      end
    }

    let(:review_step) {
      build_interactor do
        def call
          context.reviewed_code = context.code
          context.fail!(why: :denied) unless context.allow
        end
      end
    }

    let(:inner_organizer) { build_organizer([code_step]) }

    let(:outer_organizer) {
      build_organizer([inner_organizer, review_step]) do
        after_commit do
          context.events << :outer_confirmation
        end
      end
    }

    it "keeps after hooks immediate and commits registered actions in order" do
      context = Interactor::Context.new(allow: true, events: [])

      outer_organizer.call(context)

      expect(context.code).to eq("A7")
      expect(context.reviewed_code).to eq("A7")
      expect(context.events).to eq([
        :after,
        :inner_confirmation,
        :outer_confirmation
      ])
      expect(Deferred.pending).to eq([])
    end

    it "discards pending actions when the outer review fails" do
      context = Interactor::Context.new(allow: false, events: [])

      outer_organizer.call(context)

      expect(context).to be_failure
      expect(context.reviewed_code).to eq("A7")
      expect(context.events).to eq([:after])
    end

    it "does not borrow pending actions from a previous failed invocation" do
      denied = Interactor::Context.new(allow: false, events: [])
      outer_organizer.call(denied)

      standalone = Interactor::Context.new(events: [])
      inner_organizer.call(standalone)

      expect(denied.events).to eq([:after])
      expect(standalone.events).to eq([:after, :inner_confirmation])
    end

    it "reports sent, failed and unsent actions without rerunning sent work" do
      interactor = build_interactor do
        after_commit do
          context.events << :third
        end

        after_commit do
          context.events << :second
          raise "confirmation transport broke"
        end

        after_commit do
          context.events << :first
        end

        def rollback
          context.events << :rollback
        end
      end

      context = Interactor::Context.new(events: [])
      observed = nil

      begin
        interactor.call(context)
      rescue DeferredError => error
        observed = error
      end

      expect(observed).to be_a(DeferredError)
      expect(observed.sent.map(&:label)).to eq([:block])
      expect(observed.failed.label).to eq(:block)
      expect(observed.unsent.map(&:label)).to eq([:block])
      expect(observed.error.message).to eq("confirmation transport broke")
      expect(observed.context).to equal(context)
      expect(context.events).to eq([:first, :second])
      expect(context).not_to be_failure
      expect(context).not_to be_rolled_back

      expect {
        context.rollback!
      }.to change {
        context.events
      }.from([:first, :second]).to([:first, :second, :rollback])
      expect(context.events.count(:first)).to eq(1)
    end

    it "supports deferred declarations through after options and aliases" do
      interactor = build_interactor do
        after(:emit_first, defer: true)
        after_success :emit_second

        def call
          context.events << :call
        end

        private

        def emit_first
          context.events << :first
        end

        def emit_second
          context.events << :second
        end
      end

      context = interactor.call(events: [])

      expect(context.events).to eq([:call, :second, :first])
    end
  end
end

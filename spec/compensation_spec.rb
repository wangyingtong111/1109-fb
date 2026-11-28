describe "Compensation" do
  def build_interactor(&block)
    interactor = Class.new.send(:include, Interactor)
    interactor.class_eval(&block) if block
    interactor
  end

  def build_organizer(options = {}, &block)
    organizer = Class.new.send(:include, Interactor::Organizer)
    organizer.organize(options[:organize]) if options[:organize]
    organizer.class_eval(&block) if block
    organizer
  end

  # Models the issuance of a paper credential:
  #   1. allocate a box number
  #   2. reserve a number (P)
  #   3. print the paper credential
  # Each completed segment registers its own compensation.
  let(:issue_credential) {
    build_interactor do
      def call
        context.steps << :allocate_box
        compensate { context.steps << :release_box }

        context.steps << :reserve_number
        compensate { context.steps << :release_reservation }

        if context.reject_printing
          context.fail!
        end

        context.steps << :print_credential
        compensate { context.steps << :revoke_credential }
      end
    end
  }

  let(:context) { Interactor::Context.new(steps: []) }

  context "when the interactor fails partway through" do
    let(:context) { Interactor::Context.new(steps: [], reject_printing: true) }

    it "runs only the compensations registered so far, in reverse order" do
      issue_credential.call(context)

      expect(context.steps).to eq([
        :allocate_box,
        :reserve_number,
        :release_reservation,
        :release_box
      ])
    end

    it "does not compensate work that was never done" do
      issue_credential.call(context)

      expect(context.steps).not_to include(:revoke_credential)
    end
  end

  context "when the interactor fails and an earlier interactor succeeded" do
    let(:earlier) {
      build_interactor do
        def call
          context.steps << :earlier_call
        end

        def rollback
          context.steps << :earlier_rollback
        end
      end
    }

    let(:organizer) { build_organizer(organize: [earlier, issue_credential]) }
    let(:context) { Interactor::Context.new(steps: [], reject_printing: true) }

    it "runs registered compensations and rolls back earlier interactors" do
      organizer.call(context)

      expect(context.steps).to eq([
        :earlier_call,
        :allocate_box,
        :reserve_number,
        :release_reservation,
        :release_box,
        :earlier_rollback
      ])
    end
  end

  context "when the interactor succeeds and a later interactor fails" do
    let(:failing) {
      build_interactor do
        def call
          context.steps << :failing_call
          context.fail!
        end
      end
    }

    let(:organizer) { build_organizer(organize: [issue_credential, failing]) }

    it "runs every registered compensation exactly once" do
      organizer.call(context)

      expect(context.steps).to eq([
        :allocate_box,
        :reserve_number,
        :print_credential,
        :failing_call,
        :revoke_credential,
        :release_reservation,
        :release_box
      ])
    end
  end

  context "when the interactor also defines a custom rollback" do
    let(:issue_credential) {
      build_interactor do
        def call
          context.steps << :reserve_number
          compensate { context.steps << :release_reservation }
        end

        def rollback
          context.steps << :custom_rollback
        end
      end
    }

    let(:failing) {
      build_interactor do
        def call
          context.fail!
        end
      end
    }

    let(:organizer) { build_organizer(organize: [issue_credential, failing]) }

    it "runs compensations before the custom rollback" do
      organizer.call(context)

      expect(context.steps).to eq([
        :reserve_number,
        :release_reservation,
        :custom_rollback
      ])
    end
  end

  context "when the interactor succeeds without failing the context" do
    it "does not run any compensations" do
      issue_credential.call(context)

      expect(context.steps).to eq([
        :allocate_box,
        :reserve_number,
        :print_credential
      ])
    end
  end
end

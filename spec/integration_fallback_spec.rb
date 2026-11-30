describe "Integration: organizer fallbacks" do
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

  # quote_organizer
  #  ├─ lock_quote
  #  ├─ fallback subsidy_quote
  #  │   ├─ register_trial_coupon
  #  │   ├─ check_eligibility
  #  │   └─ apply_subsidy
  #  ├─ standard_quote
  #  └─ review_quote

  let(:quote_organizer) {
    lock = lock_quote
    subsidy = subsidy_quote
    standard = standard_quote
    review = review_quote
    build_organizer do
      organize lock, fallback(subsidy), standard, review
    end
  }

  let(:lock_quote) {
    build_interactor do
      def call
        context.log << :lock_quote
        context.quote_lock = "A"
      end

      def rollback
        context.log << :release_quote_lock
        context.quote_lock = nil
      end
    end
  }

  let(:register_trial_coupon) {
    build_interactor do
      def call
        context.log << :register_trial_coupon
        context.trial_coupon = "TRIAL"
      end

      def rollback
        context.log << :revoke_trial_coupon
        raise "coupon revoke failed" if context.coupon_revoke_fails
      end
    end
  }

  let(:check_eligibility) {
    build_interactor do
      def call
        context.log << :check_eligibility
        context.fail!(error: "ineligible", subsidy_quote: 0) unless context.eligible
      end
    end
  }

  let(:apply_subsidy) {
    build_interactor do
      def call
        context.log << :apply_subsidy
        context.quote = "subsidized"
      end

      def rollback
        context.log << :revert_subsidy
      end
    end
  }

  let(:subsidy_quote) {
    build_organizer(organize: [register_trial_coupon, check_eligibility, apply_subsidy])
  }

  let(:standard_quote) {
    build_interactor do
      def call
        context.log << :standard_quote
        context.standard_quote_seen = {
          trial_coupon: context.trial_coupon,
          subsidy_quote: context.subsidy_quote,
          error: context.error
        }
        context.quote = "standard"
      end

      def rollback
        context.log << :revert_standard_quote
      end
    end
  }

  let(:review_quote) {
    build_interactor do
      def call
        context.log << :review_quote
        context.fail!(error: "review failed") unless context.review_passes
      end
    end
  }

  context "when the subsidy branch rejects eligibility" do
    let(:context) {
      Interactor::Context.new(log: [], eligible: false, review_passes: true)
    }

    it "continues with the standard quote" do
      result = quote_organizer.call(context)

      expect(result).to be_success
      expect(context.quote).to eq("standard")
    end

    it "only undoes the trial coupon and keeps the outer lock" do
      quote_organizer.call(context)

      expect(context.log).to eq([
        :lock_quote, :register_trial_coupon, :check_eligibility,
        :revoke_trial_coupon,
        :standard_quote, :review_quote
      ])
      expect(context.quote_lock).to eq("A")
    end

    it "discards intermediate fields from the failed branch" do
      quote_organizer.call(context)

      expect(context.trial_coupon).to be_nil
      expect(context.subsidy_quote).to be_nil
      expect(context.error).to be_nil
      expect(context.standard_quote_seen).to eq(
        trial_coupon: nil, subsidy_quote: nil, error: nil
      )
    end

    it "records the recovered rejection" do
      quote_organizer.call(context)

      expect(context.fallback_errors.length).to eq(1)
      expect(context.fallback_errors.first).to be_a(Interactor::Failure)
    end
  end

  context "when the subsidy branch succeeds but the outer review fails" do
    let(:context) {
      Interactor::Context.new(log: [], eligible: true, review_passes: false)
    }

    it "fails the context" do
      result = quote_organizer.call(context)

      expect(result).to be_failure
      expect(context.error).to eq("review failed")
    end

    it "rolls back the committed branch and the outer lock in reverse completion order" do
      quote_organizer.call(context)

      expect(context.log).to eq([
        :lock_quote, :register_trial_coupon, :check_eligibility, :apply_subsidy,
        :standard_quote, :review_quote,
        :revert_standard_quote, :revert_subsidy, :revoke_trial_coupon,
        :release_quote_lock
      ])
    end

    it "records no recovered errors" do
      quote_organizer.call(context)

      expect(context.fallback_errors).to eq([])
    end
  end

  context "with a nested organizer and the same step class called twice" do
    let(:audit_trail) {
      build_interactor do
        def call
          context.audit_count = (context.audit_count || 0) + 1
          @token = context.audit_count
          context.log << [:audit, @token]
        end

        def rollback
          context.log << [:audit_rollback, @token]
        end
      end
    }

    let(:subsidy_quote) {
      audit = audit_trail
      deep = build_organizer(organize: [register_trial_coupon, check_eligibility, apply_subsidy])
      build_organizer do
        organize audit, deep, audit
      end
    }

    context "when the subsidy branch succeeds but the outer review fails" do
      let(:context) {
        Interactor::Context.new(log: [], eligible: true, review_passes: false)
      }

      it "rolls back each execution instance in reverse completion order" do
        quote_organizer.call(context)

        expect(context.log).to eq([
          :lock_quote, [:audit, 1],
          :register_trial_coupon, :check_eligibility, :apply_subsidy,
          [:audit, 2],
          :standard_quote, :review_quote,
          :revert_standard_quote, [:audit_rollback, 2], :revert_subsidy,
          :revoke_trial_coupon, [:audit_rollback, 1], :release_quote_lock
        ])
      end
    end

    context "when the nested branch rejects eligibility" do
      let(:context) {
        Interactor::Context.new(log: [], eligible: false, review_passes: true)
      }

      it "recovers locally through both organizer levels" do
        result = quote_organizer.call(context)

        expect(result).to be_success
        expect(context.log).to eq([
          :lock_quote, [:audit, 1],
          :register_trial_coupon, :check_eligibility,
          :revoke_trial_coupon, [:audit_rollback, 1],
          :standard_quote, :review_quote
        ])
        expect(context.quote_lock).to eq("A")
      end
    end
  end

  context "when the local undo raises another error" do
    let(:context) {
      Interactor::Context.new(
        log: [], eligible: false, review_passes: true, coupon_revoke_fails: true
      )
    }

    it "keeps the original rejection and the undo failure visible" do
      quote_organizer.call(context)

      expect(context.fallback_errors.length).to eq(1)
      recovered = context.fallback_errors.first
      expect(recovered).to be_a(RuntimeError)
      expect(recovered.message).to eq("coupon revoke failed")
      expect(recovered.cause).to be_a(Interactor::Failure)
    end

    it "continues with the standard quote without discarded intermediate fields" do
      result = quote_organizer.call(context)

      expect(result).to be_success
      expect(context.quote).to eq("standard")
      expect(context.log).to eq([
        :lock_quote, :register_trial_coupon, :check_eligibility,
        :revoke_trial_coupon,
        :standard_quote, :review_quote
      ])
      expect(context.trial_coupon).to be_nil
      expect(context.subsidy_quote).to be_nil
      expect(context.error).to be_nil
      expect(context.standard_quote_seen).to eq(
        trial_coupon: nil, subsidy_quote: nil, error: nil
      )
    end
  end

  context "when the nested organizer is not declared with a fallback" do
    let(:quote_organizer) {
      lock = lock_quote
      subsidy = subsidy_quote
      standard = standard_quote
      review = review_quote
      build_organizer do
        organize lock, subsidy, standard, review
      end
    }

    let(:context) {
      Interactor::Context.new(log: [], eligible: false, review_passes: true)
    }

    it "keeps the existing failure and rollback contract" do
      result = quote_organizer.call(context)

      expect(result).to be_failure
      expect(context.log).to eq([
        :lock_quote, :register_trial_coupon, :check_eligibility,
        :revoke_trial_coupon, :release_quote_lock
      ])
    end
  end
end

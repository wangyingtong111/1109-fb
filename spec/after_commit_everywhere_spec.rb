# frozen_string_literal: true

RSpec.configure do |config|
  next unless config.respond_to?(:use_transactional_fixtures=)

  config.use_transactional_fixtures = false
end

RSpec.describe AfterCommitEverywhere do
  it "has a version number" do
    expect(AfterCommitEverywhere::VERSION).not_to be nil
  end

  let(:example_class) do
    Class.new do
      include ::AfterCommitEverywhere
      alias_method :aliased_after_commit, :after_commit
    end
  end
  let(:handler) { spy("handler") }

  describe "#after_commit" do
    subject do
      example_class.new.after_commit do
        handler.call
        expect(ActiveRecord::Base.connection.transaction_open?).to(be_falsey) if ActiveRecord::Base.connection_pool.active_connection?
      end
    end

    context "within transaction" do
      it "executes code only after commit" do
        ActiveRecord::Base.transaction do
          subject
          expect(handler).not_to have_received(:call)
        end
        expect(handler).to have_received(:call)
      end

      it "doesn't execute callback on rollback" do
        ActiveRecord::Base.transaction do
          subject
          raise ActiveRecord::Rollback
        end
        expect(handler).not_to have_received(:call)
      end

      context "aliased DSL method" do
        subject do
          example_class.new.aliased_after_commit do
            handler.call
            expect(ActiveRecord::Base.connection.transaction_open?).to be_falsey
          end
        end

        it "executes code only after commit" do
          ActiveRecord::Base.transaction do
            subject
            expect(handler).not_to have_received(:call)
          end
          expect(handler).to have_received(:call)
        end
      end
    end

    context "without transaction" do
      let(:without_tx) { nil }

      subject do
        example_class.new.after_commit(**{without_tx: without_tx}.compact) do
          handler.call
          expect(ActiveRecord::Base.connection.transaction_open?).to be_falsey
        end
      end

      it "executes code immediately" do
        subject
        expect(handler).to have_received(:call)
      end

      it "doesn't print any warnings as it is expected behaviour" do
        expect { subject }.not_to output.to_stderr
      end

      context "with without_tx set to WARN_AND_EXECUTE" do
        it "logs a warning and executes the block" do
          expect { subject }.to output(anything).to_stderr
          expect(handler).to have_received(:call)
        end
      end

      context "with without_tx set to RAISE" do
        let(:without_tx) { described_class::RAISE }

        it "raises an exception" do
          expect { subject }.to raise_error(
            AfterCommitEverywhere::NotInTransaction
          )
          expect(handler).not_to have_received(:call)
        end
      end

      context "with without_tx set to an invalid value" do
        let(:without_tx) { "INVALID-NO-TX-ACTION" }

        it "raises an execption" do
          expect { subject }.to raise_error(
            ArgumentError,
            "Invalid \"without_tx\": \"INVALID-NO-TX-ACTION\""
          )
          expect(handler).not_to have_received(:call)
        end
      end
    end

    context "with nested transactions" do
      it "executes code after commit of outer block of single transaction" do
        ActiveRecord::Base.transaction do
          ActiveRecord::Base.transaction do
            subject
          end
          expect(handler).not_to have_received(:call)
        end
        expect(handler).to have_received(:call)
      end

      it "executes code after commit of outer block of nested transaction" do
        ActiveRecord::Base.transaction do
          ActiveRecord::Base.transaction(requires_new: true) do
            subject
          end
          expect(handler).not_to have_received(:call)
        end
        expect(handler).to have_received(:call)
      end

      it "doesn't execute callback when rollback issued from :requires_new transaction" do
        outer_handler = spy("outer")
        ActiveRecord::Base.transaction do
          example_class.new.after_commit { outer_handler.call }
          ActiveRecord::Base.transaction(requires_new: true) do
            subject
            raise ActiveRecord::Rollback
          end
        end
        expect(outer_handler).to have_received(:call)
        expect(handler).not_to have_received(:call)
      end

      it "executes callbacks when rollback issued from default nested transaction" do
        outer_handler = spy("outer")
        ActiveRecord::Base.transaction do
          described_class.after_commit { outer_handler.call }
          ActiveRecord::Base.transaction do
            raise ActiveRecord::Rollback
          end
        end
  
        expect(outer_handler).to have_received(:call)
        expect(handler).not_to have_received(:call)
      end
    end

    context "with transactions to different databases" do
      let(:subject) do
        example_class.new.after_commit(connection: AnotherDb.connection) do
          handler.call
        end
      end

      it "executes code after commit of its transaction" do
        ActiveRecord::Base.transaction do
          AnotherDb.transaction do
            subject
            expect(handler).not_to have_received(:call)
          end
          expect(handler).to have_received(:call)
        end
      end

      it "doesn't execute callback when rollback issued" do
        ActiveRecord::Base.transaction do
          AnotherDb.transaction do
            subject
            raise ActiveRecord::Rollback
          end
        end
        expect(handler).not_to have_received(:call)
      end
    end

    it "doesn't leak connections" do
      expect { subject }.not_to change { ActiveRecord::Base.connection_pool.connections.size }
    end

    context "when connection to the database isn't established" do
      before { ActiveRecord::Base.connection_pool.disconnect! }

      it "doesn't leak connections" do
        expect { subject }.not_to change { ActiveRecord::Base.connection_pool.connections.size }
      end
    end

    context "when connection to the database has been established in another thread" do
      before { ActiveRecord::Base.connection }

      it "doesn't leak connections" do
        expect { Thread.new { subject }.join }.not_to change { ActiveRecord::Base.connection_pool.connections.size }
      end
    end
  end

  describe "#before_commit" do
    subject do
      example_class.new.before_commit do
        handler.call
        expect(ActiveRecord::Base.connection.transaction_open?).to be_truthy
      end
    end

    if ActiveRecord::VERSION::MAJOR < 5
      it "fails because it is unsupported in Rails 4" do
        expect { subject }.to raise_error(NotImplementedError) do |ex|
          expect(ex.message).to match(/Rails 5\.0\+/)
        end
      end

      next
    end

    context "within transaction" do
      it "executes code only before commit" do
        ActiveRecord::Base.transaction do
          subject
          expect(handler).not_to have_received(:call)
        end
        expect(handler).to have_received(:call)
      end

      it "doesn't execute callback on rollback" do
        ActiveRecord::Base.transaction do
          subject
          raise ActiveRecord::Rollback
        end
        expect(handler).not_to have_received(:call)
      end
    end

    context "without transaction" do
      let(:without_tx) { described_class::WARN_AND_EXECUTE }

      subject do
        example_class.new.before_commit(**{without_tx: without_tx}.compact) do
          handler.call
        end
      end

      it "executes code immediately" do
        subject
        expect(handler).to have_received(:call)
      end

      it "warns as it is unclear whether it is expected behaviour or not" do
        expect { subject }.to output(anything).to_stderr
      end

      context "with without_tx set to EXECUTE" do
        let(:without_tx) { described_class::EXECUTE }

        it "executes the handler without logging a warning" do
          expect { subject }.not_to output.to_stderr
          expect(handler).to have_received(:call)
        end
      end

      context "with without_tx set to RAISE" do
        let(:without_tx) { described_class::RAISE }

        it "raises an exception" do
          expect { subject }.to raise_error(
            AfterCommitEverywhere::NotInTransaction
          )
          expect(handler).not_to have_received(:call)
        end
      end

      context "with without_tx set to an invalid value" do
        let(:without_tx) { "INVALID-NO-TX-ACTION" }

        it "raises an execption" do
          expect { subject }.to raise_error(
            ArgumentError,
            "Invalid \"without_tx\": \"INVALID-NO-TX-ACTION\""
          )
          expect(handler).not_to have_received(:call)
        end
      end

      it "doesn't leak connections" do
        expect { subject }.not_to change { ActiveRecord::Base.connection_pool.connections.size }
      end

      context "when connection to the database isn't established" do
        before { ActiveRecord::Base.connection_pool.disconnect! }

        it "doesn't leak connections" do
          expect { subject }.not_to change { ActiveRecord::Base.connection_pool.connections.size }
        end
      end
    end

    context "with nested transactions" do
      it "executes code before commit of outer block of single transaction" do
        ActiveRecord::Base.transaction do
          ActiveRecord::Base.transaction do
            subject
          end
          expect(handler).not_to have_received(:call)
        end
        expect(handler).to have_received(:call)
      end

      it "executes code before commit of outer block of nested transaction" do
        ActiveRecord::Base.transaction do
          ActiveRecord::Base.transaction(requires_new: true) do
            subject
          end
          expect(handler).not_to have_received(:call)
        end
        expect(handler).to have_received(:call)
      end

      it "doesn't execute callback when rollback issued" do
        outer_handler = spy("outer")
        ActiveRecord::Base.transaction do
          example_class.new.before_commit { outer_handler.call }
          ActiveRecord::Base.transaction(requires_new: true) do
            subject
            raise ActiveRecord::Rollback
          end
        end
        expect(outer_handler).to have_received(:call)
        expect(handler).not_to have_received(:call)
      end
    end

    context "with transactions to different databases" do
      let(:subject) do
        example_class.new.before_commit(connection: AnotherDb.connection) do
          handler.call
        end
      end

      it "executes code before commit of its transaction" do
        ActiveRecord::Base.transaction do
          AnotherDb.transaction do
            subject
            expect(handler).not_to have_received(:call)
          end
          expect(handler).to have_received(:call)
        end
      end

      it "doesn't execute callback when rollback issued" do
        ActiveRecord::Base.transaction do
          AnotherDb.transaction do
            subject
            raise ActiveRecord::Rollback
          end
        end
        expect(handler).not_to have_received(:call)
      end
    end
  end

  describe "#after_rollback" do
    subject { example_class.new.after_rollback { handler.call } }

    context "within transaction" do
      it "executes code only after rollback" do
        ActiveRecord::Base.transaction do
          subject
          expect(handler).not_to have_received(:call)
          raise ActiveRecord::Rollback
        end
        expect(handler).to have_received(:call)
      end

      it "doesn't execute code on commit" do
        ActiveRecord::Base.transaction do
          subject
        end
        expect(handler).not_to have_received(:call)
      end
    end

    context "without transaction" do
      it "raises an exception" do
        expect { subject }.to \
          raise_error(AfterCommitEverywhere::NotInTransaction)
        expect(handler).not_to have_received(:call)
      end
    end

    context "with nested transactions" do
      it "executes code after rollback of whole single transaction" do
        outer_handler = spy("outer")
        begin
          ActiveRecord::Base.transaction do
            example_class.new.after_rollback { outer_handler.call }
            ActiveRecord::Base.transaction do
              subject
              raise "boom" # ActiveRecord::Rollback doesn't work here
              # see http://api.rubyonrails.org/classes/ActiveRecord/Transactions/ClassMethods.html#module-ActiveRecord::Transactions::ClassMethods-label-Nested+transactions
            end
          end
        rescue RuntimeError
          # Nothing to do here
        ensure
          expect(handler).to have_received(:call)
          expect(outer_handler).to have_received(:call)
        end
      end

      it "executes code after rollback of inner block of nested transaction" do
        outer_handler = spy("outer")
        ActiveRecord::Base.transaction do
          example_class.new.after_rollback { outer_handler.call }
          ActiveRecord::Base.transaction(requires_new: true) do
            subject
            raise ActiveRecord::Rollback
          end
          expect(handler).to have_received(:call)
        end
        expect(outer_handler).not_to have_received(:call)
      end
    end

    context "with transactions to different databases" do
      let(:subject) do
        example_class.new.after_rollback(connection: AnotherDb.connection) do
          handler.call
        end
      end

      it "executes code after rollback of its transaction" do
        outer_handler = spy("outer")
        ActiveRecord::Base.transaction do
          example_class.new.after_rollback { outer_handler.call }
          AnotherDb.transaction do
            subject
            raise ActiveRecord::Rollback
          end
        end
        expect(handler).to have_received(:call)
        expect(outer_handler).not_to have_received(:call)
      end

      it "doesn't execute callback when another transaction rolled back" do
        ActiveRecord::Base.transaction do
          AnotherDb.transaction do
            subject
          end
          raise ActiveRecord::Rollback
        end
        expect(handler).not_to have_received(:call)
      end
    end
  end

  describe "#in_transaction?" do
    subject { example_class.new.in_transaction? }

    it "returns true when in transaction" do
      ActiveRecord::Base.transaction do
        is_expected.to be_truthy
      end
    end

    it "returns false when not in transaction" do
      is_expected.to be_falsey
    end
  end

  describe ".after_commit" do
    subject do
      described_class.after_commit do
        handler.call
        expect(ActiveRecord::Base.connection.transaction_open?).to be_falsey
      end
    end

    it "executes code only after commit" do
      ActiveRecord::Base.transaction do
        subject
        expect(handler).not_to have_received(:call)
      end
      expect(handler).to have_received(:call)
    end

    # Here we're checking only happy path. for other tests see "#after_commit"
  end

  describe ".after_rollback" do
    subject { described_class.after_rollback { handler.call } }

    it "executes code only after rollback" do
      ActiveRecord::Base.transaction do
        subject
        expect(handler).not_to have_received(:call)
        raise ActiveRecord::Rollback
      end
      expect(handler).to have_received(:call)
    end

    # Here we're checking only happy path. for other tests see "#after_rollback"
  end

  describe ".in_transaction?" do
    subject { described_class.in_transaction? }

    it "returns true when in transaction" do
      ActiveRecord::Base.transaction do
        is_expected.to be_truthy
      end
    end

    it "returns false when not in transaction" do
      is_expected.to be_falsey
    end
  end

  shared_examples "verify in_transaction behavior" do
    it "rollbacks propogate up to the top level transaction block" do
      outer_handler = spy("outer")
      ActiveRecord::Base.transaction do
        described_class.after_commit { outer_handler.call }
        receiver.in_transaction do
          raise ActiveRecord::Rollback
        end
      end

      expect(outer_handler).not_to have_received(:call)
      expect(handler).not_to have_received(:call)
    end

    it "runs in a new transaction if no wrapping transaction is available" do
      expect(ActiveRecord::Base.connection.transaction_open?).to be_falsey
      receiver.in_transaction do
        expect(ActiveRecord::Base.connection.transaction_open?).to be_truthy
      end
    end

    it "runs new transaction even inside existing transaction if requires_new is true" do
      outer_handler, inner_handler = spy("outter"), spy("inner")
      expect(ActiveRecord::Base.connection.transaction_open?).to be_falsey
      ActiveRecord::Base.transaction do
        expect(ActiveRecord::Base.connection.transaction_open?).to be_truthy
        described_class.after_commit { outer_handler.call }
        receiver.in_transaction(requires_new: true) do
          receiver.after_commit { inner_handler.call }
          raise ActiveRecord::Rollback
        end
      end
      expect(outer_handler).to have_received(:call)
      expect(inner_handler).not_to have_received(:call)
    end

    context "when rolling back, the rollback propogates to the parent transaction block" do
      subject { receiver.after_rollback { handler.call } }

      it "executes all after_rollback calls, even when raising an ActiveRecord::Rollback" do
        outer_handler = spy("outer")
        ActiveRecord::Base.transaction do
          receiver.after_rollback { outer_handler.call }
          described_class.in_transaction do
            subject
            # ActiveRecord::Rollback works here because `in_transaction` yields without creating a new nested transaction
            raise ActiveRecord::Rollback
          end
        end

        expect(handler).to have_received(:call)
        expect(outer_handler).to have_received(:call)
      end
    end
  end

  describe "#in_transaction" do
    let(:receiver) { example_class.new }
    include_examples "verify in_transaction behavior"
  end

  describe ".in_transaction" do
    let(:receiver) { described_class }
    include_examples "verify in_transaction behavior"
  end

  describe ".collecting_after_commit" do
    before(:all) do
      ActiveRecord::Base.connection.create_table(:sync_logs, force: true) do |t|
        t.string :name
      end
    end

    after(:all) do
      ActiveRecord::Base.connection.drop_table(:sync_logs, if_exists: true)
    end

    def insert_row(name)
      quoted = ActiveRecord::Base.connection.quote(name)
      ActiveRecord::Base.connection.execute("INSERT INTO sync_logs (name) VALUES (#{quoted})")
    end

    def row_count(name)
      quoted = ActiveRecord::Base.connection.quote(name)
      ActiveRecord::Base.connection.select_value(
        "SELECT COUNT(*) FROM sync_logs WHERE name = #{quoted}"
      ).to_i
    end

    it "collects failures, runs remaining callbacks in order, and retries failed actions" do
      calls = []
      b_attempts = 0
      tx_open_during_b = []
      receipt = nil

      ActiveRecord::Base.transaction do
        insert_row("widget")
        receipt = described_class.collecting_after_commit do |c|
          c.add(:a) { calls << :a }
          c.add(:b) do
            b_attempts += 1
            tx_open_during_b << ActiveRecord::Base.connection.transaction_open?
            raise "boom" if b_attempts == 1

            calls << :b
          end
          c.add(:c) { calls << :c }
        end
      end

      # the write is really committed and visible in the database
      expect(row_count("widget")).to eq(1)
      # B failed but C still ran, in registration order
      expect(calls).to eq(%i[a c])
      expect(receipt).to be_committed
      expect(receipt).not_to be_success
      expect(receipt.failures.map(&:name)).to eq(%i[b])
      expect(receipt.entry(:b).error.message).to eq("boom")
      expect(receipt.entry(:b).attempts).to eq(1)

      receipt.retry_failed

      # only B was re-run, once, outside of any transaction
      expect(calls).to eq(%i[a c b])
      expect(tx_open_during_b).to eq([false, false])
      expect(receipt.entry(:b)).to be_success
      expect(receipt.entry(:b).attempts).to eq(2)
      expect(receipt).to be_success
      expect(receipt.failures).to be_empty
    end

    it "doesn't produce a retryable committed receipt on rollback" do
      calls = []
      receipt = nil

      ActiveRecord::Base.transaction do
        insert_row("rolled-back")
        receipt = described_class.collecting_after_commit do |c|
          c.add(:a) { calls << :a }
        end
        raise ActiveRecord::Rollback
      end

      expect(row_count("rolled-back")).to eq(0)
      expect(calls).to be_empty
      expect(receipt).to be_rolled_back
      expect(receipt).not_to be_committed
      expect(receipt).not_to be_success
      expect(receipt.failures).to be_empty

      expect { receipt.retry_failed }.not_to(change { calls })
    end

    it "scopes failures to their own commit round even with same-named actions" do
      calls = []
      should_fail = true
      receipt_one = receipt_two = nil

      ActiveRecord::Base.transaction do
        receipt_one = described_class.collecting_after_commit do |c|
          c.add(:sync) do
            raise "boom" if should_fail

            calls << :one
          end
        end
      end

      ActiveRecord::Base.transaction do
        receipt_two = described_class.collecting_after_commit do |c|
          c.add(:sync) { calls << :two }
        end
      end

      expect(calls).to eq(%i[two])
      expect(receipt_one.failures.map(&:name)).to eq(%i[sync])
      expect(receipt_two).to be_success

      should_fail = false
      receipt_one.retry_failed

      expect(calls).to eq(%i[two one])
      expect(receipt_one).to be_success
      expect(receipt_two.entry(:sync).attempts).to eq(1)
    end

    it "keeps still-failing actions in the receipt with the latest attempt visible" do
      attempts = 0
      receipt = nil

      ActiveRecord::Base.transaction do
        receipt = described_class.collecting_after_commit do |c|
          c.add(:flaky) do
            attempts += 1
            raise "failure ##{attempts}"
          end
        end
      end

      expect(receipt.entry(:flaky).error.message).to eq("failure #1")

      receipt.retry_failed

      expect(receipt.entry(:flaky).attempts).to eq(2)
      expect(receipt.entry(:flaky).error.message).to eq("failure #2")
      expect(receipt.failures.map(&:name)).to eq(%i[flaky])
      expect(receipt).not_to be_success
    end

    it "raises when retrying before the transaction is sealed" do
      receipt = nil

      ActiveRecord::Base.transaction do
        receipt = described_class.collecting_after_commit do |c|
          c.add(:a) { handler.call }
        end
        expect { receipt.retry_failed }.to raise_error(/hasn't been committed/)
      end

      expect(handler).to have_received(:call)
    end

    context "without transaction" do
      it "executes callbacks immediately and returns a committed receipt" do
        receipt = described_class.collecting_after_commit do |c|
          c.add(:a) { handler.call }
        end

        expect(handler).to have_received(:call)
        expect(receipt).to be_committed
        expect(receipt).to be_success
      end

      it "raises with without_tx set to RAISE" do
        expect do
          described_class.collecting_after_commit(without_tx: described_class::RAISE) do |c|
            c.add(:a) { handler.call }
          end
        end.to raise_error(AfterCommitEverywhere::NotInTransaction)
        expect(handler).not_to have_received(:call)
      end
    end

    it "is available on including classes" do
      receipt = nil

      ActiveRecord::Base.transaction do
        receipt = example_class.new.collecting_after_commit do |c|
          c.add(:a) { handler.call }
        end
      end

      expect(handler).to have_received(:call)
      expect(receipt).to be_success
    end
  end
end

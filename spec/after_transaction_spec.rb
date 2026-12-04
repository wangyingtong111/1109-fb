# frozen_string_literal: true

require "active_record"
require "after_commit_everywhere"

ActiveRecord::Base.establish_connection("sqlite3::memory:")

# Emulates a model stored in another database
class AnotherConnectionDb < ActiveRecord::Base
  establish_connection("sqlite3::memory:")
end

RSpec.describe AfterCommitEverywhere do
  include AfterCommitEverywhere

  let(:example_class) do
    Class.new do
      include ::AfterCommitEverywhere
    end
  end

  def event_signature(events)
    events.map { |event| [event.scope, event.outcome] }
  end

  describe ".after_transaction" do
    context "within a single transaction" do
      it "reports the outer commit as a transaction-scoped event" do
        events = []
        ActiveRecord::Base.transaction do
          described_class.after_transaction { |event| events << event }
        end
        expect(event_signature(events)).to eq(
          [[AfterCommitEverywhere::TransactionEvent::SCOPE_TRANSACTION,
            AfterCommitEverywhere::TransactionEvent::OUTCOME_COMMIT]],
        )
      end

      it "reports the outer rollback as a transaction-scoped event" do
        events = []
        ActiveRecord::Base.transaction do
          described_class.after_transaction { |event| events << event }
          raise ActiveRecord::Rollback
        end
        expect(event_signature(events)).to eq(
          [[AfterCommitEverywhere::TransactionEvent::SCOPE_TRANSACTION,
            AfterCommitEverywhere::TransactionEvent::OUTCOME_ROLLBACK]],
        )
      end

      it "raises when called outside a transaction" do
        expect { described_class.after_transaction { } }
          .to raise_error(AfterCommitEverywhere::NotInTransaction)
      end

      it "raises when no callback is provided" do
        expect do
          ActiveRecord::Base.transaction do
            described_class.after_transaction
          end
        end.to raise_error(ArgumentError, /Provide callback/)
      end
    end

    context "with savepoints" do
      it "reports the savepoint rollback once and then the shared outer commit" do
        first_group = []
        second_group = []

        ActiveRecord::Base.transaction do
          ActiveRecord::Base.transaction(requires_new: true) do
            described_class.after_transaction { |event| first_group << event }
            raise ActiveRecord::Rollback
          end

          expect(event_signature(first_group)).to eq(
            [[AfterCommitEverywhere::TransactionEvent::SCOPE_SAVEPOINT,
              AfterCommitEverywhere::TransactionEvent::OUTCOME_ROLLBACK]],
          )

          ActiveRecord::Base.transaction(requires_new: true) do
            described_class.after_transaction { |event| second_group << event }
          end

          expect(second_group).to be_empty
        end

        expect(event_signature(first_group)).to eq(
          [
            [AfterCommitEverywhere::TransactionEvent::SCOPE_SAVEPOINT,
             AfterCommitEverywhere::TransactionEvent::OUTCOME_ROLLBACK],
            [AfterCommitEverywhere::TransactionEvent::SCOPE_TRANSACTION,
             AfterCommitEverywhere::TransactionEvent::OUTCOME_COMMIT],
          ],
        )
        expect(event_signature(second_group)).to eq(
          [[AfterCommitEverywhere::TransactionEvent::SCOPE_TRANSACTION,
            AfterCommitEverywhere::TransactionEvent::OUTCOME_COMMIT]],
        )
      end

      it "releases the inner quota once, then reports the outer rollback" do
        inner_events = []
        outer_events = []

        ActiveRecord::Base.transaction do
          ActiveRecord::Base.transaction(requires_new: true) do
            described_class.after_transaction { |event| inner_events << event }
            raise ActiveRecord::Rollback
          end

          described_class.after_transaction { |event| outer_events << event }
          raise ActiveRecord::Rollback
        end

        expect(inner_events.count(&:savepoint_rollback?)).to eq(1)
        expect(inner_events.last).to be_transaction_rollback
        expect(event_signature(outer_events)).to eq(
          [[AfterCommitEverywhere::TransactionEvent::SCOPE_TRANSACTION,
            AfterCommitEverywhere::TransactionEvent::OUTCOME_ROLLBACK]],
        )
      end

      it "does not report a savepoint rollback when the savepoint commits" do
        events = []

        ActiveRecord::Base.transaction do
          ActiveRecord::Base.transaction(requires_new: true) do
            described_class.after_transaction { |event| events << event }
          end
        end

        expect(event_signature(events)).to eq(
          [[AfterCommitEverywhere::TransactionEvent::SCOPE_TRANSACTION,
            AfterCommitEverywhere::TransactionEvent::OUTCOME_COMMIT]],
        )
      end

      it "reports only the outer rollback when the savepoint commits but outer rolls back" do
        events = []

        ActiveRecord::Base.transaction do
          ActiveRecord::Base.transaction(requires_new: true) do
            described_class.after_transaction { |event| events << event }
          end
          raise ActiveRecord::Rollback
        end

        expect(event_signature(events)).to eq(
          [[AfterCommitEverywhere::TransactionEvent::SCOPE_TRANSACTION,
            AfterCommitEverywhere::TransactionEvent::OUTCOME_ROLLBACK]],
        )
      end

      it "notifies every observer registered in the same rolled-back savepoint" do
        first = []
        second = []

        ActiveRecord::Base.transaction do
          ActiveRecord::Base.transaction(requires_new: true) do
            described_class.after_transaction { |event| first << event }
            described_class.after_transaction { |event| second << event }
            raise ActiveRecord::Rollback
          end
        end

        signature = [
          [AfterCommitEverywhere::TransactionEvent::SCOPE_SAVEPOINT,
           AfterCommitEverywhere::TransactionEvent::OUTCOME_ROLLBACK],
          [AfterCommitEverywhere::TransactionEvent::SCOPE_TRANSACTION,
           AfterCommitEverywhere::TransactionEvent::OUTCOME_COMMIT],
        ]
        expect(event_signature(first)).to eq(signature)
        expect(event_signature(second)).to eq(signature)
      end
    end

    context "when included into a class" do
      it "is available as an instance method" do
        events = []

        ActiveRecord::Base.transaction do
          example_class.new.after_transaction { |event| events << event }
        end

        expect(events.last).to be_transaction_commit
      end
    end

    context "with a transaction on another database" do
      it "observes the savepoint rollback and commit of its own connection" do
        events = []

        ActiveRecord::Base.transaction do
          AnotherConnectionDb.transaction do
            AnotherConnectionDb.transaction(requires_new: true) do
              described_class.after_transaction(
                connection: AnotherConnectionDb.connection,
              ) { |event| events << event }
              raise ActiveRecord::Rollback
            end
          end
        end

        expect(event_signature(events)).to eq(
          [
            [AfterCommitEverywhere::TransactionEvent::SCOPE_SAVEPOINT,
             AfterCommitEverywhere::TransactionEvent::OUTCOME_ROLLBACK],
            [AfterCommitEverywhere::TransactionEvent::SCOPE_TRANSACTION,
             AfterCommitEverywhere::TransactionEvent::OUTCOME_COMMIT],
          ],
        )
      end
    end
  end

  describe "#after_rollback" do
    it "keeps its original single-callback trigger timing" do
      handler = spy("handler")
      outer_handler = spy("outer_handler")

      ActiveRecord::Base.transaction do
        described_class.after_rollback { outer_handler.call }
        ActiveRecord::Base.transaction(requires_new: true) do
          described_class.after_rollback { handler.call }
          raise ActiveRecord::Rollback
        end
        expect(handler).to have_received(:call).once
      end

      expect(outer_handler).not_to have_received(:call)
    end
  end
end

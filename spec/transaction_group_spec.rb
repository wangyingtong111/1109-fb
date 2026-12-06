# frozen_string_literal: true

RSpec.describe AfterCommitEverywhere::TransactionGroup do
  let(:group) { described_class.new }
  let(:handler) { spy("handler") }

  def current_transaction(connection_class = ActiveRecord::Base)
    connection_class.connection.current_transaction
  end

  describe "#register" do
    it "raises NotInTransaction when there is no open transaction" do
      expect { group.register(transaction: current_transaction) }.to raise_error(AfterCommitEverywhere::NotInTransaction)
    end

    it "returns the registered real transaction" do
      ActiveRecord::Base.transaction do
        tx = current_transaction
        expect(group.register(transaction: tx)).to eq(tx)
      end
    end

    it "registers the same real transaction only once" do
      ActiveRecord::Base.transaction do
        tx = current_transaction
        group.register(transaction: tx)
        group.register(transaction: tx)
        expect(group.seal).to eq([tx])
      end
    end

    context "when registration happens inside a savepoint" do
      it "attributes the member to the outer real transaction" do
        real = nil
        ActiveRecord::Base.transaction do
          real = current_transaction
          ActiveRecord::Base.transaction(requires_new: true) do
            group.register(transaction: current_transaction)
          end
          expect(group.seal).to eq([real])
        end
      end

      it "observes the outer transaction fate, not the savepoint one" do
        results = []
        ActiveRecord::Base.transaction do
          ActiveRecord::Base.transaction(requires_new: true) do
            group.register(transaction: current_transaction)
            raise ActiveRecord::Rollback
          end
          group.seal
          group.after_complete { |result| results << result }
          expect(results).to be_empty
        end
        expect(results.size).to eq(1)
        expect(results.first.committed.size).to eq(1)
        expect(results.first.rolled_back).to be_empty
      end
    end

    context "when the group is already sealed" do
      it "raises AlreadySealed" do
        ActiveRecord::Base.transaction do
          group.register(transaction: current_transaction)
          group.seal
          expect { group.register(transaction: current_transaction) }.to raise_error(described_class::AlreadySealed)
        end
      end

      it "raises AlreadySealed even from an after_commit callback being processed" do
        error = nil
        ActiveRecord::Base.transaction do
          group.register(transaction: current_transaction)
          group.seal
          AfterCommitEverywhere.after_commit do
            begin
              group.register(transaction: current_transaction)
            rescue => e
              error = e
            end
          end
        end
        expect(error).to be_a(described_class::AlreadySealed)
      end
    end
  end

  describe "#seal" do
    it "returns the registered transactions" do
      ActiveRecord::Base.transaction do
        tx = current_transaction
        group.register(transaction: tx)
        expect(group.seal).to eq([tx])
      end
    end

    it "raises AlreadySealed when called twice" do
      ActiveRecord::Base.transaction do
        group.register(transaction: current_transaction)
        group.seal
        expect { group.seal }.to raise_error(described_class::AlreadySealed)
      end
    end
  end

  describe "#after_complete" do
    it "requires a callback" do
      expect { group.after_complete }.to raise_error(ArgumentError)
    end

    it "is called once with all members committed" do
      results = []
      ActiveRecord::Base.transaction do
        group.register(transaction: current_transaction)
        group.seal
        group.after_complete { |result| results << result }
        expect(results).to be_empty
      end
      expect(results.size).to eq(1)
      expect(results.first.committed.size).to eq(1)
      expect(results.first.rolled_back).to be_empty
    end

    it "is called once with the member rolled back" do
      results = []
      ActiveRecord::Base.transaction do
        group.register(transaction: current_transaction)
        group.seal
        group.after_complete { |result| results << result }
        raise ActiveRecord::Rollback
      end
      expect(results.size).to eq(1)
      expect(results.first.committed).to be_empty
      expect(results.first.rolled_back.size).to eq(1)
    end

    it "is called immediately if the group is already completed" do
      results = []
      ActiveRecord::Base.transaction do
        group.register(transaction: current_transaction)
        group.seal
      end
      expect(group).to be_completed
      group.after_complete { |result| results << result }
      expect(results.size).to eq(1)
    end

    context "with transactions on different connections" do
      it "notifies only after the last transaction finalizes, reporting each outcome" do
        tx_a = nil
        tx_b = nil
        results = []
        ActiveRecord::Base.transaction do
          tx_a = current_transaction
          AnotherDb.transaction do
            tx_b = current_transaction(AnotherDb)
            group.register(transaction: tx_a)
            group.register(transaction: tx_b)
            expect(group.seal).to eq([tx_a, tx_b])
            group.after_complete { |result| results << result }
          end
          expect(results).to be_empty
          expect(group).not_to be_completed
          raise ActiveRecord::Rollback
        end
        expect(results.size).to eq(1)
        expect(results.first.committed).to eq([tx_b])
        expect(results.first.rolled_back).to eq([tx_a])
      end

      it "reports both transactions committed" do
        tx_a = nil
        tx_b = nil
        results = []
        ActiveRecord::Base.transaction do
          tx_a = current_transaction
          AnotherDb.transaction do
            tx_b = current_transaction(AnotherDb)
            group.register(transaction: tx_a)
            group.register(transaction: tx_b)
            group.seal
            group.after_complete { |result| results << result }
          end
          expect(results).to be_empty
        end
        expect(results.size).to eq(1)
        expect(results.first.committed).to eq([tx_a, tx_b])
        expect(results.first.rolled_back).to be_empty
      end
    end

    context "when the connection is reused for another round" do
      it "doesn't let the completed group affect the new one" do
        first_results = []
        ActiveRecord::Base.transaction do
          group.register(transaction: current_transaction)
          group.seal
          group.after_complete { |result| first_results << result }
        end
        expect(first_results.size).to eq(1)

        second_group = described_class.new
        second_results = []
        ActiveRecord::Base.transaction do
          second_group.register(transaction: current_transaction)
          second_group.seal
          second_group.after_complete { |result| second_results << result }
          raise ActiveRecord::Rollback
        end

        expect(second_results.size).to eq(1)
        expect(second_results.first.committed).to be_empty
        expect(second_results.first.rolled_back.size).to eq(1)
        expect(first_results.size).to eq(1)
      end
    end

    it "doesn't interfere with regular after_commit callbacks on the same transaction" do
      results = []
      ActiveRecord::Base.transaction do
        group.register(transaction: current_transaction)
        group.seal
        group.after_complete { |result| results << result }
        AfterCommitEverywhere.after_commit { handler.call }
      end
      expect(handler).to have_received(:call)
      expect(results.size).to eq(1)
    end
  end

  describe ".transaction_group" do
    it "builds a new group via the module and the included DSL" do
      expect(AfterCommitEverywhere.transaction_group).to be_a(described_class)

      example_class = Class.new { include ::AfterCommitEverywhere }
      expect(example_class.new.transaction_group).to be_a(described_class)
    end
  end
end

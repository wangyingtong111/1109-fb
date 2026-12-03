# frozen_string_literal: true

RSpec.describe(Dry::Monads::Validated::Trial) do
  include Dry::Monads::Validated::Mixin

  trial = described_class
  entry = trial::Entry
  skipped = trial::Skipped

  let(:calls) { [] }

  let(:actions) do
    {
      A: -> { calls << :A; Valid(7) },
      B: -> { calls << :B; Invalid(["B", "missing_digit"]) },
      C: -> { calls << :C; Invalid(["C", "doc_conflict"]) }
    }
  end

  describe ".run" do
    subject(:result) { trial.run(actions) }

    it "keeps the passed value together with the failure sources" do
      expect(result.summary).to eql(passed: { A: 7 }, failed: [:B, :C])
    end

    it "keeps every structured error in its own slot" do
      expect(result.errors).to eql(
        B: ["B", "missing_digit"],
        C: ["C", "doc_conflict"]
      )
    end

    it "runs every action exactly once" do
      result
      expect(calls).to contain_exactly(:A, :B, :C)
    end

    it "does not merge two identical failure payloads" do
      duplicate = trial.run(x: -> { Invalid(["same"]) }, y: -> { Invalid(["same"]) })
      expect(duplicate.errors).to eql(x: ["same"], y: ["same"])
    end

    it "preserves the all-or-nothing Result contract" do
      expect(result.to_result).to eql(
        Dry::Monads::Failure(["B", "missing_digit", "C", "doc_conflict"])
      )
    end

    it "returns Success with the ordered values when every row passes" do
      all_valid = trial.run(A: -> { Valid(7) }, B: -> { Valid(5) }, C: -> { Valid(2) })
      expect(all_valid.to_result).to eql(Dry::Monads::Success([7, 5, 2]))
      expect(all_valid).to be_passed
    end
  end

  describe "dependency handling" do
    let(:dependencies) { { S: %i[A C], D: [:A] } }

    let(:batch) do
      {
        A: -> { calls << :A; Valid(7) },
        B: -> { calls << :B; Invalid(["B"]) },
        C: -> { calls << :C; Invalid(["C"]) },
        S: -> { calls << :S; Valid(:summary) },
        D: -> { calls << :D; Valid(:stat) }
      }
    end

    subject(:first_round) { trial.run(batch, dependencies) }

    it "skips the blocked row but still runs the independent row" do
      expect(first_round.summary).to eql(
        passed: { A: 7, D: :stat },
        failed: [:B, :C],
        skipped: [:S]
      )
    end

    it "never executes the skipped row" do
      first_round
      expect(calls).to contain_exactly(:A, :B, :C, :D)
    end

    it "reports the missing requirement instead of treating it as a failure" do
      pending = first_round.entry(:S)
      expect(pending).to be_skipped
      expect(pending.missing).to eql([:C])
      expect(first_round.failed_entries.map(&:id)).to eql([:B, :C])
    end
  end

  describe "#rerun" do
    let(:dependencies) { { S: %i[A C], D: [:A] } }

    let(:batch) do
      {
        A: -> { calls << :A; Valid(7) },
        B: -> { calls << :B; Invalid(["B"]) },
        C: -> { calls << :C; Invalid(["C"]) },
        S: -> { calls << :S; Valid(:summary) },
        D: -> { calls << :D; Valid(:stat) }
      }
    end

    let(:first_round) { trial.run(batch, dependencies) }

    it "reuses the untouched passed receipt and only recomputes the edited row" do
      rerun_calls = []
      second = first_round.rerun(
        [:C],
        { C: -> { rerun_calls << :C; Valid(2) } },
        dependencies
      )

      expect(rerun_calls).to eql([:C])
      expect(second.value(:A)).to eql(7)
      expect(second.entry(:A)).to be(first_round.entry(:A))
      expect(second.entry(:S)).to be_skipped
    end

    it "runs a previously skipped row once its requirements pass" do
      second = first_round.rerun([:C], { C: -> { Valid(2) } }, dependencies)
      third = second.rerun([:S], { S: -> { Valid(:summary2) } }, dependencies)

      expect(third.summary).to eql(
        passed: { A: 7, C: 2, D: :stat, S: :summary2 },
        failed: [:B]
      )
    end

    it "recomputes a row only when its own input changed, together with its dependents" do
      second = first_round.rerun([:C], { C: -> { Valid(2) } }, dependencies)
      rerun_calls = []
      third = second.rerun(
        [:A],
        {
          A: -> { rerun_calls << :A; Valid(8) },
          D: -> { rerun_calls << :D; Valid(:stat2) },
          S: -> { rerun_calls << :S; Valid(:summary3) }
        },
        dependencies
      )

      expect(rerun_calls).to contain_exactly(:A, :D, :S)
      expect(third.value(:A)).to eql(8)
      expect(third.entry(:C)).to be(second.entry(:C))
      expect(third.entry(:A)).to be_an(entry)
      expect(third.entry(:A).id).to eql(:A)
      expect(third.entry(:A).outcome).to be_a(Dry::Monads::Validated::Valid)
    end

    it "skips a dependent when its recomputed requirement fails" do
      second = first_round.rerun([:C], { C: -> { Valid(2) } }, dependencies)
      third = second.rerun(
        [:A],
        { A: -> { Invalid(["A-bad"]) }, S: -> { Valid(:never) }, D: -> { Valid(:never) } },
        dependencies
      )

      expect(third.entry(:S)).to be_skipped
      expect(third.entry(:S).missing).to eql([:A])
      expect(third.entry(:D)).to be_skipped
      expect(third.summary).to eql(
        passed: { C: 2 },
        failed: [:A, :B],
        skipped: %i[S D]
      )
    end
  end

  describe "#value" do
    subject(:result) { trial.run(A: -> { Valid(7) }, C: -> { Invalid(["C"]) }) }

    it "reads a previously produced value" do
      expect(result.value(:A)).to eql(7)
    end

    it "raises KeyError for a row without a passed outcome" do
      expect { result.value(:C) }.to raise_error(KeyError, /no passed value/)
      expect { result.value(:Z) }.to raise_error(KeyError, /no passed value/)
    end
  end

  describe trial::Entry do
    it "exposes the input row identity and structured outcome" do
      valid_entry = entry.new(:A, Valid(7))
      expect(valid_entry).to be_passed
      expect(valid_entry.value!).to eql(7)
      expect(valid_entry.inspect).to eql("Entry(:A, Valid(7))")
    end

    it "keeps failure payloads readable" do
      invalid_entry = entry.new(:B, Invalid(["B"]))
      expect(invalid_entry).to be_failed
      expect(invalid_entry.error).to eql(["B"])
    end

    it "exposes the missing identities of a skipped row" do
      pending_entry = entry.new(:S, skipped.new([:C]))
      expect(pending_entry).to be_skipped
      expect(pending_entry.missing).to eql([:C])
      expect(pending_entry.inspect).to eql("Entry(:S, Skipped([:C]))")
    end
  end
end

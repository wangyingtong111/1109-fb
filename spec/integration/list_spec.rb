# frozen_string_literal: true

RSpec.describe(Dry::Monads::List) do
  list = described_class

  context "mapping a block" do
    it "maps a block over list values" do
      expect(list[1, 2, 3].fmap { _1 + 1 }).to eql(list[2, 3, 4])
    end
  end

  context "binding a block" do
    it "binds a block" do
      expect(list[1, 2, 3].bind { [_1 + 1, _1 + 2] }).to eql(list[2, 3, 3, 4, 4, 5])
    end
  end

  describe(described_class::Mixin) do
    subject { Class.new { include Dry::Monads::List::Mixin } }

    it "adds List constructor" do
      expect(subject.new.List([1])).to eql(list[1])
    end
  end

  describe list::Validated do
    include Dry::Monads::Validated::Mixin

    it "traverses errors" do
      errors = list::Validated[
        Invalid(:no_email), Invalid(:no_name), Valid(age: 29)
      ]

      expect(errors.traverse).to eql(Invalid(list[:no_email, :no_name]))
    end

    it "traverses valids" do
      errors = list::Validated[
        Valid("john@doe.me"), Valid("John")
      ]

      expect(errors.traverse).to eql(Valid(list["john@doe.me", "John"]))
    end

    it "partitions passed values and failure objects without re-running checks" do
      outcomes = list::Validated[
        Valid(7), Invalid(["B"]), Invalid(["C"]), Valid(2)
      ]

      passed, failed = outcomes.partition

      expect(passed).to eql(list::Validated[7, 2])
      expect(failed.map(&:error).to_a).to eql([["B"], ["C"]])
    end

    it "builds an identity-keyed trial from computed outcomes" do
      outcomes = list::Validated[Valid(7), Invalid(["B"]), Invalid(["C"])]

      expect(outcomes.trial(%i[A B C]).summary).to eql(
        passed: { A: 7 },
        failed: %i[B C]
      )
    end

    it "rejects an identity list of the wrong size" do
      outcomes = list::Validated[Valid(7), Invalid(["B"])]

      expect { outcomes.trial([:A]) }.to raise_error(ArgumentError, /ids must match/)
    end
  end
end

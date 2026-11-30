# frozen_string_literal: true

require "dry/validation/contract"

RSpec.describe Dry::Validation::Contract, "Rule#each with dependencies" do
  subject(:contract) { contract_class.new }

  context "with row field dependencies" do
    let(:contract_class) do
      Class.new(Dry::Validation::Contract) do
        def self.name
          "TestContract"
        end

        params do
          required(:items).array(:hash) do
            required(:note).filled(:string)
            required(:qty).filled(:integer)
            required(:details).hash do
              required(:limit).filled(:integer)
              required(:lines).array(:hash) do
                required(:max).filled(:integer)
              end
            end
          end
        end

        attr_reader :qty_checks, :nested_checks

        def initialize(**)
          super
          @qty_checks = []
          @nested_checks = []
        end

        def record_qty(index, qty)
          @qty_checks << [index, qty]
        end

        def record_nested(index, max)
          @nested_checks << [index, max]
        end

        rule(:items).each(deps: [:qty]) do |index:|
          record_qty(index, value[:qty])
          key([*key.path.keys, :qty]).failure("must be at most 5") if value[:qty] > 5
        end

        rule(:items).each(deps: [[:details, :lines, 0, :max]]) do |index:, context:|
          record_nested(index, value[:details][:lines][0][:max])
          context[:seen] ||= []
          context[:seen] << index
        end
      end
    end

    let(:input) do
      {
        items: [
          {note: nil, qty: "9", details: {limit: "1", lines: [{max: "4"}]}},
          {note: "ok", qty: "oops", details: {limit: 1, lines: [{max: 7}]}},
          {note: "ok", qty: "3", details: {limit: 2, lines: [{max: "8"}]}},
          {note: "ok", qty: "4", details: {limit: 2, lines: [{max: "bad"}]}},
          {note: nil, qty: "13", details: {limit: 2, lines: [{max: 9}]}}
        ]
      }
    end

    it "runs a check when its dependencies parsed, even if other fields did not" do
      result = contract.(input)

      expect(result.errors.to_h).to eql(
        items: {
          0 => {note: ["must be filled"], qty: ["must be at most 5"]},
          1 => {qty: ["must be an integer"]},
          3 => {details: {lines: {0 => {max: ["must be an integer"]}}}},
          4 => {note: ["must be filled"], qty: ["must be at most 5"]}
        }
      )
      expect(contract.qty_checks).to eql([[0, 9], [2, 3], [3, 4], [4, 13]])
    end

    it "checks nested dependencies per item without disabling the whole column" do
      result = contract.(input)

      expect(contract.nested_checks).to eql([[0, 4], [1, 7], [2, 8], [4, 9]])
      expect(result.context[:seen]).to eql([0, 1, 2, 4])
      expect(result.errors.to_h[:items]).not_to have_key(2)
    end

    it "does not execute any item when the parent array failed" do
      result = contract.(items: "not an array")

      expect(result.errors.to_h).to eql(items: ["must be an array"])
      expect(contract.qty_checks).to be_empty
      expect(contract.nested_checks).to be_empty
      expect(result.context[:seen]).to be_nil
    end
  end

  context "with a rule adding field and row-root diagnostics" do
    let(:contract_class) do
      Class.new(Dry::Validation::Contract) do
        def self.name
          "TestContract"
        end

        config.messages.load_paths << SPEC_ROOT.join("fixtures/messages/errors.en.yml").realpath

        params do
          required(:items).array(:hash) do
            required(:note).filled(:string)
            required(:qty).filled(:integer)
          end
        end

        attr_reader :checks

        def initialize(**)
          super
          @checks = []
        end

        def record_check(index)
          @checks << index
        end

        rule(:items).each(deps: [:qty]) do |index:, context:|
          record_check(index)
          context[:processed] ||= []
          context[:processed] << index

          key.failure(:row_invalid) if value[:qty] == 13
          key([*key.path.keys, :qty]).failure(:too_big) if value[:qty] > 10
        end
      end
    end

    it "preserves paths, messages, context and schema errors" do
      result = contract.(
        items: [
          {note: nil, qty: 13},
          {note: "ok", qty: "oops"},
          {note: "ok", qty: 2}
        ]
      )

      expect(result.errors.to_h).to eql(
        items: {
          0 => [
            ["row is invalid"],
            {note: ["must be filled"], qty: ["is too big!"]}
          ],
          1 => {qty: ["must be an integer"]}
        }
      )
      expect(contract.checks).to eql([0, 2])
      expect(result.context[:processed]).to eql([0, 2])
    end
  end

  context "without explicit dependencies" do
    let(:contract_class) do
      Class.new(Dry::Validation::Contract) do
        def self.name
          "TestContract"
        end

        params do
          required(:items).array(:hash) do
            required(:note).filled(:string)
            required(:qty).filled(:integer)
          end
        end

        attr_reader :checks

        def initialize(**)
          super
          @checks = []
        end

        def record_check(index)
          @checks << index
        end

        rule(:items).each do |index:|
          record_check(index)
        end
      end
    end

    it "keeps skipping items with any schema error" do
      result = contract.(items: [{note: nil, qty: 9}, {note: "ok", qty: 3}])

      expect(result.errors.to_h).to eql(
        items: {0 => {note: ["must be filled"]}}
      )
      expect(contract.checks).to eql([1])
    end
  end

  context "with a missing optional dependency" do
    let(:contract_class) do
      Class.new(Dry::Validation::Contract) do
        def self.name
          "TestContract"
        end

        params do
          required(:items).array(:hash) do
            optional(:qty).filled(:integer)
          end
        end

        attr_reader :checks

        def initialize(**)
          super
          @checks = []
        end

        def record_check(index)
          @checks << index
        end

        rule(:items).each(deps: [:qty]) do |index:|
          record_check(index)
        end
      end
    end

    it "does not execute the rule when a dependency is not available" do
      result = contract.(items: [{}, {qty: 2}])

      expect(result.errors.to_h).to eql({})
      expect(contract.checks).to eql([1])
    end
  end
end

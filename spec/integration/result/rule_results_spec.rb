# frozen_string_literal: true

RSpec.describe Dry::Validation::Result, "rule results" do
  subject(:contract) { contract_class.new(default_context: {runs: []}) }

  let(:contract_class) do
    Class.new(Dry::Validation::Contract) do
      def self.name
        "RuleResultsContract"
      end

      params do
        required(:qty).filled(:integer)
        required(:valid).filled(:string)
      end

      rule(:qty) do |context:|
        context[:runs] << :estimate
        key.failure("must be less than or equal to 10") if value > 10
      end

      rule(:valid) do |context:|
        context[:runs] << :valid
        key.failure("is blocked") if value == "blocked"
      end
    end
  end

  it "reports a rule blocked by a schema error and still runs independent rules" do
    result = contract.(qty: "bad", valid: "ok")

    expect(result.errors.to_h).to eql(qty: ["must be an integer"])
    expect(result.context[:runs]).to eql([:valid])

    qty_result = result.rule_results[:qty]
    expect(qty_result.status).to eql(:not_checked)
    expect(qty_result.checked?).to be(false)
    expect(qty_result.not_checked?).to be(true)
    expect(qty_result.blocked_by).to eql([:qty])
    expect(qty_result.blocking_paths).to eql([[:qty]])

    valid_result = result.rule_results[:valid]
    expect(valid_result.status).to eql(:passed)
    expect(valid_result.checked?).to be(true)
  end

  it "distinguishes a passed rule from an actual business failure" do
    passed = contract.(qty: "bad", valid: "ok")
    failed = contract.(qty: "bad", valid: "blocked")

    expect(passed.rule_results[:valid].status).to eql(:passed)
    expect(passed.rule_results[:qty].status).to eql(:not_checked)

    expect(failed.errors.to_h).to eql(
      qty: ["must be an integer"],
      valid: ["is blocked"]
    )
    expect(failed.rule_results[:valid].status).to eql(:failed)
    expect(failed.rule_results[:qty].status).to eql(:not_checked)
  end

  it "runs the blocked rule again when the dependency becomes valid" do
    result = contract.(qty: "11", valid: "ok")

    expect(result.context[:runs]).to eql(%i[estimate valid])
    expect(result.errors.to_h).to eql(qty: ["must be less than or equal to 10"])
    expect(result.rule_results.statuses).to eql(qty: :failed, valid: :passed)

    recovered = contract.(qty: "5", valid: "ok")

    expect(recovered.errors.to_h).to eql({})
    expect(recovered.rule_results.statuses).to eql(qty: :passed, valid: :passed)
  end

  it "keeps one result per declared rule even when keys repeat" do
    contract_class.rule(:qty) { key.failure("first") }
    contract_class.rule(:qty) { key.failure("second") }

    result = contract.(qty: "bad", valid: "ok")

    expect(result.rule_results.all_for_key(:qty).size).to be(3)
    expect(result.rule_results.all_for_key(:qty).map(&:index)).to eql([0, 2, 3])
  end

  it "can be requested explicitly without changing the error tree" do
    result = contract.(qty: "bad", valid: "ok", rule_results: true)

    expect(result.errors.to_h).to eql(qty: ["must be an integer"])
    expect(result.rule_details.map(&:to_h)).to eql(
      [
        {index: 0, keys: [:qty], status: :not_checked, blocked_by: [:qty]},
        {index: 1, keys: [:valid], status: :passed}
      ]
    )
  end
end

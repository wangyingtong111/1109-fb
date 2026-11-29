# frozen_string_literal: true

require "dry/validation/contract"

RSpec.describe Dry::Validation::Contract, "transform_values mode" do
  subject(:contract) do
    Class.new(Dry::Validation::Contract) do
      config.transform_values = true

      params do
        required(:starts_on).filled(:integer)
        optional(:ends_on).filled(:integer)
      end

      rule(:starts_on, :ends_on) do
        set_value(:ends_on, values[:starts_on] + 1) unless key?(:ends_on)
      end

      rule(:ends_on) do
        key.failure("exceeds the allowed bound of 3") if key? && value > 3
      end
    end
  end

  it "lets later rules validate derived values and tracks their provenance" do
    result = contract.(starts_on: 3)

    expect(result).to be_failure
    expect(result.errors.first.text).to eq("exceeds the allowed bound of 3")
    expect(result.errors.first.path).to eq([:ends_on])
    expect(result.values[:ends_on]).to eq(4)
  end

  it "exposes provenance of derived values on the result" do
    provenance = contract.(starts_on: 3).provenance

    expect(provenance[:ends_on][:value]).to eq(4)
    expect(provenance[:ends_on][:rule]).to eq(%i[starts_on ends_on])
    expect(provenance[:ends_on][:previous]).to be(Dry::Validation::Undefined)
  end

  it "attaches provenance to error meta for derived keys" do
    meta = contract.(starts_on: 3).errors.first.meta

    expect(meta[:derived_value][:value]).to eq(4)
    expect(meta[:derived_value][:rule]).to eq(%i[starts_on ends_on])
  end

  it "does not mutate the submitted input" do
    input = {starts_on: 3}
    contract.(input)

    expect(input).to eq(starts_on: 3)
  end

  it "returns the transformed structure when valid" do
    result = contract.(starts_on: 1)

    expect(result).to be_success
    expect(result.to_h).to eq(starts_on: 1, ends_on: 2)
  end

  it "keeps values provided by the user" do
    result = contract.(starts_on: 1, ends_on: 3)

    expect(result).to be_success
    expect(result.to_h).to eq(starts_on: 1, ends_on: 3)
    expect(result.provenance).to be_empty
  end

  context "with the mode disabled" do
    subject(:contract) do
      Class.new(Dry::Validation::Contract) do
        params do
          required(:starts_on).filled(:integer)
          optional(:ends_on).filled(:integer)
        end

        rule(:ends_on) do
          key.failure("exceeds the allowed bound of 3") if key? && value > 3
        end
      end
    end

    it "validates as before" do
      result = contract.(starts_on: 3)

      expect(result).to be_success
      expect(result.to_h).to eq(starts_on: 3)
      expect(result.provenance).to be_empty
    end

    it "raises a clear error when a rule derives a value" do
      contract_class = Class.new(Dry::Validation::Contract) do
        params do
          required(:starts_on).filled(:integer)
        end

        rule(:starts_on) do
          set_value(:starts_on, 10)
        end
      end

      expect { contract_class.(starts_on: 3) }.to raise_error(
        Dry::Validation::ImmutableValuesError, /transform_values/
      )
    end
  end
end

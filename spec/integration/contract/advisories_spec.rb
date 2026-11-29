# frozen_string_literal: true

require "dry/validation/contract"

RSpec.describe Dry::Validation::Contract do
  subject(:contract) { contract_class.new }

  let(:contract_class) do
    Class.new(Dry::Validation::Contract) do
      params do
        required(:title).filled(:string)
        optional(:note).maybe(:string)
      end

      rule(:note) do
        key.advisory("consider adding a note") if values[:note].to_s.strip.empty?
      end

      rule(:title) do
        key.failure("is too long") if values[:title].to_s.length > 10
      end
    end
  end

  context "with only an advisory" do
    let(:result) { contract.(title: "weekly") }

    it "is a success" do
      expect(result).to be_success
    end

    it "has no errors" do
      expect(result.errors).to be_empty
    end

    it "exposes the advisory under its path" do
      expect(result.advisories.to_h).to eql(note: ["consider adding a note"])
    end

    it "flags the message as an advisory" do
      expect(result.advisories.first).to be_advisory
    end
  end

  context "with a schema error and an advisory" do
    let(:result) { contract.(title: "") }

    it "is a failure" do
      expect(result).to be_failure
    end

    it "points the error at its own path" do
      expect(result.errors.to_h).to eql(title: ["must be filled"])
    end

    it "points the advisory at its own path" do
      expect(result.advisories.to_h).to eql(note: ["consider adding a note"])
    end
  end

  context "with a rule failure" do
    let(:result) { contract.(title: "this title is way too long", note: "ok") }

    it "is a failure" do
      expect(result).to be_failure
    end

    it "treats the failure as a hard error" do
      expect(result.errors.to_h).to eql(title: ["is too long"])
      expect(result.advisories).to be_empty
    end
  end

  context "with a localized advisory" do
    let(:contract_class) do
      Class.new(Dry::Validation::Contract) do
        params do
          optional(:note).maybe(:string)
        end

        rule(:note) do
          key.advisory(:filled?) if values[:note].to_s.empty?
        end
      end
    end

    let(:result) { contract.(note: "") }

    it "is a success" do
      expect(result).to be_success
    end

    it "evaluates the advisory message" do
      expect(result.advisories.to_h).to eql(note: ["must be filled"])
    end

    it "keeps the advisory flag after evaluation" do
      expect(result.advisories(locale: :en).first).to be_advisory
      expect(result).to be_success
    end
  end

  context "with a base advisory" do
    let(:contract_class) do
      Class.new(Dry::Validation::Contract) do
        params do
          required(:title).filled(:string)
        end

        rule do
          base.advisory("consider adding more details")
        end
      end
    end

    it "is a success with a readable base advisory" do
      result = contract.(title: "weekly")

      expect(result).to be_success
      expect(result.advisories.to_h).to eql(nil => ["consider adding more details"])
    end
  end

  context "when another rule checks for errors" do
    let(:contract_class) do
      Class.new(Dry::Validation::Contract) do
        params do
          required(:title).filled(:string)
          optional(:note).maybe(:string)
        end

        rule(:note) do
          key.advisory("consider adding a note") if values[:note].to_s.strip.empty?
        end

        rule(:title) do
          key.failure("rule_error? misfired") if rule_error?(:note)
          key.failure("base_rule_error? misfired") if base_rule_error?
        end
      end
    end

    it "doesn't treat advisories as errors" do
      expect(contract.(title: "weekly")).to be_success
    end
  end
end

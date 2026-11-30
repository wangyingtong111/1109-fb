# frozen_string_literal: true

require "dry/validation/contract"

RSpec.describe Dry::Validation::Contract, "reusing a nested contract" do
  subject(:contract) { contract_class.new }

  let(:material_contract_class) do
    Class.new(Dry::Validation::Contract) do
      def self.name
        "MaterialContract"
      end

      config.messages.load_paths << SPEC_ROOT.join("fixtures/messages/material.yml").realpath

      params do
        required(:code).filled(:string)
        optional(:amount).filled(:integer, gt?: 0, lt?: 10)
        optional(:items).array(:hash) do
          required(:qty).filled(:integer)
        end
      end

      rule(:code) do
        key.failure(text: :invalid_code, code: "MAT-001") unless value.start_with?("OK")
      end

      rule(:items).each do
        key.failure(:not_allowed, list: [1, 2, 3]) unless [1, 2, 3].include?(value[:qty])
      end
    end
  end

  let(:contract_class) do
    material = material_contract_class

    Class.new(Dry::Validation::Contract) do
      def self.name
        "OrderContract"
      end

      params do
        required(:main).filled(:hash)
        required(:extra).filled(:hash)
      end

      rule(:main).validate(contract: material)
      rule(:extra).validate(contract: material)
    end
  end

  context "when both nested values are invalid" do
    subject(:result) { contract.(main: {code: "XX-1"}, extra: {code: "YY-2"}) }

    it "imports errors under the full parent paths" do
      expect(result.errors.to_h).to eql(
        main: {code: [{text: "has invalid code", code: "MAT-001"}]},
        extra: {code: [{text: "has invalid code", code: "MAT-001"}]}
      )
    end

    it "exposes errors via the full parent path" do
      expect(result.error?(%i[main code])).to be(true)
      expect(result.error?(%i[extra code])).to be(true)
    end

    it "keeps the original rule code in the error meta" do
      main_error = result.errors.find { |error| error.path == %i[main code] }
      extra_error = result.errors.find { |error| error.path == %i[extra code] }

      expect(main_error.meta[:code]).to eql("MAT-001")
      expect(extra_error.meta[:code]).to eql("MAT-001")
    end

    it "still works when the nested contract is called directly" do
      expect(material_contract_class.new.(code: "XX-1").errors.to_h).to eql(
        code: [{text: "has invalid code", code: "MAT-001"}]
      )
    end
  end

  context "with valid values and warnings in one material and array failures in the other" do
    before(:all) do
      Dry::Validation.load_extensions(:hints)
    end

    subject(:result) do
      contract.(
        main: {code: "OK-1", amount: -3},
        extra: {code: "OK-2", items: [{qty: 5}, {qty: 7}]}
      )
    end

    it "imports structured errors without importing hints" do
      expect(result.errors.to_h).to eql(
        main: {amount: ["must be greater than 0"]},
        extra: {items: {0 => ["must be one of 1, 2, 3"], 1 => ["must be one of 1, 2, 3"]}}
      )
    end

    it "nests array indexes in the imported paths" do
      paths = result.errors.map(&:path)

      expect(paths).to include([:extra, :items, 0])
      expect(paths).to include([:extra, :items, 1])
    end

    it "translates messages using the nested contract's templates and tokens" do
      item_errors = result.errors.select { |error| error.path[0..1] == %i[extra items] }

      expect(item_errors.map(&:to_s)).to eql(["must be one of 1, 2, 3", "must be one of 1, 2, 3"])
    end

    it "reproduces errors and hints when the nested contract is called directly" do
      nested = material_contract_class.new.(code: "OK-1", amount: -3)

      expect(nested.errors.to_h).to eql(amount: ["must be greater than 0"])
      expect(nested.hints.to_h).to eql(amount: ["must be less than 10"])
    end
  end

  context "with optional nested keys" do
    let(:contract_class) do
      material = material_contract_class

      Class.new(Dry::Validation::Contract) do
        def self.name
          "PartialOrderContract"
        end

        params do
          optional(:main).maybe(:hash)
          optional(:extra).maybe(:hash)
        end

        rule(:main).validate(contract: material)
        rule(:extra).validate(contract: material)
      end
    end

    it "validates only the material that was provided" do
      expect(contract.(main: {code: "OK-1"})).to be_success
      expect(contract.(extra: {code: "OK-2"})).to be_success
    end

    it "does not trigger the nested contract for a key that was not provided" do
      result = contract.(extra: {code: "XX"})

      expect(result.errors.to_h).to eql(
        extra: {code: [{text: "has invalid code", code: "MAT-001"}]}
      )
    end

    it "skips materials with nil values" do
      expect(contract.(main: nil, extra: {code: "OK-2"})).to be_success
    end
  end

  context "passing the current context to nested validations" do
    let(:material_contract_class) do
      Class.new(Dry::Validation::Contract) do
        def self.name
          "MaterialContract"
        end

        params do
          required(:code).filled(:string)
        end

        rule(:code) do |context:|
          key.failure("process state leaked") if context[:validated_code]

          context[:validated_code] = value

          if context[:region] == "eu" && !value.start_with?("EU")
            key.failure("must start with EU")
          end
        end
      end
    end

    it "lets each nested validation read the business context" do
      result = contract.({main: {code: "US-1"}, extra: {code: "EU-2"}}, {region: "eu"})

      expect(result.errors.to_h).to eql(main: {code: ["must start with EU"]})
    end

    it "does not leak process state back into the parent context" do
      result = contract.({main: {code: "EU-1"}, extra: {code: "EU-2"}}, {region: "eu"})

      expect(result.context.each.to_h).to eql(region: "eu")
    end

    it "does not leak process state from one material into the other" do
      result = contract.({main: {code: "EU-1"}, extra: {code: "EU-2"}}, {region: "eu"})

      expect(result).to be_success
    end
  end

  context "with rules following the nested validation" do
    let(:contract_class) do
      material = material_contract_class

      Class.new(Dry::Validation::Contract) do
        def self.name
          "OrderContract"
        end

        params do
          required(:main).filled(:hash)
        end

        rule(:main).validate(contract: material)

        rule(:main) do
          key.failure("must not be archived") if values[:main][:code] == "OK-ARCHIVED"
        end
      end
    end

    it "applies subsequent rules when the nested validation succeeds" do
      expect(contract.(main: {code: "OK-ARCHIVED"}).errors.to_h).to eql(
        main: ["must not be archived"]
      )
    end

    it "succeeds when both the nested contract and subsequent rules pass" do
      expect(contract.(main: {code: "OK-1"})).to be_success
    end
  end

  context "with a nested contract using its own messages configuration" do
    let(:material_contract_class) do
      Class.new(Dry::Validation::Contract) do
        def self.name
          "MaterialContract"
        end

        config.messages.load_paths << SPEC_ROOT.join("fixtures/messages/material.yml").realpath
        config.messages.default_locale = :ja

        params do
          required(:code).filled(:string)
        end

        rule(:code) do
          key.failure(:invalid_code) unless value.start_with?("OK")
        end
      end
    end

    let(:contract_class) do
      material = material_contract_class

      Class.new(Dry::Validation::Contract) do
        def self.name
          "OrderContract"
        end

        params do
          required(:main).filled(:hash)
          required(:extra).filled(:hash)
        end

        rule(:main).validate(contract: material)
        rule(:extra).validate(contract: material)

        rule(:extra) do
          key.failure("extra is not allowed") if values[:extra][:code] == "OK-BANNED"
        end
      end
    end

    it "resolves nested messages using the nested contract's configuration" do
      result = contract.(main: {code: "XX"}, extra: {code: "OK-BANNED"})

      expect(result.errors.to_h).to eql(
        main: {code: ["コードが不正です"]},
        extra: ["extra is not allowed"]
      )
    end

    it "reproduces the localized errors when the nested contract is called directly" do
      expect(material_contract_class.new.(code: "XX").errors.to_h).to eql(
        code: ["コードが不正です"]
      )
    end
  end

  context "with a localized nested contract" do
    let(:material_contract_class) do
      Class.new(Dry::Validation::Contract) do
        def self.name
          "MaterialContract"
        end

        config.messages.load_paths << SPEC_ROOT.join("fixtures/messages/material.yml").realpath

        params do
          required(:code).filled(:string)
        end

        rule(:code) do
          key.failure(:invalid_code) unless value.start_with?("OK")
        end
      end
    end

    it "imports messages that can be re-evaluated with another locale" do
      result = contract.(main: {code: "XX"}, extra: {code: "OK-1"})

      expect(result.errors.to_h).to eql(main: {code: ["has invalid code"]})
      expect(result.errors(locale: :ja).to_h).to eql(main: {code: ["コードが不正です"]})
    end
  end

  context "using validate_with within a rule block" do
    let(:contract_class) do
      material = material_contract_class

      Class.new(Dry::Validation::Contract) do
        def self.name
          "OrderContract"
        end

        params do
          required(:main).filled(:hash)
        end

        rule(:main) do
          validate_with(material.new)
        end
      end
    end

    it "imports nested errors under the full parent path" do
      expect(contract.(main: {code: "XX"}).errors.to_h).to eql(
        main: {code: [{text: "has invalid code", code: "MAT-001"}]}
      )
    end
  end
end

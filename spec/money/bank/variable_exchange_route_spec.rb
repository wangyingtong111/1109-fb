# frozen_string_literal: true

RSpec.describe Money::Bank::VariableExchange do
  subject(:bank) { described_class.new }

  before do
    bank.add_rate("USD", "JPY", 150)
    bank.add_rate("JPY", "CAD", 0.013)
  end

  describe "#exchange_route" do
    it "builds the route through the given intermediate currencies in fixed order" do
      route = bank.exchange_route("USD", "CAD", "JPY")

      expect(route.path).to eq("USD -> JPY -> CAD")
      expect(route.currencies).to eq(%w[USD JPY CAD])
      expect(route).not_to be_direct
      expect(route.steps.map(&:from)).to eq(%w[USD JPY])
      expect(route.steps.map(&:to)).to eq(%w[JPY CAD])
      expect(route.steps.map(&:rate)).to eq([150, 0.013])
    end

    it "accepts a Currency object or a symbol as an intermediate currency" do
      route = bank.exchange_route(Money::Currency.wrap("USD"), "CAD", :JPY)

      expect(route.path).to eq("USD -> JPY -> CAD")
    end

    it "supports several intermediate currencies" do
      bank.add_rate("CAD", "GBP", 0.6)

      route = bank.exchange_route("USD", "GBP", %w[JPY CAD])

      expect(route.path).to eq("USD -> JPY -> CAD -> GBP")
      expect(route.steps.size).to eq(3)
    end

    it "prefers a direct quote even when intermediates are supplied" do
      bank.add_rate("USD", "CAD", 1.25)

      route = bank.exchange_route("USD", "CAD", "JPY")

      expect(route).to be_direct
      expect(route.path).to eq("USD -> CAD")
      expect(route.steps.map(&:rate)).to eq([1.25])
    end

    it "only consults direct quotes by default" do
      expect { bank.exchange_route("USD", "CAD") }.to raise_error(
        Money::Bank::UnknownRate,
        /No conversion rate known for 'USD' -> 'CAD'/,
      )
    end

    it "does not infer reverse rates" do
      expect { bank.exchange_route("JPY", "USD", []) }.to raise_error(
        Money::Bank::UnknownRate,
        /No conversion rate known for 'JPY' -> 'USD'/,
      )
    end

    it "does not infer self loops" do
      expect { bank.exchange_route("USD", "CAD", ["USD"]) }.to raise_error(
        Money::Bank::UnknownRate,
        /No conversion rate known for 'USD' -> 'USD'/,
      )
    end

    it "names the missing leg when an intermediate quote is absent" do
      expect { bank.exchange_route("USD", "EUR", "JPY") }.to raise_error(
        Money::Bank::UnknownRate,
        /No conversion rate known for 'JPY' -> 'EUR'/,
      )
    end

    it "returns an empty route for identical currencies" do
      route = bank.exchange_route("USD", "USD", "JPY")

      expect(route).to be_empty
      expect(route.rate).to be_nil
      expect(route.path).to eq("")
    end

    it "combines the quoted rates without rounding intermediate legs" do
      route = bank.exchange_route("USD", "CAD", "JPY")

      expect(route.rate).to eq(BigDecimal("1.95"))
    end
  end

  describe "#exchange_with" do
    let(:one_usd_cent) { Money.new(1, "USD", bank: bank) }

    it "exchanges through intermediate currencies and rounds only at the final currency" do
      result = bank.exchange_with(one_usd_cent, "CAD", via: "JPY", &:truncate)

      expect(result).to eq(Money.new(1, "CAD"))
    end

    it "keeps full precision on every intermediate leg" do
      result = bank.exchange_with(Money.new(1000, "USD", bank: bank), "CAD", via: "JPY")

      expect(result).to eq(Money.new(1950, "CAD"))
    end

    it "applies the configured rounding method only to the final amount" do
      truncating_bank = described_class.new(&:truncate)
      truncating_bank.add_rate("USD", "JPY", 150)
      truncating_bank.add_rate("JPY", "CAD", 0.013)

      result = truncating_bank.exchange_with(Money.new(1, "USD", bank: truncating_bank), "CAD", via: "JPY")

      expect(result).to eq(Money.new(1, "CAD"))
    end

    it "uses the direct quote when one is available" do
      bank.add_rate("USD", "CAD", 1.25)

      result = bank.exchange_with(one_usd_cent, "CAD", via: "JPY")

      expect(result).to eq(Money.new(1, "CAD"))
    end

    it "raises UnknownRate without intermediates when only indirect quotes exist" do
      expect { bank.exchange_with(one_usd_cent, "CAD") }.to raise_error(Money::Bank::UnknownRate)
    end

    it "raises UnknownRate for an unquoted reverse leg" do
      expect { bank.exchange_with(Money.new(1, "JPY", bank: bank), "USD", via: []) }
        .to raise_error(Money::Bank::UnknownRate)
    end

    it "exchanges across currencies with different subunit sizes" do
      result = bank.exchange_with(Money.new(1000, "USD", bank: bank), "CAD", via: "JPY", &:truncate)

      expect(result).to eq(Money.new(1950, "CAD"))
    end
  end

  describe "Money#exchange_to" do
    it "forwards the intermediate currencies to the bank" do
      result = Money.new(1, "USD", bank: bank).exchange_to("CAD", via: "JPY", &:truncate)

      expect(result).to eq(Money.new(1, "CAD"))
      expect(result.currency).to eq(Money::Currency.wrap("CAD"))
    end
  end
end

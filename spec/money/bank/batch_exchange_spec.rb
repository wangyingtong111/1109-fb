# frozen_string_literal: true

RSpec.describe Money::Bank::VariableExchange do
  describe "#exchange_batch" do
    subject(:bank) { described_class.new }

    it "returns a receipt in the target currency" do
      bank.add_rate("USD", "EUR", 0.9)
      receipt = bank.exchange_batch([Money.new(100, "USD")], "EUR")

      expect(receipt).to be_a(Money::Bank::BatchExchangeReceipt)
      expect(receipt.to_currency).to eq(Money::Currency.wrap("EUR"))
      expect(receipt).to be_complete
    end

    it "accepts a currency object and a rounding mode" do
      bank.add_rate("USD", "EUR", 0.9)
      receipt = bank.exchange_batch(
        [Money.new(100, "USD")],
        Money::Currency.wrap("EUR"),
        rounding_mode: BigDecimal::ROUND_HALF_UP,
      )

      expect(receipt.total).to eq(Money.new(90, "EUR"))
      expect(receipt.rounding_mode).to eq(BigDecimal::ROUND_HALF_UP)
    end

    it "keeps the original amount, adopted rate, exact value and adjustment on each line" do
      bank.add_rate("USD", "EUR", 0.4)
      source = Money.new(1, "USD")
      line = bank.exchange_batch([source], "EUR").lines.first

      expect(line.index).to eq(0)
      expect(line.source).to eq(source)
      expect(line.rate).to eq(0.4)
      expect(line.exact).to eq(BigDecimal("0.4"))
      expect(line.amount).to eq(Money.new(0, "EUR"))
      expect(line.adjustment).to eq(BigDecimal("-0.4"))
    end

    it "passes same-currency lines through with a rate of 1" do
      receipt = bank.exchange_batch([Money.new(5, "EUR")], "EUR")
      line = receipt.lines.first

      expect(line.rate).to eq(1)
      expect(line.amount).to eq(Money.new(5, "EUR"))
      expect(line.adjustment).to eq(0)
    end

    context "with three lines whose exact results share one rounded unit" do
      subject(:receipt) do
        bank.add_rate("USD", "EUR", 0.4)
        bank.exchange_batch(
          [Money.new(1, "USD"), Money.new(1, "USD"), Money.new(1, "USD")],
          "EUR",
          rounding_mode: BigDecimal::ROUND_HALF_UP,
        )
      end

      it "rounds the exact total of 1.2 down to 1" do
        expect(receipt.exact_total).to eq(BigDecimal("1.2"))
        expect(receipt.total).to eq(Money.new(1, "EUR"))
      end

      it "shares the single unit across the lines with a stable rule" do
        expect(receipt.lines.map(&:amount)).to eq(
          [Money.new(1, "EUR"), Money.new(0, "EUR"), Money.new(0, "EUR")],
        )
        expect(receipt.lines.map(&:adjustment)).to eq(
          [BigDecimal("0.6"), BigDecimal("-0.4"), BigDecimal("-0.4")],
        )
      end

      it "makes the line amounts add up to the total" do
        expect(receipt.lines.sum { |line| line.amount.fractional })
          .to eq(receipt.total.fractional)
      end
    end

    context "with mixed source currencies, a discount rate and non-positive lines" do
      subject(:receipt) do
        bank.add_rate("USD", "EUR", 0.4)
        bank.add_rate("GBP", "EUR", 0.5)
        bank.exchange_batch(
          [
            Money.new(1, "USD"),
            Money.new(3, "GBP"),
            Money.new(1, "USD"),
            Money.new(0, "USD"),
            Money.new(-2, "USD"),
          ],
          "EUR",
          rounding_mode: BigDecimal::ROUND_HALF_UP,
        )
      end

      it "converts every line with the rate adopted for its pair" do
        expect(receipt.lines.map(&:rate)).to eq([0.4, 0.5, 0.4, 0.4, 0.4])
        expect(receipt.lines.map(&:exact)).to eq(
          [BigDecimal("0.4"), BigDecimal("1.5"), BigDecimal("0.4"), BigDecimal("0"), BigDecimal("-0.8")],
        )
      end

      it "locates the line the adjustment falls on" do
        adjusted = receipt.lines.reject do |line|
          line.adjustment == line.exact.round(0, receipt.rounding_mode) - line.exact
        end

        expect(receipt.total).to eq(Money.new(2, "EUR"))
        expect(adjusted.map(&:index)).to eq([0])
        expect(adjusted.first.adjustment).to eq(BigDecimal("0.6"))
      end

      it "does not treat zero or negative amounts as received payments" do
        expect(receipt.lines.map(&:received?)).to eq([true, true, false, false, false])
        expect(receipt.received_total).to eq(Money.new(3, "EUR"))
      end
    end

    context "with a rate provider that changes rates after the first lookup" do
      let(:store) do
        Class.new do
          def initialize
            @calls = Hash.new(0)
          end

          def add_rate(*); end

          def get_rate(from, to)
            @calls[[from, to]] += 1
            @calls[[from, to]] == 1 ? 0.4 : 0.9
          end
        end.new
      end

      subject(:bank) { described_class.new(store) }

      it "reuses the adopted rate for the same pair within one batch" do
        receipt = bank.exchange_batch(
          [Money.new(1, "USD"), Money.new(2, "USD")],
          "EUR",
        )

        expect(receipt.lines.map(&:rate)).to eq([0.4, 0.4])
        expect(receipt.lines.map(&:exact)).to eq([BigDecimal("0.4"), BigDecimal("0.8")])
      end

      it "adopts the new rate on the next batch" do
        bank.exchange_batch([Money.new(1, "USD")], "EUR")
        receipt = bank.exchange_batch([Money.new(1, "USD")], "EUR")

        expect(receipt.lines.map(&:rate)).to eq([0.9])
      end
    end

    context "with a missing rate" do
      subject(:receipt) do
        bank.add_rate("USD", "EUR", 0.4)
        bank.exchange_batch(
          [Money.new(1, "USD"), Money.new(5, "JPY"), Money.new(2, "USD")],
          "EUR",
        )
      end

      it "does not raise and reports the failing source line" do
        expect(receipt).not_to be_complete
        expect(receipt.failures.size).to eq(1)
        expect(receipt.failures.first.index).to eq(1)
        expect(receipt.failures.first.source).to eq(Money.new(5, "JPY"))
        expect(receipt.failures.first.currency).to eq(Money::Currency.wrap("JPY"))
      end

      it "keeps the target currency and does not fabricate a total" do
        expect(receipt.to_currency).to eq(Money::Currency.wrap("EUR"))
        expect(receipt.total).to be_nil
        expect(receipt.exact_total).to be_nil
        expect(receipt.received_total).to be_nil
      end

      it "still exposes the converted lines with their input positions" do
        expect(receipt.lines.map(&:index)).to eq([0, 2])
      end
    end

    context "with currencies of different exponents and an explicit rounding mode" do
      subject(:receipt) do
        bank.add_rate("JPY", "USD", 0.0071)
        bank.add_rate("BHD", "USD", 0.5)
        bank.exchange_batch(
          [Money.new(150, "JPY"), Money.new(5, "BHD")],
          "USD",
          rounding_mode: rounding_mode,
        )
      end

      context "rounding down" do
        let(:rounding_mode) { BigDecimal::ROUND_DOWN }

        it "rounds lines and total down" do
          expect(receipt.lines.map(&:exact)).to eq([BigDecimal("106.5"), BigDecimal("0.25")])
          expect(receipt.lines.map(&:amount)).to eq([Money.new(106, "USD"), Money.new(0, "USD")])
          expect(receipt.total).to eq(Money.new(106, "USD"))
        end
      end

      context "rounding half even" do
        let(:rounding_mode) { BigDecimal::ROUND_HALF_EVEN }

        it "distributes the remaining unit to the largest remainder" do
          expect(receipt.lines.map(&:amount)).to eq([Money.new(107, "USD"), Money.new(0, "USD")])
          expect(receipt.total).to eq(Money.new(107, "USD"))
          expect(receipt.lines.sum { |line| line.amount.fractional })
            .to eq(receipt.total.fractional)
        end
      end

      context "with a callable rounding rule" do
        let(:rounding_mode) { ->(value) { value.ceil } }

        it "uses the callable for lines and total" do
          expect(receipt.lines.map(&:amount)).to eq([Money.new(107, "USD"), Money.new(0, "USD")])
          expect(receipt.total).to eq(Money.new(107, "USD"))
        end
      end
    end

    it "ignores the bank rounding method when a batch rounding rule is given" do
      rounding_bank = described_class.new { |value| value.ceil }
      rounding_bank.add_rate("USD", "EUR", 0.4)

      receipt = rounding_bank.exchange_batch(
        [Money.new(1, "USD")],
        "EUR",
        rounding_mode: BigDecimal::ROUND_DOWN,
      )
      expect(receipt.lines.first.amount).to eq(Money.new(0, "EUR"))

      expect(rounding_bank.exchange_with(Money.new(1, "USD"), "EUR")).to eq(Money.new(1, "EUR"))
    end
  end
end

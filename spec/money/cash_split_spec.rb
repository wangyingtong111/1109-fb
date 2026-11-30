# frozen_string_literal: true

RSpec.describe Money::CashSplit do
  describe "receipt-level cash settlement" do
    subject(:receipt) { Money.new(9, "CHF").cash_split(3, denominations: 5) }

    it "keeps the booked split separate from the cash payments" do
      expect(receipt.lines.map { |line| line.book.cents }).to eq([3, 3, 3])
      expect(receipt.lines.map { |line| line.paid.cents }).to eq([5, 5, 0])
      expect(receipt.lines.map { |line| line.difference.cents }).to eq([2, 2, -3])
    end

    it "exposes reconcilable receipt totals" do
      expect(receipt.book_total).to eq(Money.new(9, "CHF"))
      expect(receipt.cash_total).to eq(Money.new(10, "CHF"))
      expect(receipt.difference_total).to eq(Money.new(1, "CHF"))
      expect(receipt.totals[:difference].cents).to eq(1)
      expect(receipt).to be_reconciled
    end

    it "uses only payable cash denominations" do
      expect(receipt.lines.map { |line| line.paid.cents }).to all(satisfy { |cents| (cents % 5).zero? })
      expect(receipt.lines.sum { |line| line.paid.cents }).to eq(receipt.cash_total.cents)
    end

    it "keeps tied remainder assignments deterministic in line order" do
      tied = Money.new(9, "CHF").cash_split([1, 1, 1], denominations: [5])

      expect(tied.lines.map { |line| line.paid.cents }).to eq([5, 5, 0])
    end

    it "settles a tiny total with a single legal cash denomination" do
      tiny = Money.new(3, "CHF").cash_split(3, denominations: 5)

      expect(tiny.lines.map { |line| line.book.cents }).to eq([1, 1, 1])
      expect(tiny.lines.map { |line| line.paid.cents }).to eq([5, 0, 0])
      expect(tiny.cash_total).to eq(Money.new(5, "CHF"))
      expect(tiny).to be_reconciled
    end

    it "supports an explicit upward rounding rule" do
      tiny = Money.new(2, "CHF").cash_split(2, denominations: 5, rounding: :up)

      expect(tiny.cash_total).to eq(Money.new(5, "CHF"))
      expect(tiny.lines.map { |line| line.paid.cents }).to eq([5, 0])
    end
  end

  describe "refunds" do
    subject(:receipt) { Money.new(9, "CHF").cash_split(3, denominations: 5) }

    it "mirrors cash and differences while preserving line identities" do
      refund = receipt.refund

      expect(refund.lines.map(&:id)).to eq(receipt.lines.map(&:id))
      expect(refund.lines.map { |line| line.book.cents }).to eq([-3, -3, -3])
      expect(refund.lines.map { |line| line.paid.cents }).to eq([-5, -5, 0])
      expect(refund.lines.map { |line| line.difference.cents }).to eq([-2, -2, 3])
      expect(refund.difference_total).to eq(Money.new(-1, "CHF"))
      expect(refund).to be_reconciled
    end
  end

  describe "isolation from booked and ordinary split values" do
    it "does not change the source Money or a book-only quote" do
      source = Money.new(9, "CHF")
      book_quote = source.allocate(3)
      cash_receipt = source.cash_split(3, denominations: 5)

      expect(source.cents).to eq(9)
      expect(book_quote.map(&:cents)).to eq([3, 3, 3])
      expect(cash_receipt.book_total).to eq(source)
      expect(cash_receipt.lines.map { |line| line.book.cents }).to eq([3, 3, 3])
      expect(cash_receipt.cash_total).not_to eq(source)
    end
  end

  describe "incompatible denominations" do
    it "reports denominations from another currency" do
      expect do
        Money.new(9, "CHF").cash_split(3, denominations: Money.new(5, "EUR"))
      end.to raise_error(Money::CashSplit::IncompatibleDenomination, /EUR.*CHF/)
    end

    it "reports denominations that are not valid for the currency" do
      expect do
        Money.new(9, "CHF").cash_split(3, denominations: 1)
      end.to raise_error(Money::CashSplit::IncompatibleDenomination, /smallest denomination/)
    end

    it "reports an empty denomination list" do
      expect do
        Money.new(9, "CHF").cash_split(3, denominations: [])
      end.to raise_error(Money::CashSplit::IncompatibleDenomination, /empty/)
    end
  end
end

# frozen_string_literal: true

RSpec.describe Money::Identity do
  let(:zero_usd) { Money.new(0, "USD") }
  let(:zero_eur) { Money.new(0, "EUR") }
  let(:five_usd) { Money.new(5_00, "USD") }
  let(:five_eur) { Money.new(5_00, "EUR") }

  describe "::STRICT_CURRENCY" do
    it "keeps zero amounts of different currencies apart" do
      expect(zero_usd.identity_key(described_class::STRICT_CURRENCY))
        .not_to eql(zero_eur.identity_key(described_class::STRICT_CURRENCY))
    end

    it "is also selected by the :strict_currency name" do
      expect(zero_usd.identity_key(:strict_currency))
        .to eql(zero_usd.identity_key(described_class::STRICT_CURRENCY))
    end

    it "splits the two zero amounts into two groups" do
      groups = [zero_usd, zero_eur].group_by do |money|
        money.identity_key(:strict_currency)
      end

      expect(groups.size).to eq 2
      expect(groups.values).to contain_exactly([zero_usd], [zero_eur])
    end

    it "keeps same-currency amounts with different values apart" do
      expect(zero_usd.identity_key(:strict_currency))
        .not_to eql(five_usd.identity_key(:strict_currency))
      expect(five_usd.identity_key(:strict_currency))
        .not_to eql(five_eur.identity_key(:strict_currency))
    end
  end

  describe "::LAX_ZERO" do
    it "treats zero amounts of different currencies as the same identity" do
      expect(zero_usd.identity_key(described_class::LAX_ZERO))
        .to eql(zero_eur.identity_key(described_class::LAX_ZERO))
    end

    it "is also selected by the :lax_zero name" do
      expect(zero_usd.identity_key(:lax_zero))
        .to eql(zero_usd.identity_key(described_class::LAX_ZERO))
    end

    it "merges the two zero amounts into one group" do
      groups = [zero_usd, zero_eur].group_by do |money|
        money.identity_key(:lax_zero)
      end

      expect(groups.size).to eq 1
      expect(groups.values).to eq [[zero_usd, zero_eur]]
    end

    it "keeps non-zero amounts currency aware" do
      expect(five_usd.identity_key(:lax_zero))
        .not_to eql(five_eur.identity_key(:lax_zero))
      expect(zero_usd.identity_key(:lax_zero))
        .not_to eql(five_usd.identity_key(:lax_zero))
    end

    it "uses a currency-free component for zero amounts" do
      expect(zero_usd.identity_key(:lax_zero).currency).to be_nil
      expect(five_usd.identity_key(:lax_zero).currency)
        .to eq Money::Currency.new("USD")
    end
  end

  describe Money::Identity::Key do
    it "keeps eql? and hash consistent across integer and BigDecimal zero" do
      lax_zero = zero_usd.identity_key(:lax_zero)
      strict_zero = zero_eur.identity_key(:strict_currency)

      expect(lax_zero.amount).to eq 0
      expect(lax_zero.hash).to eq(zero_eur.identity_key(:lax_zero).hash)
      expect(strict_zero.hash).not_to eq lax_zero.hash
    end

    it "works as a Hash lookup key" do
      lookup = { zero_usd.identity_key(:lax_zero) => "shared" }

      expect(lookup[zero_eur.identity_key(:lax_zero)]).to eq "shared"
      expect(lookup[zero_eur.identity_key(:strict_currency)]).to be_nil
    end

    it "works for deduplication with a Set" do
      unique = [zero_usd, zero_eur].map { |money| money.identity_key(:lax_zero) }.to_set

      expect(unique.size).to eq 1
    end

    it "is frozen and immutable" do
      key = zero_usd.identity_key(:strict_currency)

      expect(key).to be_frozen
      expect { key.instance_variable_set(:@amount, 1) }.to raise_error(FrozenError)
    end

    it "is not eql? to values of other classes" do
      expect(zero_usd.identity_key(:strict_currency)).not_to eql(Object.new)
      expect(zero_usd.identity_key(:strict_currency)).not_to eql(nil)
    end
  end

  describe "aggregation stability" do
    it "does not change already built keys when the strategy switches" do
      Money.with_amount_identity(:lax_zero) do
        lax_groups = [zero_usd, zero_eur].group_by(&:identity_key)

        Money.with_amount_identity(:strict_currency) do
          strict_groups = [zero_usd, zero_eur].group_by(&:identity_key)

          expect(lax_groups.size).to eq 1
          expect(strict_groups.size).to eq 2
          expect(lax_groups.keys.first)
            .to eql(zero_eur.identity_key(:lax_zero))
          expect(lax_groups)
            .to include(zero_eur.identity_key(:lax_zero) => [zero_usd, zero_eur])
        end

        expect(lax_groups.size).to eq 1
      end
    end

    it "ignores the global strict_eql_compare switch" do
      key = zero_usd.identity_key(:lax_zero)

      Money.strict_eql_compare = true
      begin
        expect(key).to eql(zero_eur.identity_key(:lax_zero))
        expect(key.hash).to eq(zero_eur.identity_key(:lax_zero).hash)
      ensure
        Money.setup_defaults
      end
    end

    it "restores the previous binding after the block" do
      Money.with_amount_identity(:lax_zero) do
        Money.with_amount_identity(:strict_currency) do
          expect(described_class.current).to eq described_class::STRICT_CURRENCY
        end

        expect(described_class.current).to eq described_class::LAX_ZERO
      end

      expect(described_class.current).to be_nil
      expect(zero_usd.identity_key)
        .to eql(zero_usd.identity_key(:strict_currency))
    end
  end

  describe ".strategy" do
    it "rejects unknown strategy names" do
      expect { described_class.strategy(:unknown) }
        .to raise_error(ArgumentError, /unknown amount identity strategy/)
    end

    it "accepts custom strategy objects" do
      custom = Module.new do
        def self.identity_key_for(money)
          Money::Identity::Key.new(money.fractional.abs, nil)
        end
      end

      expect(Money.new(-5_00, "USD").identity_key(custom))
        .to eql(Money.new(5_00, "EUR").identity_key(custom))
    end
  end

  describe "ordinary Money behavior" do
    it "leaves eql?, == and hash untouched" do
      Money.strict_eql_compare = false
      begin
        expect(zero_usd.eql?(zero_eur)).to be true
        expect(zero_usd.hash).not_to eq zero_eur.hash
        expect(zero_usd).to eq zero_eur
        expect(five_usd).not_to eq five_eur
      ensure
        Money.setup_defaults
      end

      expect(zero_usd.eql?(zero_eur)).to be true
      expect(Money.new(5_00, "USD").eql?(Money.new(6_00, "USD"))).to be false
    end

    it "keeps <=> working for same-currency comparisons" do
      expect(Money.new(5_00, "USD") <=> Money.new(6_00, "USD")).to eq(-1)
      expect(Money.new(5_00, "USD") <=> Money.new(5_00, "USD")).to eq 0
      expect(zero_usd <=> zero_eur).to eq 0
    end
  end
end

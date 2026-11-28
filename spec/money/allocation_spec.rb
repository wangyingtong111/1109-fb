# frozen_string_literal: true

RSpec.describe Money::Allocation do
  context "when given number as argument" do
    it "raises an error when invalid argument is given" do
      expect { described_class.generate(100, 0) }.to raise_error(ArgumentError)
      expect { described_class.generate(100, -1) }.to raise_error(ArgumentError)
    end

    context "with whole amounts" do
      it "returns the amount when 1 is given" do
        expect(described_class.generate(100, 1)).to eq([100])
      end

      it "splits the amount into equal parts" do
        expect(described_class.generate(100, 2)).to eq([50, 50])
        expect(described_class.generate(100, 4)).to eq([25, 25, 25, 25])
        expect(described_class.generate(100, 5)).to eq([20, 20, 20, 20, 20])
      end

      it "does not lose pennies" do
        expect(described_class.generate(5, 2)).to eq([3, 2])
        expect(described_class.generate(2, 3)).to eq([1, 1, 0])
        expect(described_class.generate(100, 3)).to eq([34, 33, 33])
        expect(described_class.generate(100, 6)).to eq([17, 17, 17, 17, 16, 16])
      end
    end

    context "with fractional amounts" do
      it "returns the amount when 1 is given" do
        expect(described_class.generate(BigDecimal(100), 1, false)).to eq([BigDecimal(100)])
      end

      it "splits the amount into equal parts" do
        expect(described_class.generate(BigDecimal(100), 2, false)).to eq([50, 50])
        expect(described_class.generate(BigDecimal(100), 4, false)).to eq([25, 25, 25, 25])
        expect(described_class.generate(BigDecimal(100), 5, false)).to eq([20, 20, 20, 20, 20])
      end

      it "splits the amount into equal fractions" do
        expect(described_class.generate(BigDecimal(5), 2, false)).to eq([2.5, 2.5])
        expect(described_class.generate(BigDecimal(5), 4, false)).to eq([1.25, 1.25, 1.25, 1.25])
      end

      it "converts a rational with Money.conversion_precision instead of through a float" do
        expect(described_class.generate(Rational(2, 3), 1, false)).to eq([BigDecimal("0.6666666666666667")])
        expect(described_class.generate(Rational(10**400, 1), 1, false)).to eq([BigDecimal("1e400")])
        expect(described_class.generate(Rational(1, 10**400), 1, false)).to eq([BigDecimal("1e-400")])
      end

      it "handles splits into repeating decimals" do
        amount = BigDecimal(100)
        parts = described_class.generate(amount, 3, false)

        # Rounding due to inconsistent BigDecimal size in ruby compared to jruby. In reality the
        # first 2 elements will look like the last one with a '5' at the end, compensating for a
        # missing fraction
        expect(parts.map { |x| x.round(10) }).to eq(
          [
            BigDecimal("33.3333333333"),
            BigDecimal("33.3333333333"),
            BigDecimal("33.3333333333"),
          ],
        )
        expect(parts.sum).to eq(amount)
      end
    end
  end

  context "when given array as argument" do
    it "raises an error when invalid argument is given" do
      expect { described_class.generate(100, []) }.to raise_error(ArgumentError)
    end

    context "with whole amounts" do
      it "returns the amount when array contains only one element" do
        expect(described_class.generate(100, [1])).to eq([100])
        expect(described_class.generate(100, [5])).to eq([100])
      end

      it "splits the amount into whole parts respecting the order" do
        expect(described_class.generate(100, [1, 1])).to eq([50, 50])
        expect(described_class.generate(100, [1, 1, 2])).to eq([25, 25, 50])
        expect(described_class.generate(100, [7, 3])).to eq([70, 30])
      end

      it "accepts floats as arguments" do
        expect(described_class.generate(100, [1.0, 1.0])).to eq([50, 50])
        expect(described_class.generate(100, [0.1, 0.1, 0.2])).to eq([25, 25, 50])
        expect(described_class.generate(100, [0.07, 0.03])).to eq([70, 30])
        expect(described_class.generate(10, [0.1, 0.2, 0.1])).to eq([3, 5, 2])
      end

      it "does not lose pennies" do
        expect(described_class.generate(10, [1, 1, 2])).to eq([3, 2, 5])
        expect(described_class.generate(100, [1, 1, 1])).to eq([34, 33, 33])
      end

      it "handles zero arguments" do
        expect(described_class.generate(100, [1, 1, 0])).to eq([50, 50, 0])
        expect(described_class.generate(100, [0, 1, 1])).to eq([0, 50, 50])
      end
    end

    context "with fractional amounts" do
      it "returns the amount when array contains only one element" do
        expect(described_class.generate(BigDecimal(100), [1], false)).to eq([100])
        expect(described_class.generate(BigDecimal(100), [5], false)).to eq([100])
      end

      it "splits the amount into whole parts respecting the order" do
        expect(described_class.generate(BigDecimal(100), [1, 1], false)).to eq([50, 50])
        expect(described_class.generate(BigDecimal(100), [1, 1, 2], false)).to eq([25, 25, 50])
        expect(described_class.generate(BigDecimal(100), [7, 3], false)).to eq([70, 30])
      end

      it "splits the amount proportionally to the given parts" do
        expect(described_class.generate(BigDecimal(10), [1, 1, 2], false)).to eq([2.5, 2.5, 5])
        expect(described_class.generate(BigDecimal(7), [1, 1], false)).to eq([3.5, 3.5])
      end

      it "keeps the class of the splits the same as given amount" do
        # Note that whole_amount is false but result is whole values
        expect(described_class.generate(10, [1, 1, 2], false)).to eq([3, 2, 5])
      end

      it "handles splits into repeating decimals" do
        amount = BigDecimal(100)
        parts = described_class.generate(amount, [1, 1, 1], false)

        # Rounding due to inconsistent BigDecimal size in ruby compared to jruby. In reality the
        # first 2 elements will look like the last one with a '5' at the end, compensating for a
        # missing fraction
        expect(parts.map { |x| x.round(10) }).to eq(
          [
            BigDecimal("33.3333333333"),
            BigDecimal("33.3333333333"),
            BigDecimal("33.3333333333"),
          ],
        )
        expect(parts.sum).to eq(amount)
      end
    end
  end

  context "with per-part bounds" do
    it "keeps the original algorithm when no bounds are supplied" do
      expect(described_class.generate(13, [2, 1])).to eq([9, 4])
      expect(described_class.generate(100, 2)).to eq([50, 50])
    end

    context "with maximums" do
      it "spills the excess over a capped part into the parts with capacity" do
        expect(described_class.generate(13, [2, 1], bounds: [6, nil])).to eq([6, 7])
        expect(described_class.generate(13, [2, 1], bounds: [{ max: 6 }, nil])).to eq([6, 7])
      end

      it "cascades the excess through several capped parts" do
        expect(described_class.generate(10, [1, 1, 1], bounds: [2, 2, nil])).to eq([2, 2, 6])
      end

      it "fills every part to capacity when the total cap equals the amount" do
        expect(described_class.generate(12, [2, 1], bounds: [6, 6])).to eq([6, 6])
      end

      it "leaves the proportional result untouched when the cap does not bind" do
        expect(described_class.generate(10, [1, 1], bounds: [100, 100])).to eq([5, 5])
      end

      it "raises without returning a partial allocation when capacity is insufficient" do
        expect { described_class.generate(13, [2, 1], bounds: [6, 6]) }
          .to raise_error(RuntimeError, "insufficient capacity for allocation")
      end
    end

    context "with minimums" do
      it "does not alter a part already above its minimum" do
        expect(described_class.generate(13, [2, 1], bounds: [nil, { min: 3 }])).to eq([9, 4])
      end

      it "tops up a part below its minimum by drawing from the others" do
        expect(described_class.generate(10, [3, 1], bounds: [nil, { min: 5 }])).to eq([5, 5])
        expect(described_class.generate(10, [1, 1], bounds: [{ min: 8 }, nil])).to eq([8, 2])
      end

      it "raises when the minimums together exceed the amount" do
        expect { described_class.generate(5, [1, 1], bounds: [{ min: 6 }, nil]) }
          .to raise_error(RuntimeError, "minimum allocation exceeds amount")
      end

      it "raises when a minimum is greater than its own maximum" do
        expect { described_class.generate(10, [1, 1], bounds: [{ min: 5, max: 3 }, nil]) }
          .to raise_error(RuntimeError, "minimum allocation exceeds maximum")
      end
    end

    context "with mixed minimums and maximums" do
      it "honours both the floor and the ceiling" do
        expect(described_class.generate(13, [2, 1], bounds: [6, { min: 3 }])).to eq([6, 7])
      end

      it "always allocates the full amount and respects every bound" do
        bounds = [{ min: 10 }, { max: 5 }, nil]
        result = described_class.generate(50, [3, 2, 5], bounds: bounds)

        expect(result.sum).to eq(50)
        expect(result[0]).to be >= 10
        expect(result[1]).to be <= 5
      end
    end

    context "with zero-weight parts" do
      it "still pays a zero-weight part its minimum" do
        expect(described_class.generate(10, [1, 0], bounds: [nil, { min: 2 }])).to eq([8, 2])
      end

      it "gives nothing to a zero-weight part capped at zero" do
        expect(described_class.generate(10, [1, 0], bounds: [nil, 0])).to eq([10, 0])
      end
    end

    context "with fractional amounts" do
      it "keeps the total and respects the cap" do
        result = described_class.generate(BigDecimal("13"), [2, 1], false, bounds: [6, nil])

        expect(result).to eq([BigDecimal("6"), BigDecimal("7")])
        expect(result.sum).to eq(BigDecimal("13"))
      end

      it "honours a rounded precision cap" do
        result = described_class.generate(10, [1, 1], 2, bounds: [4, nil])

        expect(result.sum).to eq(10)
        expect(result.first).to be <= 4
      end
    end

    it "rejects bounds for a numeric number of parts" do
      expect { described_class.generate(10, 2, bounds: [3, nil]) }
        .to raise_error(ArgumentError, "bounds require an array of parts")
    end

    it "rejects negative amounts rather than producing a partial result" do
      expect { described_class.generate(-10, [1, 1], bounds: [6, nil]) }
        .to raise_error(RuntimeError, "negative amounts cannot be bounded")
    end
  end

  context "with an allocation seen in the wild" do
    it "allocates the full amount" do
      amount = 700273
      allocations = [
        1.1818583143661,
        1.1818583143661,
        1.1818583143661,
        1.1818583143661,
        1.1818583143661,
        1.1818583143661,
        1.1818583143661,
        1.170126087450276,
        1.0,
        1.0,
        1.0,
        1.0,
      ]

      result = described_class.generate(amount, allocations)
      expect(result.sum).to eq(amount)
      expect(result).to eq(
        [
          61566,
          61565,
          61565,
          61565,
          61565,
          61565,
          61565,
          60953,
          52091,
          52091,
          52091,
          52091,
        ],
      )
    end

    it "allocates the full -amount" do
      amount = -700273
      allocations = [
        1.1818583143661,
        1.1818583143661,
        1.1818583143661,
        1.1818583143661,
        1.1818583143661,
        1.1818583143661,
        1.1818583143661,
        1.170126087450276,
        1.0,
        1.0,
        1.0,
        1.0,
      ]

      result = described_class.generate(amount, allocations)
      expect(result.sum).to eq(amount)
      expect(result).to eq(
        [
          -61566,
          -61565,
          -61565,
          -61565,
          -61565,
          -61565,
          -61565,
          -60953,
          -52091,
          -52091,
          -52091,
          -52091,
        ],
      )
    end

    context "when specified precision" do
      let(:amount) { 246.4 }
      let(:allocations) do
        [
          81.29, 81.29, 81.29, 81.29,
          234.8, 234.8, 234.8, 234.8,
          90.36, 90.36, 90.36, 90.36,
          90.36, 90.36, 90.36, 90.36,
          90.36, 90.36, 90.36, 90.36,
          90.36, 90.36, 90.36, 90.36,
          90.36, 90.36, 90.36, 90.36,
          90.36,
        ]
      end

      it "allocates with required precision" do
        result = described_class.generate(amount, allocations, 16)
        expect(result.sum).to eq(amount)

        expected = %w[
          6.3347130857200688 6.3347130857200689 6.3347130857200688 6.3347130857200688
          18.2973383260803562 18.2973383260803563 18.2973383260803563 18.2973383260803563
          7.0415140167999191 7.041514016799919 7.0415140167999191 7.041514016799919
          7.0415140167999191 7.041514016799919 7.0415140167999191 7.041514016799919
          7.0415140167999191 7.041514016799919 7.0415140167999191 7.041514016799919
          7.041514016799919  7.041514016799919 7.041514016799919  7.041514016799919
          7.041514016799919  7.041514016799919 7.041514016799919  7.041514016799919
          7.041514016799919
        ].map { |element| BigDecimal(element) }

        expect(result).to eq(expected)
      end
    end
  end
end

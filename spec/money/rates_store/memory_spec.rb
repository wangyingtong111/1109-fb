# frozen_string_literal: true

RSpec.describe Money::RatesStore::Memory do
  subject(:store) { described_class.new }

  describe "#add_rate and #get_rate" do
    it "stores rate in memory" do
      expect(store.add_rate("USD", "CAD", 0.9)).to be 0.9
      expect(store.get_rate("USD", "CAD")).to be 0.9
    end
  end

  describe "effective intervals" do
    let(:april_first) { Time.utc(2026, 4, 1) }
    let(:april_eighth) { Time.utc(2026, 4, 8) }

    before do
      store.add_rate("USD", "EUR", 0.8, effective_from: april_first)
      store.add_rate("USD", "EUR", 0.9, effective_from: april_eighth)
    end

    it "uses half-open intervals at exact boundaries" do
      expect(store.get_rate_at("USD", "EUR", april_first)).to eq 0.8
      expect(store.get_rate_at("USD", "EUR", april_eighth)).to eq 0.9
      expect(store.get_rate_at("USD", "EUR", Time.new(2026, 4, 8, 8, 0, 0, "+08:00"))).to eq 0.9
    end

    it "returns nothing before the first interval" do
      expect(store.get_rate_at("USD", "EUR", april_first - 1)).to be_nil
      expect(store.get_rate("USD", "EUR")).to eq 0.9
    end

    it "splits an existing interval when backfilling a revision" do
      store.add_rate(
        "USD", "EUR", 0.85,
        effective_from: april_first + (3 * 24 * 60 * 60),
        effective_to: april_first + (5 * 24 * 60 * 60),
      )

      expect(store.get_rate_at("USD", "EUR", april_first + (3 * 24 * 60 * 60))).to eq 0.85
      expect(store.get_rate_at("USD", "EUR", april_first + (5 * 24 * 60 * 60))).to eq 0.8
      expect(store.get_rate("USD", "EUR")).to eq 0.9
    end

    it "rejects a genuinely overlapping interval without changing stored rates" do
      existing_versions = store.each_rate_version("USD", "EUR").map(&:to_h)

      expect do
        store.add_rate(
          "USD", "EUR", 0.7,
          effective_from: april_eighth - 1,
          effective_to: april_eighth + 1,
        )
      end.to raise_error(
        Money::RatesStore::RateOverlapError,
        /USD -> EUR.*2026-04-07.*2026-04-08/m,
      )

      expect(store.each_rate_version("USD", "EUR").map(&:to_h)).to eq existing_versions
      expect(store.get_rate("USD", "EUR")).to eq 0.9
    end

    it "keeps legacy rates available as current rates" do
      store.add_rate("USD", "CAD", 1.25)

      expect(store.get_rate("USD", "CAD")).to eq 1.25
      expect(store.get_rate_at("USD", "CAD", april_first)).to be_nil
    end

    it "retains versions when marshaled" do
      loaded = Marshal.load(Marshal.dump(store))

      expect(loaded.get_rate_at("USD", "EUR", april_first)).to eq 0.8
      expect(loaded.get_rate_at("USD", "EUR", april_eighth)).to eq 0.9
      expect(loaded.get_rate("USD", "EUR")).to eq 0.9
    end
  end

  describe "add_rate" do
    let(:guard) { store.instance_variable_get(:@guard) }

    before do
      allow(guard).to receive(:synchronize)
    end

    it "uses a mutex by default" do
      store.add_rate("USD", "EUR", 1.25)

      expect(guard).to have_received(:synchronize)
    end
  end

  describe "#each_rate" do
    before do
      store.add_rate("USD", "CAD", 0.9)
      store.add_rate("CAD", "USD", 1.1)
    end

    it "iterates over rates" do
      expect { |b| store.each_rate(&b) }.to yield_successive_args(["USD", "CAD", 0.9], ["CAD", "USD", 1.1])
    end

    it "is an Enumeator" do
      expect(store.each_rate).to be_a(Enumerator)
      result = store.each_rate.with_object({}) { |(from, to, rate), m| m[[from, to].join] = rate }
      expect(result).to match({ "USDCAD" => 0.9, "CADUSD" => 1.1 })
    end
  end

  describe "#transaction" do
    let(:guard) { store.instance_variable_get(:@guard) }

    before do
      allow(guard).to receive(:synchronize)
    end

    it "uses mutex" do
      store.transaction { 1 + 1 }

      expect(guard).to have_received(:synchronize)
    end

    it "wraps block in mutex transaction only once" do
      expect do
        store.transaction do
          store.add_rate("USD", "CAD", 1)
        end
      end.not_to raise_error
    end
  end

  describe "#marshal_dump" do
    subject(:store) { described_class.new(optional: true) }

    it "can reload" do
      bank = Money::Bank::VariableExchange.new(store)
      bank = Marshal.load(Marshal.dump(bank))
      expect(bank.store.instance_variable_get(:@options)).to eq store.instance_variable_get(:@options)
      expect(bank.store.instance_variable_get(:@index)).to eq store.instance_variable_get(:@index)
    end
  end
end

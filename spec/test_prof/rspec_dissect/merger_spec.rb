# frozen_string_literal: true

require "test_prof/rspec_dissect/merger"

describe TestProf::RSpecDissect::Merger do
  subject(:merger) { described_class.new }

  def group(desc:, loc:, setup:, total: setup, count: 1, **extra)
    {
      desc: desc,
      loc: loc,
      total: total.to_f,
      count: count,
      total_setup: setup.to_f,
      total_lazy_let: 0.0,
      total_before_let: 0.0,
      top_lets: []
    }.merge(extra)
  end

  def report(*groups, round: "run-1")
    {round: round, groups: groups}
  end

  describe "#add_report" do
    it "merges the same stable group across shards and ranks by total setup" do
      shard_one = report(
        group(desc: "A", loc: "./a_spec.rb:1", setup: 10.0),
        group(desc: "C", loc: "./c_spec.rb:1", setup: 9.0)
      )
      shard_two = report(
        group(desc: "B", loc: "./b_spec.rb:1", setup: 10.0),
        group(desc: "C", loc: "./c_spec.rb:1", setup: 9.0)
      )

      merger.add_report(shard_one, shard: "1")
      merger.add_report(shard_two, shard: "2")

      ranking = merger.results.map { |entry| entry[:desc] }

      expect(ranking).to eq(%w[C A B])
      expect(merger.results.first[:total_setup]).to eq(18.0)
    end

    it "records the shards that actually contributed to each group" do
      merger.add_report(
        report(group(desc: "C", loc: "./c_spec.rb:1", setup: 9.0)),
        shard: "1"
      )
      merger.add_report(
        report(group(desc: "C", loc: "./c_spec.rb:1", setup: 9.0)),
        shard: "2"
      )

      merged = merger.results.find { |entry| entry[:loc] == "./c_spec.rb:1" }

      expect(merged[:shards]).to match_array(%w[1 2])
    end

    it "does not double group time when a shard is delivered again" do
      shard_report = report(group(desc: "C", loc: "./c_spec.rb:1", setup: 9.0))

      merger.add_report(shard_report, shard: "1")
      redelivered = merger.add_report(
        report(group(desc: "C", loc: "./c_spec.rb:1", setup: 9.0)),
        shard: "1"
      )

      expect(redelivered).to be(false)
      expect(merger.results.first[:total_setup]).to eq(9.0)
      expect(merger.shards).to eq(%w[1])
    end

    it "keeps same-named groups from different files apart" do
      merger.add_report(
        report(group(desc: "Same", loc: "./one_spec.rb:1", setup: 5.0)),
        shard: "1"
      )
      merger.add_report(
        report(group(desc: "Same", loc: "./two_spec.rb:1", setup: 7.0)),
        shard: "2"
      )

      entries = merger.results

      expect(entries.map { |entry| entry[:loc] }).to match_array(
        %w[./one_spec.rb:1 ./two_spec.rb:1]
      )
      expect(entries.map { |entry| entry[:total_setup] }).to match_array([5.0, 7.0])
    end

    it "sums every numeric field and keeps the setup fields for printing" do
      merger.add_report(
        report(
          group(
            desc: "C", loc: "./c_spec.rb:1", setup: 9.0, total: 12.0, count: 2,
            total_lazy_let: 3.0, total_before_let: 2.0,
            top_lets: [{name: :user, duration: 3.0, size: 2}]
          )
        ),
        shard: "1"
      )
      merger.add_report(
        report(
          group(
            desc: "C", loc: "./c_spec.rb:1", setup: 9.0, total: 11.0, count: 3,
            total_lazy_let: 1.0, total_before_let: 4.0,
            top_lets: [{name: :user, duration: 1.5, size: 1}]
          )
        ),
        shard: "2"
      )

      merged = merger.results.first

      expect(merged[:total]).to eq(23.0)
      expect(merged[:count]).to eq(5)
      expect(merged[:total_setup]).to eq(18.0)
      expect(merged[:total_lazy_let]).to eq(4.0)
      expect(merged[:total_before_let]).to eq(6.0)
      expect(merged[:top_lets]).to eq(
        [{name: :user, duration: 4.5, size: 3}]
      )
    end

    it "infers the round from the first report" do
      merger.add_report(report(round: "run-7"), shard: "1")

      expect(merger.round).to eq("run-7")
    end

    it "refuses to mix reports from different rounds" do
      merger.add_report(report(round: "run-1"), shard: "1")

      expect do
        merger.add_report(report(round: "run-2"), shard: "2")
      end.to raise_error(described_class::RoundMismatch)
    end

    it "allows reports without a round inside a round-less merger" do
      expect do
        merger.add_report(report(round: nil), shard: "1")
        merger.add_report(report(round: nil), shard: "2")
      end.not_to raise_error

      expect(merger.shards).to match_array(%w[1 2])
    end
  end

  describe "#missing_shards" do
    before do
      merger.add_report(
        report(group(desc: "A", loc: "./a_spec.rb:1", setup: 10.0)),
        shard: "1"
      )
    end

    it "reports which expected shards have not delivered yet" do
      expect(merger.missing_shards(%w[1 2])).to eq(%w[2])
      expect(merger).not_to be_complete(%w[1 2])
    end

    it "treats the report as complete once every shard delivered" do
      merger.add_report(
        report(group(desc: "B", loc: "./b_spec.rb:1", setup: 10.0)),
        shard: "2"
      )

      expect(merger.missing_shards(%w[1 2])).to eq([])
      expect(merger).to be_complete(%w[1 2])
    end
  end

  describe "#results" do
    before do
      merger.add_report(
        report(
          group(desc: "A", loc: "./a_spec.rb:1", setup: 10.0),
          group(desc: "C", loc: "./c_spec.rb:1", setup: 9.0)
        ),
        shard: "1"
      )
      merger.add_report(
        report(
          group(desc: "B", loc: "./b_spec.rb:1", setup: 10.0),
          group(desc: "C", loc: "./c_spec.rb:1", setup: 9.0)
        ),
        shard: "2"
      )
    end

    it "returns every merged group when no limit is given" do
      expect(merger.results.size).to eq(3)
    end

    it "only uses the size limit for the final display" do
      expect(merger.results(top_count: 1).map { |entry| entry[:desc] }).to eq(%w[C])
      # Truncating the display does not remove any group from the merge.
      expect(merger.results.size).to eq(3)
    end
  end
end

# frozen_string_literal: true

require "test_prof/rspec_dissect"

describe TestProf::RSpecDissect::Collector do
  subject(:collector) { described_class.new(top_count: 1) }

  let(:group) do
    {
      desc: "User",
      loc: "./user_spec.rb:1",
      total: 2.0,
      count: 3,
      total_setup: 1.5,
      total_lazy_let: 0.5,
      total_before_let: 0.25,
      top_lets: []
    }
  end

  describe "#print_group_result" do
    it "makes the setup time bold when color is on" do
      allow(TestProf.config).to receive(:color?).and_return(true)

      expect(collector.print_group_result(group)).to include("\e[1m00:01.500\e[22m")
    end

    it "writes no escape sequences when color is off" do
      allow(TestProf.config).to receive(:color?).and_return(false)

      result = collector.print_group_result(group)

      expect(result).to include("– 00:01.500 of 00:02.000")
      expect(result).not_to include("\e[")
    end
  end

  describe "single-run local ranking" do
    it "keeps limiting the displayed local groups to top_count" do
      3.times do |idx|
        collector << group.merge(
          loc: "./spec_#{idx}_spec.rb:1",
          total_setup: idx.to_f
        )
      end

      expect(collector.results.size).to eq(1)
      expect(collector.results.first[:total_setup]).to eq(2.0)
    end
  end

  describe "#all_groups and #to_report" do
    it "exposes every observed group regardless of the display limit" do
      3.times do |idx|
        collector << group.merge(
          loc: "./spec_#{idx}_spec.rb:1",
          total_setup: idx.to_f
        )
      end

      expect(collector.all_groups.size).to eq(3)

      report = collector.to_report

      expect(report[:groups].size).to eq(3)
      expect(report[:round]).to eq(TestProf::RSpecDissect.config.round)
    end

    it "produces reports that can be merged without the display limit" do
      first = described_class.new(top_count: 1, round: "run-1")
      second = described_class.new(top_count: 1, round: "run-1")

      first << group.merge(desc: "A", loc: "./a_spec.rb:1", total_setup: 10.0)
      first << group.merge(desc: "hidden", loc: "./hidden_spec.rb:1", total_setup: 1.0)

      second << group.merge(desc: "B", loc: "./b_spec.rb:1", total_setup: 10.0)
      second << group.merge(desc: "C", loc: "./c_spec.rb:1", total_setup: 9.0)

      merger = TestProf::RSpecDissect::Merger.new
      merger.add_report(first.to_report, shard: "1")
      merger.add_report(second.to_report, shard: "2")

      expect(merger.results.map { |entry| entry[:desc] })
        .to eq(%w[A B C hidden])
    end
  end
end

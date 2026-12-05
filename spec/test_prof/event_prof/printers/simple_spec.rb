# frozen_string_literal: true

describe TestProf::EventProf::Printers::Simple do
  let(:group_id) do
    Struct.new(:description, :metadata).new("Something", location: "./spec/models/user_spec.rb:10")
  end

  let(:subgroup_id) do
    Struct.new(:description, :metadata).new("Something nested", location: "./spec/models/user_spec.rb:20")
  end

  let(:results) do
    {
      groups: [
        {id: group_id, time: 0.5, run_time: 2.5, count: 4, examples: 2}
      ]
    }
  end

  let(:profiler) do
    Struct.new(:event, :total_time, :total_count, :absolute_run_time, :rank_by, :top_count, :results)
      .new("test.event", 0.5, 4, 2.5, :time, 5, results)
  end

  describe "#dump" do
    let(:output) { @output }

    before { @output = TestProf.config.output }

    def dump_output
      described_class.dump([profiler])
      output.rewind
      output.read
    end

    it "prints groups" do
      expect(dump_output).to match(
        %r{Something \(\./spec/models/user_spec\.rb:10\) – 00:00\.500 \(4 / 2\) of 00:02\.500 \(20\.0%\)\n}
      )
    end

    context "with hierarchical results" do
      let(:results) do
        {
          groups: [
            {
              id: group_id, time: 0.5, run_time: 2.5, count: 4, examples: 2,
              own_time: 0.3, own_count: 3,
              groups: [
                {id: subgroup_id, time: 0.2, run_time: 1.0, count: 1, examples: 1,
                 own_time: 0.2, own_count: 1}
              ]
            }
          ],
          stale_handoffs: [
            {id: subgroup_id, time: 0.07, count: 1}
          ]
        }
      end

      it "prints own stats, nested groups and stale handoffs" do
        expect(dump_output).to include(
          "Something (./spec/models/user_spec.rb:10) – 00:00.500 (4 / 2) of 00:02.500 (20.0%) (own: 00:00.300 (3))\n" \
          "  Something nested (./spec/models/user_spec.rb:20) – 00:00.200 (1 / 1) of 00:01.000 (20.0%) (own: 00:00.200 (1))\n"
        )
      end

      it "prints stale handoffs section" do
        expect(dump_output).to include(
          "Stale handoffs (events from invalidated contexts):\n\n" \
          "Something nested (./spec/models/user_spec.rb:20) – 00:00.070 (1)\n"
        )
      end
    end
  end
end

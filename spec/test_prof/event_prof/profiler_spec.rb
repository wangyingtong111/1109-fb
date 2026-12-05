# frozen_string_literal: true

describe TestProf::EventProf::Profiler do
  let(:rank_by) { :time }
  let(:top_count) { 5 }
  let(:per_example) { false }
  let(:hierarchical) { false }

  let(:options) do
    {
      rank_by: rank_by,
      top_count: top_count,
      per_example: per_example,
      hierarchical: hierarchical
    }
  end

  subject { described_class.new(event: "test.event", instrumenter: InstrumenterStub, **options) }

  describe "#result" do
    before(:each) do
      allow(subject).to receive(:take_time).and_return(500)
    end

    let(:results) do
      subject

      subject.group_started "A"

      subject.example_started "A1"
      InstrumenterStub.notify "test.event", 100
      subject.example_finished "A1"

      subject.group_finished "A"

      subject.group_started "B"

      subject.example_started "B1"
      InstrumenterStub.notify "test.event", 140
      InstrumenterStub.notify "test.event", 240
      subject.example_finished "B1"

      subject.example_started "B2"
      InstrumenterStub.notify "test.event", 40
      subject.example_finished "B2"

      subject.group_finished "B"

      subject.group_started "C"

      subject.example_started "C1"
      InstrumenterStub.notify "test.event", 400
      InstrumenterStub.notify "test.event", 40
      subject.example_finished "C1"

      subject.example_started "C2"
      subject.example_finished "C2"

      subject.group_finished "C"

      subject.results
    end

    it "returns top slow groups and totals" do
      expect(results).to eq(
        groups: [
          {id: "C", examples: 2, run_time: 500, time: 440, count: 2},
          {id: "B", examples: 2, run_time: 500, time: 420, count: 3},
          {id: "A", examples: 1, run_time: 500, time: 100, count: 1}
        ]
      )
      expect(subject.total_time).to eq 960
      expect(subject.total_count).to eq 6
    end

    context "when rank by count" do
      let(:rank_by) { :count }

      it "returns top groups by event occurances" do
        expect(results).to eq(
          groups: [
            {id: "B", examples: 2, run_time: 500, time: 420, count: 3},
            {id: "C", examples: 2, run_time: 500, time: 440, count: 2},
            {id: "A", examples: 1, run_time: 500, time: 100, count: 1}
          ]
        )
      end
    end

    context "when top_count is specified" do
      let(:top_count) { 2 }

      it "returns top groups by event occurances" do
        expect(results).to eq(
          groups: [
            {id: "C", examples: 2, run_time: 500, time: 440, count: 2},
            {id: "B", examples: 2, run_time: 500, time: 420, count: 3}
          ]
        )
      end
    end

    context "when per_example is true" do
      let(:per_example) { true }

      it "returns top groups and examples" do
        expect(results).to eq(
          groups: [
            {id: "C", examples: 2, run_time: 500, time: 440, count: 2},
            {id: "B", examples: 2, run_time: 500, time: 420, count: 3},
            {id: "A", examples: 1, run_time: 500, time: 100, count: 1}
          ],
          examples: [
            {id: "C1", run_time: 500, time: 440, count: 2},
            {id: "B1", run_time: 500, time: 380, count: 2},
            {id: "A1", run_time: 500, time: 100, count: 1},
            {id: "B2", run_time: 500, time: 40, count: 1}
          ]
        )
      end
    end

    context "when event has a payload with label" do
      let(:results) do
        subject

        subject.group_started "A"

        InstrumenterStub.notify "test.event", 100, {label: "before_save (User)"}
        InstrumenterStub.notify "test.event", 40, {label: "before_save (User)"}
        InstrumenterStub.notify "test.event", 200, {label: "after_save (Post)"}

        subject.group_finished "A"

        subject.results
      end

      it "includes breakdown grouped and ranked by label" do
        expect(results).to eq(
          groups: [
            {id: "A", examples: 0, run_time: 500, time: 340, count: 3,
             breakdown: [
               {label: "after_save (Post)", time: 200, count: 1},
               {label: "before_save (User)", time: 140, count: 2}
             ]}
          ]
        )
      end
    end
  end

  describe "#result with hierarchical groups" do
    let(:hierarchical) { true }

    before(:each) do
      allow(subject).to receive(:take_time).and_return(500)
    end

    let(:results) do
      subject

      subject.group_started "A"
      InstrumenterStub.notify "test.event", 100

      subject.group_started "B"

      fiber = Fiber.new { InstrumenterStub.notify "test.event", 50 }
      subject.handoff_context(fiber)
      fiber.resume

      subject.group_finished "B"

      InstrumenterStub.notify "test.event", 150

      subject.group_finished "A"

      subject.results
    end

    it "tracks inclusive and exclusive stats per group" do
      expect(results).to eq(
        groups: [
          {id: "A", examples: 0, run_time: 500, time: 300, count: 3,
           own_time: 250, own_count: 2,
           groups: [
             {id: "B", examples: 0, run_time: 500, time: 50, count: 1,
              own_time: 50, own_count: 1}
           ]}
        ]
      )
      expect(subject.total_time).to eq 300
      expect(subject.total_count).to eq 3
    end

    context "when rank by count" do
      let(:rank_by) { :count }

      it "ranks nested groups by event occurrences" do
        expect(results[:groups].first[:groups]).to eq(
          [
            {id: "B", examples: 0, run_time: 500, time: 50, count: 1,
             own_time: 50, own_count: 1}
          ]
        )
      end
    end

    context "when a handoff outlives its group" do
      let(:results) do
        subject

        subject.group_started "A"
        subject.group_started "B"

        fiber = Fiber.new { InstrumenterStub.notify "test.event", 70 }
        subject.handoff_context(fiber)

        # The nested group exits (e.g., due to an exception)
        subject.group_finished "B"

        # A new round with the same group name
        subject.group_started "B"
        InstrumenterStub.notify "test.event", 20

        # Late notification from the previous round's fiber
        fiber.resume

        subject.group_finished "B"

        InstrumenterStub.notify "test.event", 30
        subject.group_finished "A"

        subject.results
      end

      it "tracks stale handoffs separately without polluting active groups" do
        expect(results[:stale_handoffs]).to eq(
          [
            {id: "B", time: 70, count: 1}
          ]
        )

        expect(results[:groups]).to eq(
          [
            {id: "A", examples: 0, run_time: 500, time: 50, count: 2,
             own_time: 30, own_count: 1,
             groups: [
               {id: "B", examples: 0, run_time: 500, time: 20, count: 1,
                own_time: 20, own_count: 1}
             ]}
          ]
        )

        expect(subject.total_time).to eq 50
        expect(subject.total_count).to eq 2
      end
    end

    context "when per_example is true and events have labels" do
      let(:per_example) { true }

      let(:results) do
        subject

        subject.group_started "A"

        subject.example_started "A1"
        InstrumenterStub.notify "test.event", 100, {label: "x.call"}

        fiber = Fiber.new { InstrumenterStub.notify "test.event", 40, {label: "x.reply"} }
        subject.handoff_context(fiber)
        fiber.resume

        subject.example_finished "A1"

        subject.group_finished "A"

        subject.results
      end

      it "attributes handoff events to the captured example and labels" do
        expect(results[:examples]).to eq(
          [
            {id: "A1", run_time: 500, time: 140, count: 2,
             breakdown: [
               {label: "x.call", time: 100, count: 1},
               {label: "x.reply", time: 40, count: 1}
             ]}
          ]
        )

        expect(results[:groups].first[:breakdown]).to eq(
          [
            {label: "x.call", time: 100, count: 1},
            {label: "x.reply", time: 40, count: 1}
          ]
        )
      end
    end

    context "when hierarchical is disabled" do
      let(:hierarchical) { false }

      it "ignores handoffs and keeps the original attribution" do
        subject

        subject.group_started "A"

        fiber = Fiber.new { InstrumenterStub.notify "test.event", 10 }
        subject.handoff_context(fiber)
        fiber.resume

        subject.group_finished "A"

        expect(subject.results).to eq(
          groups: [
            {id: "A", examples: 0, run_time: 500, time: 10, count: 1}
          ]
        )
      end
    end
  end
end

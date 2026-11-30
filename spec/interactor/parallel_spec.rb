module Interactor
  describe Parallel do
    def build_interactor(&block)
      Class.new do
        include Interactor
        class_eval(&block)
      end
    end

    def build_parallel(&block)
      Class.new do
        include Interactor::Parallel
        class_eval(&block)
      end
    end

    describe ".branch" do
      let(:group) { Class.new.send(:include, Parallel) }
      let(:interactor) { double(:interactor) }

      it "declares a branch with inputs, outputs and interactors" do
        group.branch :review,
                     inputs: [:application],
                     outputs: [:checks],
                     organize: [interactor]

        branch = group.branches.first
        expect(branch.name).to eq(:review)
        expect(branch.inputs).to eq([:application])
        expect(branch.outputs).to eq([:checks])
        expect(branch.interactors).to eq([interactor])
      end

      it "accepts a single interactor without an array" do
        group.branch :review, inputs: [], outputs: [:checks], organize: interactor

        expect(group.branches.first.interactors).to eq([interactor])
      end

      it "collects several branches in declaration order" do
        group.branch :first, inputs: [], outputs: [:a], organize: interactor
        group.branch :second, inputs: [], outputs: [:b], organize: interactor

        expect(group.branches.map(&:name)).to eq([:first, :second])
      end
    end

    describe "#call" do
      it "merges each branch's declared outputs into the shared context" do
        source_review = build_interactor do
          def call
            context.source_checks = context.application[:sources].map(&:upcase)
          end
        end

        material_list = build_interactor do
          def call
            context.materials = context.application[:materials].dup
          end
        end

        group = build_parallel do
          branch :source_review,
                 inputs: [:application],
                 outputs: [:source_checks],
                 organize: [source_review]
          branch :material_list,
                 inputs: [:application],
                 outputs: [:materials],
                 organize: [material_list]
        end

        application = {version: "v1", sources: ["id"], materials: ["passport"]}
        result = group.call(application: application)

        expect(result).to be_success
        expect(result.source_checks).to eq(["ID"])
        expect(result.materials).to eq(["passport"])
      end

      it "produces identical fields regardless of branch completion order" do
        slow = build_interactor do
          def call
            sleep 0.05
            context.slow_output = "slow"
          end
        end

        fast = build_interactor do
          def call
            context.fast_output = "fast"
          end
        end

        group = build_parallel do
          branch :slow, inputs: [], outputs: [:slow_output], organize: [slow]
          branch :fast, inputs: [], outputs: [:fast_output], organize: [fast]
        end

        first = group.call.to_h.reject { |key, _| key == :_called }
        second = group.call.to_h.reject { |key, _| key == :_called }

        expect(first).to eq(second)
      end

      it "does not expose undeclared inputs or internal metadata to a branch" do
        seen = nil
        reader = build_interactor do
          define_method(:call) do
            seen = context.to_h.keys
            context.checks = "ok"
          end
        end

        group = build_parallel do
          branch :review,
                 inputs: [:application],
                 outputs: [:checks],
                 organize: [reader]
        end

        group.call(application: "v1", secret: "hidden")

        expect(seen).to eq([:application])
      end

      it "keeps nested mutations isolated until merge" do
        observed = []

        branch_a = build_interactor do
          define_method(:call) do
            Parallel.await(context, :checkpoint)
            context.items << "a"
            Parallel.await(context, :observe)
            observed << [:a, context.items.dup]
          end
        end

        branch_b = build_interactor do
          define_method(:call) do
            context.items << "b"
            Parallel.await(context, :checkpoint)
            Parallel.await(context, :observe)
            observed << [:b, context.items.dup]
          end
        end

        group = build_parallel do
          branch :branch_a,
                 inputs: [:items],
                 outputs: [:items],
                 organize: [branch_a]
          branch :branch_b,
                 inputs: [:items],
                 outputs: [:items],
                 organize: [branch_b]
        end

        scheduler = Parallel::Scheduler.new(
          checkpoint: [:branch_b, :branch_a],
          observe: [:branch_a, :branch_b]
        )
        input_context = Parallel.with_scheduler(
          Context.new(items: ["seed"]),
          scheduler
        )

        expect { group.call(input_context) }.to raise_error(Parallel::ConflictError)

        expect(observed).to eq([
          [:a, ["seed", "a"]],
          [:b, ["seed", "b"]]
        ])
      end
    end

    describe "merge conflicts" do
      it "raises a locatable conflict and rolls back branch side effects" do
        side_effects = []

        left = build_interactor do
          define_method(:call) do
            side_effects << :left
            context.version = "v2-left"
          end
          define_method(:rollback) do
            side_effects.delete(:left)
          end
        end

        right = build_interactor do
          define_method(:call) do
            side_effects << :right
            context.version = "v2-right"
          end
          define_method(:rollback) do
            side_effects.delete(:right)
          end
        end

        group = build_parallel do
          branch :left, inputs: [:version], outputs: [:version], organize: [left]
          branch :right, inputs: [:version], outputs: [:version], organize: [right]
        end

        error = nil
        result = begin
          group.call(version: "v1")
        rescue Parallel::ConflictError => raised
          error = raised
          raised.context
        end

        expect(error.conflicts.first[:key]).to eq(:version)
        expect(error.conflicts.first[:values].map(&:first).sort).to eq([:left, :right])
        expect(error.message).to include("v2-left", "v2-right")
        expect(result.version).to eq("v1")
        expect(side_effects).to eq([])
      end

      it "accepts equal values written into the same output key" do
        writer = build_interactor do
          def call
            context.shared = 42
          end
        end

        group = build_parallel do
          branch :a, inputs: [], outputs: [:shared], organize: [writer]
          branch :b, inputs: [], outputs: [:shared], organize: [writer]
        end

        result = group.call

        expect(result).to be_success
        expect(result.shared).to eq(42)
      end

      it "rolls back successful branches in reverse merge order" do
        rollback_log = []

        first = build_interactor do
          define_method(:call) { context.version = "v2" }
          define_method(:rollback) { rollback_log << :first }
        end

        conflicting = build_interactor do
          define_method(:call) { context.version = "different" }
          define_method(:rollback) { rollback_log << :conflicting }
        end

        group = build_parallel do
          branch :first, inputs: [:version], outputs: [:version], organize: [first]
          branch :conflicting,
                 inputs: [:version],
                 outputs: [:version],
                 organize: [conflicting]
        end

        expect { group.call(version: "v1") }.to raise_error(Parallel::ConflictError)

        expect(rollback_log).to eq([:conflicting, :first])
      end
    end

    describe "failure and rollback" do
      it "fails the shared context when a branch fails and rolls back siblings" do
        rollback_log = []

        good = build_interactor do
          define_method(:call) { context.good_output = "ok" }
          define_method(:rollback) { rollback_log << :good }
        end

        bad = build_interactor do
          define_method(:call) { context.fail!(error: "branch boom") }
        end

        group = build_parallel do
          branch :good, inputs: [], outputs: [:good_output], organize: [good]
          branch :bad, inputs: [], outputs: [:bad_output], organize: [bad]
        end

        result = group.call

        expect(result).to be_failure
        expect(result.error).to eq("branch boom")
        expect(result.good_output).to be_nil
        expect(rollback_log).to eq([:good])
      end

      it "rolls back merged branch instances exactly once on outer failure" do
        rollback_log = []

        branch_one = build_interactor do
          define_method(:call) { context.one = "one" }
          define_method(:rollback) { rollback_log << :one }
        end

        branch_two = build_interactor do
          define_method(:call) { context.two = "two" }
          define_method(:rollback) { rollback_log << :two }
        end

        group = build_parallel do
          branch :one, inputs: [], outputs: [:one], organize: [branch_one]
          branch :two, inputs: [], outputs: [:two], organize: [branch_two]
        end

        failing_step = build_interactor do
          define_method(:call) { context.fail!(error: "outer boom") }
        end

        organizer = Class.new do
          include Organizer
          organize group, failing_step
        end

        result = organizer.call

        expect(result).to be_failure
        expect(result.error).to eq("outer boom")
        expect(rollback_log.sort).to eq([:one, :two])
        expect(rollback_log.uniq.length).to eq(rollback_log.length)

        result.rollback!
        expect(rollback_log.length).to eq(2)
      end
    end
  end
end

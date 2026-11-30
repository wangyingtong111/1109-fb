module Interactor
  describe Organizer do
    def build_interactor(&block)
      Class.new do
        include Interactor
        class_eval(&block)
      end
    end

    describe ".parallel" do
      let(:organizer) { Class.new.send(:include, Organizer) }

      it "appends a parallel group to the organized steps" do
        organizer.parallel do
          branch :a, inputs: [], outputs: [:x], organize: [double(:interactor)]
        end

        expect(organizer.organized.length).to eq(1)
        expect(organizer.organized.first.ancestors).to include(Parallel)
      end

      it "inserts the group before a declared step when asked" do
        archiver = Class.new
        organizer.organize(archiver)
        organizer.parallel(before: archiver) do
          branch :a, inputs: [], outputs: [:x], organize: [double(:interactor)]
        end

        expect(organizer.organized.length).to eq(2)
        expect(organizer.organized.first.ancestors).to include(Parallel)
        expect(organizer.organized.last).to eq(archiver)
      end

      it "runs isolated branches and then shared-context steps" do
        reviewer = build_interactor do
          def call
            context.review = "reviewed:#{context.application}"
          end
        end

        lister = build_interactor do
          def call
            context.list = "listed"
          end
        end

        archiver = build_interactor do
          def call
            context.archived = context.review
          end
        end

        organizer.organize(archiver)
        organizer.parallel(before: archiver) do
          branch :review,
                 inputs: [:application],
                 outputs: [:review],
                 organize: [reviewer]
          branch :list,
                 inputs: [:application],
                 outputs: [:list],
                 organize: [lister]
        end

        result = organizer.call(application: "v1")

        expect(result).to be_success
        expect(result.review).to eq("reviewed:v1")
        expect(result.list).to eq("listed")
        expect(result.archived).to eq("reviewed:v1")
      end
    end
  end
end

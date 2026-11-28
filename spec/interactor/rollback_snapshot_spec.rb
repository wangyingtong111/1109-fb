module Interactor
  describe "rollback snapshot" do
    describe ".rollback_with" do
      let(:interactor) {
        Class.new do
          include Interactor
        end
      }

      it "records the declared context keys as symbols" do
        interactor.rollback_with "quota_id", :amount

        expect(interactor.rollback_keys).to eq([:quota_id, :amount])
      end

      it "accepts an array of keys" do
        interactor.rollback_with([:quota_id, :amount])

        expect(interactor.rollback_keys).to eq([:quota_id, :amount])
      end

      it "deduplicates declared keys" do
        interactor.rollback_with :quota_id
        interactor.rollback_with :quota_id, :amount

        expect(interactor.rollback_keys).to eq([:quota_id, :amount])
      end

      it "is empty for interactors that do not opt in" do
        expect(interactor.rollback_keys).to eq([])
      end
    end

    describe "#rollback_context" do
      let(:service) {
        Class.new do
          attr_reader :released

          def initialize
            @next_id = 0
            @released = []
          end

          def reserve
            @next_id += 1
          end

          def release(id)
            @released << id
          end
        end.new
      }

      let(:reserve_quota) {
        service = self.service

        Class.new do
          include Interactor

          rollback_with :quota_id

          define_method(:call) do
            context.quota_id = service.reserve
          end

          define_method(:rollback) do
            service.release(rollback_context.quota_id)
          end
        end
      }

      let(:reject_step) {
        Class.new do
          include Interactor

          define_method(:call) do
            context.fail!(error: "quota unavailable")
          end
        end
      }

      let(:organizer) {
        reserve_quota = self.reserve_quota
        reject_step = self.reject_step

        Class.new do
          include Interactor::Organizer
          organize reserve_quota, reserve_quota, reject_step
        end
      }

      it "pins each instance's value even when the shared context is overwritten" do
        result = organizer.call

        instances = result._called.select { |instance| instance.is_a?(reserve_quota) }

        expect(instances.map { |instance| instance.rollback_context.quota_id }).to eq([1, 2])
        expect(result.quota_id).to eq(2)
      end

      it "rolls back each action with its own fixed value in reverse order" do
        organizer.call

        expect(service.released).to eq([2, 1])
      end

      it "leaves the failure reason on the shared context" do
        result = organizer.call

        expect(result).to be_a_failure
        expect(result.error).to eq("quota unavailable")
      end

      it "returns a rollback context even when nothing was declared" do
        interactor = Class.new do
          include Interactor

          define_method(:call) do
            context.foo = "bar"
          end
        end

        instance = interactor.new
        instance.run!

        expect(instance.rollback_context).to be_a(Context)
        expect(instance.rollback_context.to_h).to eq({})
      end

      it "only captures explicitly declared keys" do
        declared = Class.new do
          include Interactor

          rollback_with :pinned

          define_method(:call) do
            context.pinned = "original"
            context.unpinned = "original"
          end

          define_method(:rollback) do
            context.rollback_seen = {
              pinned: rollback_context.pinned,
              unpinned: context.unpinned
            }
          end
        end

        overwriter = Class.new do
          include Interactor

          define_method(:call) do
            context.pinned = "changed"
            context.unpinned = "changed"
            context.fail!(error: "boom")
          end
        end

        organizer = Class.new do
          include Interactor::Organizer
          organize declared, overwriter
        end

        result = organizer.call

        expect(result.rollback_seen[:pinned]).to eq("original")
        expect(result.rollback_seen[:unpinned]).to eq("changed")
      end

      it "defends pinned arrays from later mutation" do
        interactor = Class.new do
          include Interactor

          rollback_with :numbers

          define_method(:rollback) do
            context.released_numbers = rollback_context.numbers
          end
        end

        failure = Class.new do
          include Interactor

          define_method(:call) do
            context.fail!(error: "nope")
          end
        end

        organizer = Class.new do
          include Interactor::Organizer
          organize interactor, failure
        end

        numbers = [10, 20]
        result = organizer.call(numbers: numbers)
        numbers << 30
        numbers[0] = 999

        expect(result.released_numbers).to eq([10, 20])
      end

      it "defends pinned hashes from later mutation" do
        interactor = Class.new do
          include Interactor

          rollback_with :payload

          define_method(:rollback) do
            context.hash_seen = rollback_context.payload
          end
        end

        failure = Class.new do
          include Interactor

          define_method(:call) do
            context.fail!(error: "nope")
          end
        end

        organizer = Class.new do
          include Interactor::Organizer
          organize interactor, failure
        end

        payload = {a: 1}
        result = organizer.call(payload: payload)
        payload[:a] = 2
        payload[:b] = 3

        expect(result.hash_seen).to eq(a: 1)
      end

      it "omits declared keys that were never set" do
        interactor = Class.new do
          include Interactor

          rollback_with :never_set

          define_method(:rollback) do
            context.missing_responded = rollback_context.respond_to?(:never_set)
          end
        end

        failure = Class.new do
          include Interactor

          define_method(:call) do
            context.fail!(error: "missing")
          end
        end

        organizer = Class.new do
          include Interactor::Organizer
          organize interactor, failure
        end

        result = organizer.call

        expect(result.missing_responded).to eq(false)
      end

      it "keeps reading the shared context when nothing is declared" do
        legacy = Class.new do
          include Interactor

          define_method(:call) do
            context.observed = "at-call"
          end

          define_method(:rollback) do
            context.legacy_seen = context.observed
          end
        end

        overwriter = Class.new do
          include Interactor

          define_method(:call) do
            context.observed = "later"
            context.fail!(error: "stop")
          end
        end

        organizer = Class.new do
          include Interactor::Organizer
          organize legacy, overwriter
        end

        result = organizer.call

        expect(result.legacy_seen).to eq("later")
      end
    end
  end
end

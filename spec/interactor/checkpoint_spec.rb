module Interactor
  describe Checkpoint do
    let(:create_ref) {
      Class.new do
        include Interactor

        def call
          context.store << "R#{context.store.length + 1}"
          context.ref = context.store.last
        end
      end
    }

    let(:review) {
      Class.new do
        include Interactor

        def call
          context.seen << context.ref
        end
      end
    }

    let(:organizer) {
      created = create_ref
      reviewed = review
      Class.new do
        include Interactor::Organizer
        organize created, reviewed
      end
    }

    it "does not pause on a normal call" do
      store = []
      seen = []

      result = organizer.call(applicant: "alice", store: store, seen: seen)

      expect(result.checkpoint).to be_nil
      expect(store).to eq(["R1"])
      expect(seen).to eq(["R1"])
    end

    it "resumes from a confirmed checkpoint without repeating the first step" do
      store = []
      seen = []
      checkpoint = organizer.checkpoint(applicant: "alice", store: store, seen: seen)

      result = organizer.resume(checkpoint, applicant: "alice", store: store, seen: seen)

      expect(checkpoint.completed).to eq(1)
      expect(checkpoint.status).to eq(:confirmed)
      expect(result.ref).to eq("R1")
      expect(store).to eq(["R1"])
      expect(seen).to eq(["R1"])
    end

    it "pauses when a step explicitly confirms" do
      reviewed = review
      confirmed = Class.new do
        include Interactor

        define_method(:call) do
          context.store << "A7"
          context.ref = "A7"
          context.confirm!
        end
      end
      flow = Class.new do
        include Interactor::Organizer
        organize confirmed, reviewed
      end
      store = []
      seen = []

      first = flow.call(applicant: "alice", store: store, seen: seen)
      result = flow.resume(first.checkpoint, applicant: "alice", store: store, seen: seen)

      expect(first.checkpoint_status).to eq(:paused)
      expect(first.checkpoint.completed).to eq(1)
      expect(result.ref).to eq("A7")
      expect(store).to eq(["A7"])
      expect(seen).to eq(["A7"])
    end

    it "rejects a changed upstream input" do
      checkpoint = organizer.checkpoint(applicant: "alice", store: [], seen: [])

      result = organizer.resume(checkpoint, applicant: "bob", store: [], seen: [])

      expect(result).to be_a_failure
      expect(result.checkpoint_error).to eq(:input_mismatch)
    end

    it "distinguishes a version change from an unconfirmed step" do
      versioned = organizer
      versioned.version("v1")
      checkpoint = versioned.checkpoint(applicant: "alice", store: [], seen: [])
      versioned.version("v2")

      version_result = versioned.resume(checkpoint, applicant: "alice", store: [], seen: [])
      unconfirmed = versioned.checkpoint({applicant: "alice", store: [], seen: []}, before: 1)
      unconfirmed_result = versioned.resume(unconfirmed, applicant: "alice", store: [], seen: [])

      expect(version_result.checkpoint_error).to eq(:version_mismatch)
      expect(unconfirmed_result.checkpoint_error).to eq(:unconfirmed)
    end

    it "can be serialized and loaded" do
      checkpoint = organizer.checkpoint(applicant: "alice", store: [], seen: [])

      loaded = Interactor::Checkpoint.load(checkpoint.dump)
      result = organizer.resume(loaded, applicant: "alice", store: [], seen: [])

      expect(result).to be_a_success
      expect(result.seen).to eq(["R1"])
    end
  end
end

# frozen_string_literal: true

RSpec.describe(Dry::Monads::Observation) do
  include Dry::Monads::Result::Mixin

  described = described_class

  # A structured business failure. It keeps an input id and validation detail
  # that stay readable through the ordinary Result interface.
  before do
    stub_const("Test::Hold", Struct.new(:key, :reason, keyword_init: true))
  end

  # Do-notation precheck. Registering R7 happens before the halting decision;
  # the normal commit step (registering R8) is only reached on a clean run.
  let(:precheck_class) do
    Class.new do
      include Dry::Monads::Do.for(:call)
      include Dry::Monads::Result::Mixin

      def initialize(transaction, mode)
        @transaction = transaction
        @mode = mode
      end

      def call
        @transaction.register(:r7)

        case @mode
        when :hold then yield Failure(Test::Hold.new(key: :input_7, reason: :hold))
        when :io then raise IOError, "disk on fire"
        when :converted_io then yield Failure(IOError.new("disk on fire"))
        else yield Success(:clean)
        end

        @transaction.register(:r8)
        Success(:committed_step)
      end
    end
  end

  let(:hold) { Test::Hold }

  let(:observer) { described::Observer.new }

  let(:run) do
    lambda do |observer_record = observer, mode: :hold, &block|
      work = block || ->(tx) { precheck_class.new(tx, mode).call }
      described.transaction(observer: observer_record, &work)
    end
  end

  let(:events_of) do
    lambda do |type|
      observer.events_of_type(described::Event.const_get(type))
    end
  end

  describe "business halt inside Do" do
    subject(:outcome) { run.first }

    it "keeps the original Failure value instead of faking a success" do
      expect(outcome).to eql(Failure(hold.new(key: :input_7, reason: :hold)))
      expect(outcome.failure?).to be(true)
    end

    it "records a business halt distinct from a raised exception" do
      run
      expect(observer.business_halts.size).to be(1)
      expect(observer.exceptions).to be_empty
      expect(observer.business_halts.first.outcome).to be(:failure)
    end

    it "rolls R7 back and never reaches the normal commit step" do
      run
      expect(events_of(:COMMITTED)).to be_empty
      rollback = events_of(:ROLLED_BACK)
      expect(rollback.map(&:key)).to include(:r7)
      expect(observer.events.map(&:key)).not_to include(:r8)
    end

    it "hands back a receipt that remembers the successful registration" do
      run
      receipt = observer.known_credential(:r7)
      expect(receipt.registered?).to be(true)
      expect(receipt.rolled_back?).to be(true)
      expect(receipt.committed?).to be(false)
    end
  end

  describe "a genuine IOError" do
    it "follows the old contract by propagating, and is recorded as an exception" do
      error = nil
      begin
        run(observer, mode: :io)
      rescue IOError => e
        error = e
      end

      expect(error).to be_a(IOError)
      expect(error.message).to eql("disk on fire")
      expect(observer.exceptions.size).to be(1)
      expect(observer.business_halts).to be_empty
      expect(events_of(:COMMITTED)).to be_empty
      expect(events_of(:ROLLED_BACK).map(&:key)).to include(:r7)
      expect(observer.exceptions.first.reason[:exception]).to eql("IOError")
    end

    it "can still be converted into a Failure by the application" do
      result, local_observer = run(described::Observer.new, mode: :converted_io)

      expect(result).to be_failure
      expect(result.failure).to be_a(IOError)
      expect(local_observer.exceptions).to be_empty
      expect(local_observer.business_halts.size).to be(1)
    end
  end

  describe "observer resilience" do
    it "does not let a failing listener take over the transaction decision" do
      exploding = ->(event) { raise "boom on #{event.type}" }
      resilient = described::Observer.new(listeners: [exploding])

      result, = run(resilient, mode: :clean)

      expect(result).to eql(Success(:committed_step))
      expect(resilient.events_of_type(described::Event::COMMITTED).map(&:key))
        .to include(:r7, :r8)
      expect(resilient.events_of_type(described::Event::OBSERVER_ERROR)).not_to be_empty
    end
  end

  describe "failure payload compatibility" do
    it "exposes the input id and validation info via the old Result interface" do
      result, = run

      expect(result.failure.key).to be(:input_7)
      expect(result.failure.reason).to be(:hold)
      expect(result.or { :recovered }).to be(:recovered)
    end
  end

  describe "nested Do with savepoints" do
    # Outer work registers its own independent entry, then runs the inner
    # precheck inside an observed savepoint and chooses to keep going.
    let(:outer_class) do
      Class.new do
        include Dry::Monads::Do.for(:call)
        include Dry::Monads::Result::Mixin

        def initialize(transaction, inner)
          @transaction = transaction
          @inner = inner
        end

        def call
          receipt = @transaction.register(:outer_1)
          @inner_result = Dry::Monads::Observation.observe(@transaction) { @inner.call }
          Success(receipt.key)
        end

        attr_reader :inner_result
      end
    end

    it "rolls only the inner savepoint back while the outer entry commits" do
      outer_operation = nil
      result, = described.transaction(observer: observer) do |tx|
        inner = precheck_class.new(tx, :hold)
        outer_operation = outer_class.new(tx, inner)
        outer_operation.call
      end

      expect(result).to eql(Success(:outer_1))
      expect(outer_operation.inner_result).to be_failure
      expect(events_of(:COMMITTED).map(&:key)).to contain_exactly(:outer_1)
      expect(events_of(:ROLLED_BACK).map(&:key)).to include(:r7)
    end

    it "explains the inner failure and the adopted outer result separately" do
      described.transaction(observer: observer) do |tx|
        inner = precheck_class.new(tx, :hold)
        outer_class.new(tx, inner).call
      end

      expect(observer.business_halts.size).to be(1)
      expect(observer.business_halts.first.origin).to be(:inner)
      expect(events_of(:COMMITTED).size).to be(1)
    end

    it "never treats the inner, transient registration as committed" do
      described.transaction(observer: observer) do |tx|
        inner = precheck_class.new(tx, :hold)
        outer_class.new(tx, inner).call
      end

      expect(events_of(:COMMITTED).map(&:key)).not_to include(:r7)
    end

    it "produces a single business explanation across multiple Do layers" do
      deepest = precheck_class
      middle = Class.new do
        include Dry::Monads::Do.for(:call)
        include Dry::Monads::Result::Mixin

        def initialize(operation)
          @operation = operation
        end

        def call
          value = yield @operation.call
          Success(value)
        end
      end

      described.transaction(observer: observer) do |tx|
        inner = middle.new(deepest.new(tx, :hold))
        middle.new(inner).call
      end

      expect(observer.business_halts.size).to be(1)
    end
  end

  describe "idempotent replay" do
    it "does not write another success event for a known terminal credential" do
      begin
        described.transaction(observer: observer) do |tx|
          tx.register(:replay_me)
          raise IOError, "first attempt dies"
        end
      rescue IOError
        nil
      end

      described.transaction(observer: observer) do |tx|
        tx.register(:replay_me)
        Success(:second_attempt)
      end

      commits = events_of(:COMMITTED).select { |event| event.key == :replay_me }
      expect(commits).to be_empty
      expect(events_of(:DEDUPED).map(&:key)).to include(:replay_me)
    end
  end

  describe "a clean work order" do
    it "commits every entry and returns the original success" do
      result, local_observer = run(described::Observer.new, mode: :clean)

      expect(result).to eql(Success(:committed_step))
      commits = local_observer.events_of_type(described::Event::COMMITTED).map(&:key)
      expect(commits).to contain_exactly(:r7, :r8)
    end
  end
end

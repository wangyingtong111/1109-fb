# frozen_string_literal: true

module Dry
  module Monads
    module Observation
      # A single fact recorded by an {Observer}.
      #
      # Events are plain, immutable value objects. They describe *what
      # happened* to a unit of work; they never carry the decision to commit
      # or roll back a transaction. That decision stays with the
      # {Observation::Transaction transaction}.
      #
      # @api public
      class Event
        include ::Dry::Equalizer(:type, :key, :outcome, :reason, :origin, :sequence)

        # A registration reached the journal inside an open savepoint.
        REGISTERED = :registered
        # A savepoint (or the whole transaction) was committed.
        COMMITTED = :committed
        # A savepoint (or the whole transaction) rolled back.
        ROLLED_BACK = :rolled_back
        # A Do block decided to halt with a business {Dry::Monads::Result::Failure}.
        BUSINESS_HALT = :business_halt
        # A real execution error (e.g. +IOError+) escaped the work.
        EXCEPTION = :exception
        # A configured observer callback raised while handling another event.
        OBSERVER_ERROR = :observer_error
        # A replay of an already terminal credential produced no new event.
        DEDUPED = :deduped

        TYPES = [
          REGISTERED,
          COMMITTED,
          ROLLED_BACK,
          BUSINESS_HALT,
          EXCEPTION,
          OBSERVER_ERROR,
          DEDUPED
        ].freeze

        # @return [Symbol] one of {TYPES}
        attr_reader :type
        # @return [Object] the business input id / idempotency key
        attr_reader :key
        # @return [Symbol, nil] coarse outcome, +:success+ or +:failure+
        attr_reader :outcome
        # @return [Object, nil] human/structured explanation
        attr_reader :reason
        # @return [Symbol] where the event was produced, +:inner+ or +:outer+
        attr_reader :origin
        # @return [Integer] monotonic ordering within one observer
        attr_reader :sequence

        # @api private
        def initialize(type:, key: nil, outcome: nil, reason: nil, origin: :outer, sequence: nil)
          unless TYPES.include?(type)
            raise ::ArgumentError, "unknown event type #{type.inspect}"
          end

          @type = type
          @key = key
          @outcome = outcome
          @reason = reason
          @origin = origin
          @sequence = sequence
          freeze
        end

        # @return [Boolean]
        def business_halt? = type.equal?(BUSINESS_HALT)

        # @return [Boolean]
        def exception? = type.equal?(EXCEPTION)

        # @return [String]
        def to_s
          parts = [type.inspect]
          parts << "key=#{key.inspect}" unless key.nil?
          parts << "outcome=#{outcome.inspect}" unless outcome.nil?
          parts << "reason=#{reason.inspect}" unless reason.nil?
          parts << "origin=#{origin.inspect}"
          "#<Dry::Monads::Observation::Event #{parts.join(' ')}>"
        end
        alias_method :inspect, :to_s
      end
    end
  end
end

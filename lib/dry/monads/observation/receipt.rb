# frozen_string_literal: true

module Dry
  module Monads
    module Observation
      # Acknowledgement handed back when a unit of work is registered with a
      # {Transaction}.
      #
      # A receipt remembers that registration *succeeded at some point*. That
      # fact never changes, even if the surrounding savepoint is later rolled
      # back. What changes is the {#state}: a rolled-back receipt stays
      # +:rolled_back+ and never becomes +:committed+.
      #
      # @api public
      class Receipt
        include ::Dry::Equalizer(:key, :sequence, :state)

        # The entry is visible inside its savepoint but not durable yet.
        REGISTERED = :registered
        # The entry survived every enclosing savepoint and was written.
        COMMITTED = :committed
        # An enclosing savepoint (or the transaction) discarded the entry.
        ROLLED_BACK = :rolled_back

        STATES = [REGISTERED, COMMITTED, ROLLED_BACK].freeze

        # @return [Object] business input id / idempotency key
        attr_reader :key
        # @return [Integer] order in which the entry was registered
        attr_reader :sequence
        # @return [Symbol] one of {STATES}
        attr_reader :state

        # @api private
        def initialize(key, sequence, state = REGISTERED)
          @key = key
          @sequence = sequence
          @state = state
          freeze
        end

        # @api private
        def with_state(state)
          unless STATES.include?(state)
            raise ::ArgumentError, "unknown receipt state #{state.inspect}"
          end

          self.class.new(key, sequence, state)
        end

        # Registration itself succeeded; the entry was observed.
        #
        # @return [Boolean]
        def registered? = true

        # @return [Boolean]
        def committed? = state.equal?(COMMITTED)

        # @return [Boolean]
        def rolled_back? = state.equal?(ROLLED_BACK)

        # @return [String]
        def to_s
          "#<Dry::Monads::Observation::Receipt key=#{key.inspect} " \
            "sequence=#{sequence} state=#{state.inspect}>"
        end
        alias_method :inspect, :to_s
      end
    end
  end
end

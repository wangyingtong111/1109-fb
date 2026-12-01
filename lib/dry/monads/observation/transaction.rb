# frozen_string_literal: true

require "set"

module Dry
  module Monads
    module Observation
      # A purely in-memory transactional journal with nested savepoints.
      #
      # It deliberately avoids any queue, database, or other external system.
      # Entries are appended to the currently open savepoint. Releasing a
      # savepoint either merges its entries into the parent (commit) or drops
      # them (rollback), which mirrors SQL savepoint semantics closely enough
      # to prove that an entry never written is never committed.
      #
      # @api public
      class Transaction
        # @api private
        class Layer
          attr_reader :receipts, :depth
          attr_accessor :released

          def initialize(depth)
            @depth = depth
            @receipts = []
            @released = false
          end
        end

        # @return [Observer]
        attr_reader :observer

        # @api private
        def initialize(observer)
          @observer = observer
          @layers = [Layer.new(0)]
          @sequence = 0
          @finished = false
          @committed_keys = ::Set.new
        end

        # Append a unit of work to the current savepoint.
        #
        # Replaying a credential the observer already knows about is
        # idempotent: the prior terminal receipt is returned and no fresh
        # +:registered+ event is emitted.
        #
        # @param key [Object] business input id / idempotency key
        # @return [Receipt]
        def register(key)
          ensure_open!

          prior = observer.known_credential(key)
          if prior
            observer.record_dedupe(key, origin: current_origin)
            return prior
          end

          @sequence += 1
          receipt = Receipt.new(key, @sequence)
          current_layer.receipts << receipt
          observer.remember_credential(receipt)
          observer.record_event(
            Event::REGISTERED,
            key: key,
            outcome: :success,
            origin: current_origin
          )
          receipt
        end

        # Open a nested savepoint for the duration of the block.
        #
        # @return [Object] the block's result
        def savepoint
          ensure_open!

          layer = push_layer
          origin = current_origin
          result = yield
          if Observation.failure?(result)
            release(layer, commit: false, reason: result, business: result, origin: origin)
          else
            release(layer, commit: true)
          end
          result
        rescue ::Exception => error # rubocop:disable Lint/RescueException
          unless layer.released
            observer.record_exception(error, origin: origin)
            release(layer, commit: false, reason: error, origin: origin)
          end
          raise
        end

        # Commit the whole transaction. Only entries that survived every
        # savepoint reach this point.
        #
        # @return [Array<Receipt>] the committed receipts
        def commit
          ensure_open!

          root = @layers.first
          committed = root.receipts.map do |receipt|
            receipt.with_state(Receipt::COMMITTED).tap do |done|
              @committed_keys << done.key
              observer.remember_credential(done)
              observer.record_event(
                Event::COMMITTED,
                key: done.key,
                outcome: :success,
                origin: :outer
              )
            end
          end
          @finished = true
          committed
        end

        # Roll back every entry still held by the transaction.
        #
        # @param reason [Object, nil] explanation (a Failure or an exception)
        # @param business [Dry::Monads::Result::Failure, nil] when present, the
        #   business decision is explained exactly once at this boundary
        # @return [Array<Receipt>] the rolled-back receipts
        def rollback(reason = nil, business: nil)
          ensure_open!

          observer.explain_business_halt(business, origin: :outer) unless business.nil?

          rolled_back = @layers.flat_map(&:receipts).uniq(&:sequence).map do |receipt|
            receipt.with_state(Receipt::ROLLED_BACK).tap do |gone|
              observer.remember_credential(gone)
              observer.record_event(
                Event::ROLLED_BACK,
                key: gone.key,
                outcome: :failure,
                reason: reason,
                origin: :outer
              )
            end
          end
          @finished = true
          rolled_back
        end

        # Keys that were durably committed.
        #
        # @return [Array<Object>]
        def committed_keys = @committed_keys.to_a

        # Entries currently visible across all still-open savepoints.
        #
        # @return [Array<Object>]
        def pending_keys = @layers.flat_map { |layer| layer.receipts.map(&:key) }

        # @return [Boolean]
        def finished? = @finished

        # Depth of the current savepoint; the outer transaction is depth 1.
        #
        # @return [Integer]
        def depth = @layers.size

        private

        def push_layer
          layer = Layer.new(@layers.size)
          @layers << layer
          layer
        end

        def release(layer, commit:, reason: nil, business: nil, origin: :outer)
          return if layer.released

          layer.released = true
          @layers.delete(layer)

          if commit
            current_layer.receipts.concat(layer.receipts)
          else
            observer.explain_business_halt(business, origin: origin) unless business.nil?
            layer.receipts.each do |receipt|
              gone = receipt.with_state(Receipt::ROLLED_BACK)
              observer.remember_credential(gone)
              observer.record_event(
                Event::ROLLED_BACK,
                key: gone.key,
                outcome: :failure,
                reason: reason,
                origin: origin
              )
            end
          end
        end

        def current_layer = @layers.last

        def current_origin = @layers.size > 1 ? :inner : :outer

        def ensure_open!
          raise TransactionClosedError, "the transaction is already finished" if @finished
        end
      end

      # Raised when a finished transaction is used again.
      class TransactionClosedError < ::StandardError; end
    end
  end
end

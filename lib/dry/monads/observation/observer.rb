# frozen_string_literal: true

require "set"

module Dry
  module Monads
    module Observation
      # Records what a {Transaction} does without ever taking the commit /
      # rollback decision itself.
      #
      # Two guarantees matter here:
      #
      # 1. A business halt ({Dry::Monads::Result::Failure}) and a genuine
      #    execution error (+IOError+, ...) are recorded as different event
      #    types, so the abort signal is never disguised as a normal return.
      # 2. A failure raised inside the observer is contained. A broken
      #    listener cannot veto a transaction; the work continues and a later
      #    clean unit still commits.
      #
      # @api public
      class Observer
        # @return [Array<Event>]
        attr_reader :events

        # @param listeners [Array<#call>] optional callbacks receiving each {Event}
        def initialize(listeners: [])
          @events = []
          @listeners = Array(listeners)
          @credentials = {}
          @explained = ::Set.new
          @sequence = 0
        end

        # Record a raw lifecycle event. Listener failures are swallowed and
        # surfaced as {Event::OBSERVER_ERROR} events instead of propagating.
        #
        # @return [Event]
        def record_event(type, key: nil, outcome: nil, reason: nil, origin: :outer)
          event = Event.new(
            type: type,
            key: key,
            outcome: outcome,
            reason: reason,
            origin: origin,
            sequence: next_sequence
          )
          @events << event
          dispatch(event)
          event
        end

        # Explain a business decision exactly once, no matter how many nested
        # Do layers the same {Dry::Monads::Result::Failure} travels through.
        #
        # Only the layer that genuinely decides to halt describes it; an inner
        # savepoint re-raising the same failure stays silent.
        #
        # @param failure [Dry::Monads::Result::Failure]
        # @param origin [Symbol] +:inner+ or +:outer+
        # @return [Event, nil] the new event, or +nil+ when already explained
        def explain_business_halt(failure, origin: :outer)
          token = failure_identity(failure)
          return nil if @explained.include?(token)

          @explained << token
          record_event(
            Event::BUSINESS_HALT,
            key: credential_key(failure),
            outcome: :failure,
            reason: business_reason(failure),
            origin: origin
          )
        end

        # Record a real execution error. Distinct from a business halt.
        #
        # @param error [Exception]
        # @param origin [Symbol] +:inner+ or +:outer+
        # @return [Event]
        def record_exception(error, origin: :outer)
          record_event(
            Event::EXCEPTION,
            key: error.respond_to?(:key) ? error.key : nil,
            outcome: :failure,
            reason: Observation.exception_reason(error),
            origin: origin
          )
        end

        # @api private
        def remember_credential(receipt)
          @credentials[receipt.key] = receipt
        end

        # @api private
        def known_credential(key)
          @credentials[key]
        end

        # @api private
        def record_dedupe(key, origin: :outer)
          record_event(Event::DEDUPED, key: key, outcome: nil, origin: origin)
        end

        # All events of a given type.
        #
        # @param type [Symbol]
        # @return [Array<Event>]
        def events_of_type(type)
          @events.select { |event| event.type.equal?(type) }
        end

        # @return [Array<Event>] business halt events
        def business_halts = events_of_type(Event::BUSINESS_HALT)

        # @return [Array<Event>] genuine exception events
        def exceptions = events_of_type(Event::EXCEPTION)

        private

        def dispatch(event)
          @listeners.each do |listener|
            listener.call(event)
          rescue ::Exception => listener_error # rubocop:disable Lint/RescueException
            record_observer_error(listener_error, event)
          end
        end

        def record_observer_error(listener_error, source)
          @events << Event.new(
            type: Event::OBSERVER_ERROR,
            key: source.key,
            outcome: :failure,
            reason: Observation.exception_reason(listener_error),
            origin: source.origin,
            sequence: next_sequence
          )
        end

        def next_sequence
          @sequence += 1
        end

        def failure_identity(failure)
          failure.object_id
        end

        def credential_key(failure)
          value = failure.respond_to?(:failure) ? failure.failure : failure
          value.respond_to?(:key) ? value.key : nil
        end

        def business_reason(failure)
          value = failure.respond_to?(:failure) ? failure.failure : failure
          value.respond_to?(:reason) ? value.reason : value
        end
      end
    end
  end
end

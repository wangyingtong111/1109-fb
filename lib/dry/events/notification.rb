# frozen_string_literal: true

module Dry
  module Events
    # A single listener's outcome for a published event
    #
    # Notifications preserve the original exception when a filter or listener
    # fails, and identify the listener by its registration index.
    #
    # @api public
    class Notification
      PROCESSED = :processed
      FILTERED = :filtered
      FILTER_ERROR = :filter_error
      CALLBACK_ERROR = :callback_error

      # @!attribute [r] event_id
      #   @return [Symbol, String] The event identifier
      #   @api public
      attr_reader :event_id

      # @!attribute [r] index
      #   @return [Integer] The listener's position in the registration order
      #   @api public
      attr_reader :index

      # @!attribute [r] listener
      #   @return [Proc, Method] The listener that was registered
      #   @api public
      attr_reader :listener

      # @!attribute [r] filter
      #   @return [Filter] The filter used for this registration
      #   @api public
      attr_reader :filter

      # @!attribute [r] status
      #   @return [Symbol] One of PROCESSED, FILTERED, FILTER_ERROR, or CALLBACK_ERROR
      #   @api public
      attr_reader :status

      # @!attribute [r] error
      #   @return [Exception, nil] The exception raised by the filter or listener
      #   @api public
      attr_reader :error

      # @!attribute [r] value
      #   @return [Object, nil] The listener's return value when it was processed
      #   @api public
      attr_reader :value
      alias_method :result, :value
      alias_method :return_value, :value

      # @!attribute [r] event
      #   @return [Event, nil] The event passed to the listener
      #   @api public
      attr_reader :event

      # @api private
      def initialize(
        event_id:, index:, listener:, filter:, status:, event: nil, error: nil, value: nil
      )
        @event_id = event_id
        @index = index
        @listener = listener
        @filter = filter
        @event = event
        @status = status
        @error = error
        @value = value
      end

      # Return the registration this notification belongs to
      #
      # @return [Array(Proc, Method, Filter)]
      #
      # @api public
      def registration
        [listener, filter]
      end
      alias_method :subscriber, :listener
      alias_method :observer, :listener
      alias_method :position, :index
      alias_method :registration_index, :index
      alias_method :registration_id, :index
      alias_method :registration_number, :index

      # @!attribute [r] outcome
      #   @return [Symbol] An alias for status
      #   @api public
      alias_method :outcome, :status
      alias_method :state, :status

      # @return [Boolean]
      # @api public
      def processed?
        status.equal?(PROCESSED)
      end
      alias_method :ok?, :processed?
      alias_method :succeeded?, :processed?

      # @return [Boolean]
      # @api public
      def filtered?
        status.equal?(FILTERED)
      end
      alias_method :skipped?, :filtered?

      # @return [Boolean]
      # @api public
      def failed?
        filter_error? || callback_error?
      end
      alias_method :error?, :failed?

      # @return [Boolean]
      # @api public
      def filter_error?
        status.equal?(FILTER_ERROR)
      end

      # @return [Exception, nil]
      # @api public
      def filter_error
        error if filter_error?
      end

      # @return [Boolean]
      # @api public
      def callback_error?
        status.equal?(CALLBACK_ERROR)
      end

      # @return [Exception, nil]
      # @api public
      def callback_error
        error if callback_error?
      end

      # @return [Boolean]
      # @api public
      def success?
        processed?
      end

      # @return [Exception, nil]
      # @api public
      def exception
        error
      end
      alias_method :failure, :error

      # @return [Hash]
      # @api public
      def to_h
        {
          event_id: event_id,
          index: index,
          listener: listener,
          filter: filter,
          event: event,
          status: status,
          error: error,
          value: value
        }
      end
      alias_method :to_hash, :to_h

      # @param [Symbol, String] key
      #
      # @return [Object]
      #
      # @api public
      def [](key)
        to_h.fetch(key.to_sym)
      end

      # @param [Symbol, String] key
      # @param [Object] default
      #
      # @return [Object]
      #
      # @api public
      def fetch(key, default = nil, &block)
        return to_h.fetch(key.to_sym, &block) if block

        to_h.fetch(key.to_sym, default)
      end
    end
  end
end

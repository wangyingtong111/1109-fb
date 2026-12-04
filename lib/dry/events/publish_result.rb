# frozen_string_literal: true

require "dry/events/constants"
require "dry/events/notification"

module Dry
  module Events
    # The outcome of publishing an event to every registered listener
    #
    # Unlike {Publisher#publish}, collecting a result never re-raises exceptions
    # raised by filters or listeners. Each notification keeps the original exception
    # and can be inspected by the caller.
    #
    # @api public
    class PublishResult
      include ::Enumerable

      Entry = ::Dry::Events::Notification

      # @!attribute [r] event_id
      #   @return [Symbol, String] The event identifier
      #   @api public
      attr_reader :event_id

      # @!attribute [r] payload
      #   @return [Hash] The payload used for this publication
      #   @api public
      attr_reader :payload

      # @!attribute [r] notifications
      #   @return [Array<Notification>] Outcomes in listener registration order
      #   @api public
      attr_reader :notifications
      alias_method :records, :notifications
      alias_method :entries, :notifications
      alias_method :items, :notifications
      alias_method :results, :notifications

      # @api private
      def initialize(event_id, payload)
        @event_id = event_id
        @payload = payload
        @notifications = []
      end

      # @yield [Notification]
      #
      # @return [Enumerator, self]
      #
      # @api public
      def each(&block)
        return notifications.each unless block

        notifications.each(&block)
        self
      end

      # @param [Integer, Range, Symbol] key
      #
      # @return [Notification, Array<Notification>, nil]
      #
      # @api public
      def [](key)
        case key
        when ::Integer, ::Range
          notifications[key]
        when ::Symbol
          collection_for(key)
        else
          notifications.find { |notification| notification.listener.equal?(key) }
        end
      end

      # @return [Array<Notification>]
      # @api public
      def processed
        notifications.select(&:processed?)
      end
      alias_method :successes, :processed
      alias_method :handled, :processed

      # @return [Array<Notification>]
      # @api public
      def filtered
        notifications.select(&:filtered?)
      end
      alias_method :rejected, :filtered
      alias_method :skipped, :filtered

      # @return [Array<Notification>]
      # @api public
      def failed
        notifications.select(&:failed?)
      end
      alias_method :failures, :failed

      # @return [Array<Notification>]
      # @api public
      def filter_errors
        notifications.select(&:filter_error?)
      end

      # @return [Notification, nil]
      # @api public
      def filter_error
        filter_errors.first
      end

      # @return [Array<Notification>]
      # @api public
      def callback_errors
        notifications.select(&:callback_error?)
      end

      # @return [Notification, nil]
      # @api public
      def callback_error
        callback_errors.first
      end

      # @return [Array<Exception>]
      # @api public
      def errors
        failed.map(&:error)
      end
      alias_method :exceptions, :errors

      # @return [Exception, nil]
      # @api public
      def error
        errors.first
      end

      # @return [Array<Symbol>]
      # @api public
      def statuses
        notifications.map(&:status)
      end

      # @return [Array<Proc, Method>]
      # @api public
      def listeners
        notifications.map(&:listener)
      end

      # @return [Array<Proc, Method>]
      # @api public
      def processed_listeners
        processed.map(&:listener)
      end
      alias_method :successful_listeners, :processed_listeners

      # @return [Array<Proc, Method>]
      # @api public
      def filtered_listeners
        filtered.map(&:listener)
      end

      # @return [Array<Proc, Method>]
      # @api public
      def failed_listeners
        failed.map(&:listener)
      end

      # @return [Hash{Proc, Method => Symbol}]
      # @api public
      def listener_statuses
        notifications.each_with_object({}) do |notification, statuses|
          statuses[notification.listener] = notification.status
        end
      end

      # @return [Boolean]
      # @api public
      def success?
        failed.empty?
      end
      alias_method :processed?, :success?

      # @return [Boolean]
      # @api public
      def failure?
        !success?
      end
      alias_method :failed?, :failure?

      # @return [Boolean]
      # @api public
      def error?
        failure?
      end

      # @return [Boolean]
      # @api public
      def filter_error?
        !filter_errors.empty?
      end

      # @return [Boolean]
      # @api public
      def callback_error?
        !callback_errors.empty?
      end

      # @return [Boolean]
      # @api public
      def filtered?
        !filtered.empty?
      end

      # @return [Integer]
      # @api public
      def size
        notifications.size
      end
      alias_method :length, :size

      # @return [Boolean]
      # @api public
      def empty?
        notifications.empty?
      end

      # @return [Array<Notification>]
      # @api public
      def to_a
        notifications.dup
      end
      alias_method :to_ary, :to_a

      # @return [Hash{Symbol => Array<Notification>}]
      # @api public
      def to_h
        {
          processed: processed,
          filtered: filtered,
          filter_errors: filter_errors,
          callback_errors: callback_errors
        }
      end

      # @api private
      def <<(notification)
        notifications << notification
        self
      end

      private

      # @api private
      def collection_for(name)
        case name
        when :processed, :success, :successes, :handled
          processed
        when :filtered, :rejected, :skipped
          filtered
        when :failed, :failures
          failed
        when :filter_error, :filter_errors
          filter_errors
        when :callback_error, :callback_errors
          callback_errors
        when :errors, :exceptions
          errors
        end
      end
    end
  end
end

# frozen_string_literal: true

require 'date'

module ISO3166
  module Historical
    # A half-open effective period [+effective_on+, +ineffective_on+) during
    # which a mapping was in force. +nil+ boundaries mean "open".
    class Interval
      attr_reader :effective_on, :ineffective_on

      # @param effective_on [Date, nil] first day the mapping was in force
      # @param ineffective_on [Date, nil] first day the mapping stopped being in force
      def initialize(effective_on = nil, ineffective_on = nil)
        @effective_on = coerce_date(effective_on)
        @ineffective_on = coerce_date(ineffective_on)
        return unless @effective_on && @ineffective_on && @effective_on >= @ineffective_on

        raise ArgumentError, 'effective_on must be earlier than ineffective_on'
      end

      # @param date [Date, nil] a document/observation date; +nil+ matches an open interval
      # @return [Boolean] whether the interval covers the given date
      def cover?(date)
        return false if date.nil? && bounded?

        date = coerce_date(date)
        after_start?(date) && before_end?(date)
      end

      # @param other [Interval]
      # @return [Boolean] whether the two intervals share at least one day
      def overlap?(other)
        return true if effective_on.nil? || other.effective_on.nil?
        return false if ineffective_on && other.ineffective_on && ineffective_on <= other.effective_on
        return false if other.ineffective_on && other.ineffective_on <= effective_on

        true
      end

      # @return [Interval, nil] the shared portion of the two intervals
      def intersection(other)
        return nil unless overlap?(other)

        start = [effective_on, other.effective_on].compact.max
        finish = [ineffective_on, other.ineffective_on].compact.min
        return nil if start && finish && start >= finish

        self.class.new(start, finish)
      end

      def bounded?
        !(effective_on.nil? && ineffective_on.nil?)
      end

      def ==(other)
        other.is_a?(self.class) &&
          effective_on == other.effective_on &&
          ineffective_on == other.ineffective_on
      end
      alias eql? ==

      def hash
        [self.class, effective_on, ineffective_on].hash
      end

      def to_s
        "#{effective_on || '…'}..#{ineffective_on || '…'}"
      end

      private

      # :reek:ManualDispatch
      def coerce_date(value)
        return nil if value.nil?
        return value if value.is_a?(Date)

        Date.parse(value.to_s)
      end

      def after_start?(date)
        effective_on.nil? || date >= effective_on
      end

      def before_end?(date)
        ineffective_on.nil? || date < ineffective_on
      end
    end
  end
end

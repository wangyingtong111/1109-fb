# frozen_string_literal: true

class Money
  class Currency
    # An immutable, read-only view over the currencies registered at the time
    # the view was captured.
    #
    # A view keeps its own deep copy of the registration data, so registering,
    # unregistering or resetting the live registry never changes the answers a
    # previously captured view gives. Currency instances returned by a view are
    # shared within that view only.
    class View
      # Captures a read-only view of the currently registered currencies.
      #
      # @return [Money::Currency::View]
      def self.capture
        new(Currency.table)
      end

      def initialize(table)
        @table = deep_dup(table)
        @instances = {}
        @stringified_keys = @table.keys.each_with_object(Set.new) do |key, set|
          set.add(key.to_s.downcase)
        end
        @iso_numeric_index = Currency.send(:build_iso_numeric_index, @table)
        deep_freeze(@table)
        @stringified_keys.freeze
        @iso_numeric_index.freeze
        freeze
      end

      # Lookup a currency with given +id+ and returns a +Currency+ instance on
      # success, +nil+ otherwise.
      #
      # @param [String, Symbol, #to_s] id Used to look up the applicable
      #   attributes within the captured registration data.
      #
      # @return [Money::Currency, nil]
      def find(id)
        return if id.nil?

        key = id.to_s.downcase
        return unless @stringified_keys.include?(key)

        @instances[key] ||= Currency.send(:build, key.to_sym, @table)
      end

      # Lookup a currency with given +num+ as an ISO 4217 numeric and returns a
      # +Currency+ instance on success, +nil+ otherwise.
      #
      # @param [#to_s] num used to look into +iso_numeric+ and find the right
      #   currency id.
      #
      # @return [Money::Currency, nil]
      def find_by_iso_numeric(num)
        num = num.to_s.rjust(3, "0")
        return if num.empty?

        id = @iso_numeric_index[num]
        find(id) unless id.nil?
      end

      private

      def deep_dup(value)
        case value
        when Hash
          value.each_with_object({}) do |(key, nested), copy|
            copy[key] = deep_dup(nested)
          end
        when Array
          value.map { |nested| deep_dup(nested) }
        else
          value
        end
      end

      def deep_freeze(value)
        case value
        when Hash
          value.each_value { |nested| deep_freeze(nested) }
          value.freeze
        when Array
          value.each { |nested| deep_freeze(nested) }
          value.freeze
        else
          value.freeze
        end
      end
    end
  end
end

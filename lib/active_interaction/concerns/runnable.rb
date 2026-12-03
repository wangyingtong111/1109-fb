# frozen_string_literal: true

module ActiveInteraction
  # @abstract Include and override {#execute} to implement a custom Runnable
  #   class.
  #
  # @note Must be included after `ActiveModel::Validations`.
  #
  # Runs code and provides the result.
  #
  # @private
  module Runnable
    extend ActiveSupport::Concern
    include ActiveModel::Validations

    included do
      define_callbacks :execute
    end

    # @return [Errors]
    def errors
      @_interaction_errors
    end

    # @abstract
    #
    # @raise [NotImplementedError]
    def execute
      raise NotImplementedError
    end

    # @return [Object] If there are no validation errors.
    # @return [nil] If there are validation errors.
    def result
      @_interaction_result
    end

    # @param result [Object]
    #
    # @return (see #result)
    def result=(result)
      @_interaction_result = result
      @_interaction_valid = errors.empty?
    end

    # @return [Boolean]
    def valid?(*)
      return @_interaction_valid if instance_variable_defined?(:@_interaction_valid)

      super
    end

    private

    # @param other [Class] The other interaction.
    # @param (see ClassMethods.run)
    # @param map [Hash{Symbol, String => Symbol, String}, nil] An optional
    #   mapping of the other interaction's input names to attribute paths on
    #   this interaction. Errors on mapped inputs are merged onto the mapped
    #   path (which may be nested, like `:"external.hours"` or
    #   `:"items[0].hours"`) instead of falling back to `base`. Each call has
    #   its own map; maps are never shared between calls.
    #
    # @return (see #result)
    #
    # @raise [Interrupt]
    def compose(other, *args, **kwargs)
      map = kwargs.delete(:map)
      args << kwargs unless kwargs.empty?

      outcome = other.run(*args)

      raise Interrupt.new(outcome.errors, map) if outcome.invalid?

      outcome.result
    end

    # @return (see #result=)
    # @return [nil]
    def run
      return self.result = nil unless valid?

      self.result = run_callbacks(:execute) do
        execute
      rescue Interrupt => e
        errors.backtrace = e.errors.backtrace || e.backtrace
        errors.merge!(e.errors, map: e.map)
      end
    end

    # @return [Object]
    #
    # @raise [InvalidInteractionError] If there are validation errors.
    def run!
      run

      return result if valid?

      e = InvalidInteractionError.new(errors.full_messages.join(', '))
      e.interaction = self
      e.set_backtrace(errors.backtrace) if errors.backtrace
      raise e
    end

    module ClassMethods # rubocop:disable Style/Documentation
      def new(*)
        super.tap do |instance|
          {
            :@_interaction_errors => Errors.new(instance),
            :@_interaction_result => nil
          }.each do |symbol, obj|
            instance.instance_variable_set(symbol, obj)
          end
        end
      end

      # @param (see Runnable#initialize)
      #
      # @return [Runnable]
      def run(*args)
        new(*args).tap { |instance| instance.send(:run) }
      end

      # @param (see Runnable#initialize)
      #
      # @return (see Runnable#run!)
      #
      # @raise (see Runnable#run!)
      def run!(*args)
        new(*args).send(:run!)
      end
    end
  end
end

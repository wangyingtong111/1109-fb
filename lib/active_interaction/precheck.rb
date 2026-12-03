# frozen_string_literal: true

module ActiveInteraction
  # The result of {Confirmable::ClassMethods#precheck}. A precheck validates
  # the inputs and evaluates the declared conditions without executing any
  # work. A successful precheck is registered and can later be confirmed or
  # cancelled.
  class Precheck
    # @return [String, nil] The credential identifying this precheck, or `nil`
    #   if the precheck was rejected.
    attr_reader :token

    # @return [Hash] The values captured from the conditions when they were
    #   evaluated.
    attr_reader :context

    # @param interaction [Base]
    # @param context [Hash]
    def initialize(interaction:, context: {})
      @interaction = interaction
      @context = context
      @status = :rejected
      @receipt = nil
    end

    # @return [Errors]
    def errors
      @interaction.errors
    end

    # @return [Boolean]
    def valid?
      errors.empty?
    end

    # @return [Inputs] The inputs bound to this precheck.
    def inputs
      @interaction.inputs
    end

    # @return [Symbol] One of `:pending`, `:cancelled`, `:completed` or
    #   `:rejected`.
    attr_reader :status

    # @return [Boolean]
    def registered?
      !token.nil?
    end

    # @return [Boolean]
    def pending?
      status == :pending
    end

    # @return [Boolean]
    def cancelled?
      status == :cancelled
    end

    # @return [Boolean]
    def completed?
      status == :completed
    end

    # @return [Receipt, nil] The receipt produced by confirming this
    #   precheck.
    attr_reader :receipt

    # Cancel a pending precheck. Cancelled prechecks can no longer be
    # confirmed.
    #
    # @return [Precheck] self
    def cancel
      @status = :cancelled if pending?

      self
    end

    # @private
    def register!(token)
      @token = token
      @status = :pending
    end

    # @private
    def complete!(receipt)
      @receipt = receipt
      @status = :completed
    end
  end
end

# frozen_string_literal: true

module ActiveInteraction
  # The result of {Confirmable::ClassMethods#confirm}. Confirming re-runs the
  # validations and conditions bound to a precheck before executing, so state
  # that changed since the precheck is caught before any work happens.
  class Confirmation
    # @return [String, nil] The credential that was confirmed.
    attr_reader :token

    # @return [Symbol] One of `:executed`, `:already_confirmed`, `:stale`,
    #   `:invalid`, `:failed`, `:cancelled` or `:unknown_token`.
    attr_reader :status

    # @return [Receipt, nil] The receipt of the execution, if it happened.
    attr_reader :receipt

    # @return [Array<Symbol>] The names of the conditions that no longer hold
    #   and need to be prechecked again.
    attr_reader :stale_conditions

    # @param interaction [Base]
    # @param token [String, nil]
    # @param status [Symbol]
    # @param receipt [Receipt, nil]
    # @param stale_conditions [Array<Symbol>]
    def initialize(interaction:, token: nil, status:, receipt: nil, stale_conditions: [])
      @interaction = interaction
      @token = token
      @status = status
      @receipt = receipt
      @stale_conditions = stale_conditions
    end

    # @return [Errors]
    def errors
      @interaction.errors
    end

    # @return [Boolean]
    def valid?
      !receipt.nil?
    end
  end
end
